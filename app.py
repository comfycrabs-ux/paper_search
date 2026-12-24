from __future__ import annotations

import io
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from typing import Any

import pandas as pd
import plotly.express as px
import requests
from requests.exceptions import ConnectionError, Timeout
import streamlit as st

API_URL = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
PAGE_SIZE = 1000
REQUEST_TIMEOUT = 30

st.set_page_config(page_title="Chemistry Paper Search", page_icon="⚗️", layout="wide")

st.title("⚗️ Chemistry Paper Search")
st.caption("Search scholarly article titles and abstracts, then explore publication frequency over time.")

with st.sidebar:
    st.header("Search")
    st.subheader("Search subscription databases")
    st.caption("Open your institution's Shibboleth sign-in directly in the vendor portal. This app does not read passwords or browser cookies.")
    st.link_button("Open Reaxys sign-in / search", "https://www.reaxys.com/", use_container_width=True)
    st.link_button("Open SciFinder sign-in / search", "https://scifinder.cas.org/", use_container_width=True)
    st.caption("After searching in either subscription database, export the records (RIS or CSV) and load them here. This uses your normal signed-in browser session; it does not automate or read your login.")
    external_uploads = st.file_uploader(
        "SciFinder / Reaxys export files (RIS or CSV)",
        type=["ris", "txt", "csv"],
        accept_multiple_files=True,
        help="Export citation records from the database, then select the files here.",
    )
    import_external_button = st.button("Import subscription database exports", use_container_width=True)
    keywords_raw = st.text_area(
        "Keywords or phrases (one per line)",
        value="catalysis\nphotocatalysis",
        help='Use one keyword or phrase per line. Phrases can be written in quotation marks.',
    )
    logic = st.radio("Combine terms", ["Any term (OR)", "All terms (AND)"], horizontal=False)
    year_now = date.today().year
    year_range = st.slider("Publication years", 1900, year_now, (1960, year_now))
    retrieve_all = st.checkbox("Retrieve all matching papers (no cap)", value=True, help="Fetch every matching record using paginated requests. Very broad searches can take a while.")
    max_results = None if retrieve_all else st.select_slider("Maximum papers to retrieve", options=[1000, 5000, 10000, 25000, 50000, 100000], value=10000)
    include_preprints = st.checkbox("Include preprints", value=False)
    use_openalex = st.checkbox("Include OpenAlex results", value=False, help="OpenAlex search matches can be less relevant. Leave this off to exclude OpenAlex from paper retrieval and annual database totals.")
    openalex_api_key = st.text_input("OpenAlex API key (optional)", type="password", help="OpenAlex now requires a free API key for cursor pagination beyond the first page. Without a key, this app retrieves up to 10,000 OpenAlex records using page-based pagination.", disabled=not use_openalex)
    search_button = st.button("Search papers", type="primary", use_container_width=True, key="search_papers_button")


def clean_terms(raw: str) -> list[str]:
    terms = []
    for line in raw.splitlines():
        term = line.strip()
        if term:
            if len(term) >= 2 and term[0] == '"' and term[-1] == '"':
                term = term[1:-1].strip()
            if term and term not in terms:
                terms.append(term)
    return terms


def quote_term(term: str) -> str:
    safe = term.replace('"', r'\\"')
    return f'TITLE_ABS:"{safe}"'


def build_query(terms: list[str], logic: str, years: tuple[int, int], include_preprints: bool) -> str:
    joined = (" OR " if logic.startswith("Any") else " AND ").join(quote_term(t) for t in terms)
    query = f"({joined}) AND PUB_YEAR:[{years[0]} TO {years[1]}]"
    if not include_preprints:
        query += " AND NOT PREPRINT:y"
    return query


def request_with_retry(
    url: str,
    *,
    params: dict[str, Any],
    timeout: int = REQUEST_TIMEOUT,
    max_attempts: int = 6,
    retry_after_cap: int = 60,
    backoff_cap: int = 30,
) -> requests.Response:
    """Retry transient API failures, with per-source limits to avoid long waits."""
    last_error: Exception | None = None
    for attempt in range(max_attempts):
        try:
            response = requests.get(url, params=params, timeout=timeout, headers={"User-Agent": "ChemistryPaperSearch/1.1 (academic research)"})
            response.raise_for_status()
            return response
        except (ConnectionError, Timeout, requests.HTTPError) as exc:
            last_error = exc
            status = getattr(getattr(exc, "response", None), "status_code", None)
            if status not in (None, 429, 500, 502, 503, 504):
                raise
            if attempt == max_attempts - 1:
                break
            retry_after = getattr(getattr(exc, "response", None), "headers", {}).get("Retry-After")
            try:
                delay = min(retry_after_cap, float(retry_after)) if retry_after else min(backoff_cap, 1.5 ** attempt)
            except (TypeError, ValueError):
                delay = min(backoff_cap, 1.5 ** attempt)
            time.sleep(delay)
    raise requests.RequestException(f"Request failed after {max_attempts} attempts: {last_error}") from last_error



def reconstruct_openalex_abstract(inverted_index: dict[str, list[int]] | None) -> str:
    if not inverted_index:
        return ""
    positions = {int(offset): token for token, offsets in inverted_index.items() for offset in offsets}
    return " ".join(positions[position] for position in sorted(positions))


def normalise_crossref_record(item: dict[str, Any]) -> dict[str, Any]:
    title = (item.get("title") or [""])[0]
    authors = [" ".join(part for part in (author.get("given"), author.get("family")) if part) for author in item.get("author") or []]
    date_info = item.get("published-print") or item.get("published-online") or item.get("issued") or {}
    parts = date_info.get("date-parts") or [[]]
    year = parts[0][0] if parts and parts[0] else ""
    abstract = re.sub(r"<[^>]+>", " ", item.get("abstract") or "")
    doi = (item.get("DOI") or "").strip()
    return {"pubYear": str(year), "title": title, "abstractText": re.sub(r"\s+", " ", abstract).strip(),
            "authorString": "; ".join(name for name in authors if name),
            "journalTitle": (item.get("container-title") or [""])[0], "doi": doi,
            "citedByCount": item.get("is-referenced-by-count") or 0, "pubType": item.get("type") or "",
            "sourceDatabase": "Crossref"}


def normalise_openalex_record(item: dict[str, Any]) -> dict[str, Any]:
    authors = [(authorship.get("author") or {}).get("display_name") for authorship in item.get("authorships") or []]
    doi = re.sub(r"^https?://doi.org/", "", item.get("doi") or "", flags=re.IGNORECASE).strip()
    journal = ((item.get("primary_location") or {}).get("source") or {}).get("display_name") or ""
    return {"pubYear": str(item.get("publication_year") or ""), "title": item.get("title") or "",
            "abstractText": reconstruct_openalex_abstract(item.get("abstract_inverted_index")),
            "authorString": "; ".join(name for name in authors if name), "journalTitle": journal, "doi": doi,
            "citedByCount": item.get("cited_by_count") or 0, "pubType": item.get("type") or "",
            "sourceDatabase": "OpenAlex"}


def fetch_europe_pmc_papers(query: str, limit: int | None) -> list[dict[str, Any]]:
    papers = []
    cursor = "*"
    while limit is None or len(papers) < limit:
        page_size = PAGE_SIZE if limit is None else min(PAGE_SIZE, limit - len(papers))
        response = request_with_retry(API_URL, params={"query": query, "format": "json", "pageSize": page_size,
            "cursorMark": cursor, "resultType": "core", "sort": "PUB_YEAR desc"})
        payload = response.json()
        batch = payload.get("resultList", {}).get("result", [])
        if not batch: break
        for paper in batch: paper["sourceDatabase"] = "Europe PMC"
        papers.extend(batch)
        next_cursor = payload.get("nextCursorMark")
        if not next_cursor or next_cursor == cursor or len(batch) < page_size: break
        cursor = next_cursor
        time.sleep(0.25)
    return papers if limit is None else papers[:limit]


def fetch_crossref_papers(terms: list[str], logic: str, years: tuple[int, int], limit: int | None) -> list[dict[str, Any]]:
    papers, cursor = [], "*"
    search_text = " ".join(terms)
    while limit is None or len(papers) < limit:
        page_size = 1000 if limit is None else min(1000, limit - len(papers))
        params = {"query.bibliographic": search_text,
            "filter": f"from-pub-date:{years[0]}-01-01,until-pub-date:{years[1]}-12-31",
            "rows": page_size, "cursor": cursor,
            "select": "DOI,title,author,published-print,published-online,issued,container-title,is-referenced-by-count,abstract,type"}
        response = request_with_retry(
            "https://api.crossref.org/works",
            params=params,
            timeout=15,
            max_attempts=3,
            retry_after_cap=5,
            backoff_cap=4,
        )
        payload = response.json().get("message", {})
        batch = payload.get("items") or []
        if not batch: break
        papers.extend(normalise_crossref_record(item) for item in batch)
        next_cursor = payload.get("next-cursor")
        if not next_cursor or next_cursor == cursor or len(batch) < page_size: break
        cursor = next_cursor
        time.sleep(0.15)
    return papers if limit is None else papers[:limit]


def fetch_openalex_papers(terms: list[str], logic: str, years: tuple[int, int], limit: int | None, api_key: str = "") -> list[dict[str, Any]]:
    """Use cursor paging with a key; otherwise use public page paging (first 10,000 records)."""
    papers = []
    search_text = " OR ".join(terms) if logic.startswith("Any") else " ".join(terms)
    use_cursor = bool(api_key.strip())
    cursor = "*"
    page = 1
    anonymous_limit = 10000
    effective_limit = limit if limit is not None else (None if use_cursor else anonymous_limit)
    while effective_limit is None or len(papers) < effective_limit:
        page_size = 100 if effective_limit is None else min(100, effective_limit - len(papers))
        params = {"search": search_text,
            "filter": f"from_publication_date:{years[0]}-01-01,to_publication_date:{years[1]}-12-31",
            "per-page": page_size, "mailto": "chemistry-paper-search@example.com"}
        if use_cursor:
            params["cursor"] = cursor
            params["api_key"] = api_key.strip()
        else:
            params["page"] = page
        response = request_with_retry("https://api.openalex.org/works", params=params)
        payload = response.json()
        batch = payload.get("results") or []
        if not batch: break
        papers.extend(normalise_openalex_record(item) for item in batch)
        if len(batch) < page_size: break
        if use_cursor:
            next_cursor = payload.get("meta", {}).get("next_cursor")
            if not next_cursor or next_cursor == cursor: break
            cursor = next_cursor
        else:
            if page * page_size >= anonymous_limit: break
            page += 1
        time.sleep(0.15)
    if not use_cursor and len(papers) >= anonymous_limit:
        st.info("OpenAlex retrieval is limited to its first 10,000 results without an API key. Add a free OpenAlex key in the sidebar for full cursor pagination.")
    return papers if limit is None else papers[:limit]


def merge_paper_records(papers: list[dict[str, Any]], limit: int | None) -> list[dict[str, Any]]:
    merged = {}
    for paper in papers:
        doi = re.sub(r"^https?://doi.org/", "", str(paper.get("doi") or "").strip(), flags=re.IGNORECASE).casefold()
        title_key = re.sub(r"[^a-z0-9]+", "", str(paper.get("title") or "").casefold())
        key = "doi:" + doi if doi else "title:" + title_key
        if key in ("doi:", "title:"): key += ":unique:" + str(len(merged))
        if key not in merged:
            merged[key] = dict(paper)
            continue
        old = merged[key]
        sources = set(filter(None, str(old.get("sourceDatabase") or "").split("; ")))
        sources.update(filter(None, str(paper.get("sourceDatabase") or "").split("; ")))
        old["sourceDatabase"] = "; ".join(sorted(sources))
        for field in ("title", "abstractText", "authorString", "journalTitle", "doi", "pubYear", "pubType"):
            if not old.get(field) and paper.get(field): old[field] = paper[field]
        old["citedByCount"] = max(int(old.get("citedByCount") or 0), int(paper.get("citedByCount") or 0))
    result = list(merged.values())
    result.sort(key=lambda item: (int(item.get("pubYear") or 0), str(item.get("title") or "").casefold()), reverse=True)
    return result if limit is None else result[:limit]


def fetch_papers(query: str, terms: list[str], logic: str, years: tuple[int, int], limit: int | None, openalex_api_key: str = "", use_openalex: bool = False) -> list[dict[str, Any]]:
    progress = st.progress(0, text="Searching selected scholarly indexes…")
    gathered = []
    sources = [("Europe PMC", lambda: fetch_europe_pmc_papers(query, limit)),
               ("Crossref", lambda: fetch_crossref_papers(terms, logic, years, limit))]
    if use_openalex:
        sources.append(("OpenAlex", lambda: fetch_openalex_papers(terms, logic, years, limit, openalex_api_key)))
    try:
        # Launch all three index retrievals together instead of waiting for each index in sequence.
        with ThreadPoolExecutor(max_workers=3) as pool:
            future_by_name = {pool.submit(action): name for name, action in sources}
            for future in future_by_name:
                name = future_by_name[future]
                progress.progress(0.35, text=f"Waiting for {name} and other indexes…")
            for future, name in [(future, future_by_name[future]) for future in future_by_name]:
                try:
                    gathered.extend(future.result())
                except requests.RequestException as exc:
                    if name == "OpenAlex" and getattr(getattr(exc, "response", None), "status_code", None) == 401:
                        st.warning("OpenAlex returned HTTP 401. Enter a free API key in the sidebar; other sources remain available.")
                    else:
                        st.warning(f"{name} search failed; continuing with other sources. Details: {exc}")
        progress.progress(1.0, text="Merging and deduplicating results…")
        return merge_paper_records(gathered, limit)
    finally:
        progress.empty()


@st.cache_data(show_spinner=False, ttl=3600)
def get_year_hit_count(base_query: str, year: int) -> int:
    """Ask Europe PMC for its total hit count for one calendar publication year."""
    year_query = f"({base_query}) AND PUB_YEAR:{year}"
    response = request_with_retry(API_URL, params={"query": year_query, "format": "json", "pageSize": 1, "resultType": "lite"})
    return int(response.json().get("hitCount", 0))


@st.cache_data(show_spinner=False, ttl=3600)
def get_crossref_year_hit_count(search_text: str, year: int) -> int:
    """Return Crossref's matching record count for one publication year."""
    params = {"query.bibliographic": search_text,
              "filter": f"from-pub-date:{year}-01-01,until-pub-date:{year}-12-31",
              "rows": 1, "select": "DOI"}
    response = request_with_retry(
        "https://api.crossref.org/works",
        params=params,
        timeout=10,
        max_attempts=2,
        retry_after_cap=4,
        backoff_cap=2,
    )
    return int(response.json().get("message", {}).get("total-results", 0))


@st.cache_data(show_spinner=False, ttl=3600)
def get_openalex_year_hit_count(search_text: str, year: int, api_key: str = "") -> int:
    """Return OpenAlex's matching work count for one publication year."""
    params = {"search": search_text,
              "filter": f"from_publication_date:{year}-01-01,to_publication_date:{year}-12-31",
              "per-page": 1, "mailto": "chemistry-paper-search@example.com"}
    if api_key.strip():
        params["api_key"] = api_key.strip()
    response = request_with_retry("https://api.openalex.org/works", params=params)
    return int(response.json().get("meta", {}).get("count", 0))


def format_full_reference(row: Any) -> str:
    """Build a human-readable reference with DOI resolver URL, not a bare DOI token."""
    year = str(row.get("Year", "") or "").strip()
    authors = str(row.get("Authors", "") or "").strip()
    title = str(row.get("Title", "") or "").strip()
    journal = str(row.get("Journal", "") or "").strip()
    doi = re.sub(r"^https?://doi.org/", "", str(row.get("DOI", "") or "").strip(), flags=re.IGNORECASE)
    pieces = []
    if authors:
        pieces.append(authors.rstrip(".;"))
    if year:
        pieces.append(f"({year})")
    if title:
        pieces.append(f"{title.rstrip('.')}." )
    if journal:
        pieces.append(f"*{journal.rstrip('.')}*.")
    if doi:
        pieces.append(f"DOI: https://doi.org/{doi}")
    elif str(row.get("Source link", "") or "").strip():
        pieces.append(f"Link: {str(row.get('Source link')).strip()}")
    return " ".join(pieces)


def normalize(papers: list[dict[str, Any]]) -> pd.DataFrame:
    rows = []
    for p in papers:
        doi = p.get("doi", "")
        pmid = p.get("pmid", "")
        pmcid = p.get("pmcid", "")
        link = f"https://doi.org/{doi}" if doi else (
            f"https://europepmc.org/article/MED/{pmid}" if pmid else
            f"https://europepmc.org/article/PMC/{pmcid}" if pmcid else ""
        )
        rows.append({
            "Year": p.get("pubYear") or "",
            "Citation count": int(p.get("citedByCount") or 0),
            "Title": re.sub(r"\s+", " ", p.get("title") or "").strip(),
            "Abstract": re.sub(r"\s+", " ", p.get("abstractText") or "").strip(),
            "Authors": p.get("authorString") or "",
            "Journal": p.get("journalTitle") or "",
            "DOI": doi,
            "PMID": pmid,
            "PMCID": pmcid,
            "Source link": link,
            "Publication type": p.get("pubType") or "",
            "Source databases": p.get("sourceDatabase") or "Europe PMC",
        })
    df = pd.DataFrame(rows)
    if not df.empty:
        df = df.drop_duplicates(subset=["DOI", "Title"], keep="first")
        df["Year"] = pd.to_numeric(df["Year"], errors="coerce").astype("Int64")
        df["Citation count"] = pd.to_numeric(df["Citation count"], errors="coerce").fillna(0).astype(int)
        df["Full reference"] = df.apply(format_full_reference, axis=1)

        # Compare citation counts only with papers from the same publication year
        # within this search's retrieved set, reducing the age advantage of older work.
        df["Citation signal"] = "Typical / not flagged"
        valid_years = df["Year"].dropna().unique()
        for publication_year in valid_years:
            year_mask = df["Year"] == publication_year
            year_citations = df.loc[year_mask, "Citation count"]
            if year_citations.empty:
                continue
            percentile_rank = year_citations.rank(method="max", pct=True)
            signals = pd.Series("Typical / not flagged", index=year_citations.index)
            signals.loc[(percentile_rank >= 0.75) & (year_citations > 0)] = "Top 25% for publication year"
            signals.loc[(percentile_rank >= 0.90) & (year_citations > 0)] = "Top 10% for publication year"
            df.loc[year_mask, "Citation signal"] = signals

        df = df.sort_values(["Year", "Title"], ascending=[False, True], na_position="last").reset_index(drop=True)
    return df


def parse_external_export(upload: Any) -> list[dict[str, Any]]:
    """Parse user-exported RIS or CSV citation records from SciFinder/Reaxys."""
    filename = str(getattr(upload, "name", "") or "").casefold()
    raw_bytes = upload.getvalue()
    try:
        content = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        content = raw_bytes.decode("latin-1", errors="replace")

    source_name = "SciFinder (import)" if "scifinder" in filename else (
        "Reaxys (import)" if "reaxys" in filename else "Subscription database (import)"
    )
    records: list[dict[str, Any]] = []

    def make_record(fields: dict[str, list[str]]) -> dict[str, Any]:
        title = next(iter(fields.get("TI", []) + fields.get("T1", [])), "")
        authors = fields.get("AU", []) + fields.get("A1", [])
        year_value = next(iter(fields.get("PY", []) + fields.get("Y1", []) + fields.get("DA", [])), "")
        year_match = re.search(r"\b(19|20)\d{2}\b", year_value)
        doi = next(iter(fields.get("DO", []) + fields.get("DOI", [])), "")
        abstract = next(iter(fields.get("AB", []) + fields.get("N2", [])), "")
        journal = next(iter(fields.get("JO", []) + fields.get("JF", []) + fields.get("T2", [])), "")
        pub_type = next(iter(fields.get("TY", [])), "")
        return {
            "pubYear": year_match.group(0) if year_match else "",
            "title": title,
            "abstractText": abstract,
            "authorString": "; ".join(authors),
            "journalTitle": journal,
            "doi": re.sub(r"^https?://doi.org/", "", doi.strip(), flags=re.IGNORECASE),
            "citedByCount": 0,
            "pubType": pub_type,
            "sourceDatabase": source_name,
        }

    if re.search(r"(?m)^\s*(?:TY\s*[- ]|ER\s*[- ])", content):
        current: dict[str, list[str]] = {}
        last_tag = ""
        for line in content.splitlines():
            match = re.match(r"^\s*([A-Z0-9]{2})\s*[- ]\s?(.*)$", line)
            if match:
                tag, value = match.group(1), match.group(2).strip()
                if tag == "ER":
                    if current:
                        records.append(make_record(current))
                    current, last_tag = {}, ""
                else:
                    current.setdefault(tag, []).append(value)
                    last_tag = tag
            elif line[:1].isspace() and last_tag and line.strip():
                current[last_tag][-1] += " " + line.strip()
        if current:
            records.append(make_record(current))
        return [record for record in records if record["title"]]

    try:
        table = pd.read_csv(io.StringIO(content))
    except Exception as exc:
        raise ValueError(f"Could not read {getattr(upload, 'name', 'file')} as RIS or CSV: {exc}") from exc

    def find_column(*names: str) -> str | None:
        wanted = {re.sub(r"[^a-z0-9]", "", name.casefold()) for name in names}
        for column in table.columns:
            if re.sub(r"[^a-z0-9]", "", str(column).casefold()) in wanted:
                return str(column)
        return None

    title_col = find_column("Title", "Document Title", "Article Title", "TI")
    if not title_col:
        raise ValueError(f"No title column was found in {getattr(upload, 'name', 'CSV file')}.")
    doi_col = find_column("DOI", "Digital Object Identifier")
    year_col = find_column("Year", "Publication Year", "PY", "Date")
    abstract_col = find_column("Abstract", "Abstract Text", "AB")
    author_col = find_column("Authors", "Author", "Author Names", "AU")
    journal_col = find_column("Journal", "Source Title", "Publication", "Journal Title")
    type_col = find_column("Publication Type", "Document Type", "Type")
    for _, row in table.iterrows():
        title = str(row.get(title_col, "") or "").strip()
        if not title or title.casefold() == "nan":
            continue
        year_value = str(row.get(year_col, "") or "") if year_col else ""
        year_match = re.search(r"\b(19|20)\d{2}\b", year_value)
        doi = str(row.get(doi_col, "") or "").strip() if doi_col else ""
        records.append({
            "pubYear": year_match.group(0) if year_match else "",
            "title": title,
            "abstractText": str(row.get(abstract_col, "") or "").strip() if abstract_col else "",
            "authorString": str(row.get(author_col, "") or "").strip() if author_col else "",
            "journalTitle": str(row.get(journal_col, "") or "").strip() if journal_col else "",
            "doi": re.sub(r"^https?://doi.org/", "", doi, flags=re.IGNORECASE),
            "citedByCount": 0,
            "pubType": str(row.get(type_col, "") or "").strip() if type_col else "",
            "sourceDatabase": source_name,
        })
    return records


def combine_paper_frames(primary: pd.DataFrame, imported: pd.DataFrame) -> pd.DataFrame:
    """Combine retrieved and imported citation records, merging duplicate metadata."""
    if imported.empty:
        return primary.copy()
    combined = pd.concat([primary, imported], ignore_index=True, sort=False).fillna("")
    grouped: dict[str, list[int]] = {}
    for index, row in combined.iterrows():
        doi = re.sub(r"^https?://doi.org/", "", str(row.get("DOI", "")).strip(), flags=re.IGNORECASE).casefold()
        title_key = re.sub(r"[^a-z0-9]+", "", str(row.get("Title", "")).casefold())
        key = "doi:" + doi if doi else ("title:" + title_key if title_key else f"unique:{index}")
        grouped.setdefault(key, []).append(index)

    merged_rows = []
    for indices in grouped.values():
        row = combined.loc[indices[0]].to_dict()
        sources = set()
        for index in indices:
            item = combined.loc[index]
            sources.update(filter(None, str(item.get("Source databases", "")).split("; ")))
            for field in combined.columns:
                if not str(row.get(field, "")).strip() and str(item.get(field, "")).strip():
                    row[field] = item[field]
        row["Source databases"] = "; ".join(sorted(sources))
        merged_rows.append(row)

    result = pd.DataFrame(merged_rows)
    result["Year"] = pd.to_numeric(result["Year"], errors="coerce").astype("Int64")
    result["Citation count"] = pd.to_numeric(result["Citation count"], errors="coerce").fillna(0).astype(int)
    result["Full reference"] = result.apply(format_full_reference, axis=1)
    result["Citation signal"] = "Typical / not flagged"
    for publication_year in result["Year"].dropna().unique():
        year_mask = result["Year"] == publication_year
        year_citations = result.loc[year_mask, "Citation count"]
        percentile_rank = year_citations.rank(method="max", pct=True)
        signals = pd.Series("Typical / not flagged", index=year_citations.index)
        signals.loc[(percentile_rank >= 0.75) & (year_citations > 0)] = "Top 25% for publication year"
        signals.loc[(percentile_rank >= 0.90) & (year_citations > 0)] = "Top 10% for publication year"
        result.loc[year_mask, "Citation signal"] = signals
    return result.sort_values(["Year", "Title"], ascending=[False, True], na_position="last").reset_index(drop=True)


# Topic analysis uses a curated chemistry research-theme dictionary rather than generic word counts.
# Each paper contributes at most once to each topic. Patterns target specific research subjects,
# materials, applications, and specialised methods; broad words such as "synthesis", "structure",
# "diffraction", and "catalysis" are intentionally not topics on their own.
CHEMISTRY_TOPICS = {
    "Metal-organic frameworks (MOFs)": [r"\bmetal[ -]organic frameworks?\b", r"\bMOFs?\b"],
    "Covalent organic frameworks (COFs)": [r"\bcovalent organic frameworks?\b", r"\bCOFs?\b"],
    "Zeolites and molecular sieves": [r"\bzeolites?\b", r"\bmolecular sieves?\b"],
    "Perovskite materials": [r"\bperovskites?\b", r"\bperovskite solar cells?\b"],
    "Quantum dots": [r"\bquantum dots?\b", r"\bcolloidal quantum dots?\b"],
    "Graphene and 2D materials": [r"\bgraphene\b", r"\b(?:two|2)[ -]?dimensional materials?\b", r"\bMXenes?\b", r"\btransition metal dichalcogenides?\b", r"\bTMDs?\b"],
    "Carbon nanotubes": [r"\bcarbon nanotubes?\b", r"\bCNTs?\b"],
    "Single-atom catalysts": [r"\bsingle[ -]atom catalysts?\b", r"\bSACs?\b"],
    "Enzyme catalysis": [r"\benzyme[ -]cataly[sz]ed\b", r"\bbiocatalysis\b", r"\bbiocatalytic\b"],
    "Asymmetric catalysis": [r"\basymmetric catalysis\b", r"\benantioselective catalysis\b", r"\benantioselective synthesis\b"],
    "Organocatalysis": [r"\borganocatalys(?:is|ts|tic)\b", r"\borgano[ -]cataly[sz]ed\b"],
    "Photocatalysis": [r"\bphotocatalys(?:is|t|tic)\b", r"\bphotocatalytic\b"],
    "Photoredox chemistry": [r"\bphotoredox\b", r"\bphoto[ -]?redox\b"],
    "Electrocatalysis": [r"\belectrocatalys(?:is|t|tic)\b"],
    "Electrochemical energy storage": [r"\belectrochemical energy storage\b", r"\bredox flow batteries?\b"],
    "Lithium-ion batteries": [r"\blithium[ -]ion batteries?\b", r"\bLi[ -]?ion batteries?\b"],
    "Sodium-ion batteries": [r"\bsodium[ -]ion batteries?\b", r"\bNa[ -]?ion batteries?\b"],
    "Solid-state batteries": [r"\bsolid[ -]state batteries?\b", r"\bsolid electrolytes?\b"],
    "Lithium-sulfur batteries": [r"\blithium[ -]sulfur batteries?\b", r"\bLi[ -]?S batteries?\b"],
    "Metal-air batteries": [r"\bmetal[ -]air batteries?\b", r"\bzinc[ -]air batteries?\b"],
    "Supercapacitors": [r"\bsupercapacitors?\b", r"\belectrochemical capacitors?\b"],
    "Fuel cells": [r"\bfuel cells?\b", r"\bproton exchange membrane fuel cells?\b", r"\bPEMFCs?\b"],
    "Hydrogen storage": [r"\bhydrogen storage\b", r"\bhydrogen carriers?\b", r"\bmetal hydrides?\b"],
    "Hydrogen evolution reaction (HER)": [r"\bhydrogen evolution reaction\b", r"\bHER\b"],
    "Oxygen evolution reaction (OER)": [r"\boxygen evolution reaction\b", r"\bOER\b"],
    "Oxygen reduction reaction (ORR)": [r"\boxygen reduction reaction\b", r"\bORR\b"],
    "Carbon dioxide capture": [r"\bCO2 capture\b", r"\bcarbon dioxide capture\b", r"\bdirect air capture\b", r"\bDAC\b"],
    "Carbon dioxide electroreduction": [r"\bCO2 electroreduction\b", r"\belectrochemical CO2 reduction\b", r"\bcarbon dioxide reduction\b", r"\bCO2RR\b"],
    "Nitrogen fixation": [r"\bnitrogen fixation\b", r"\bdinitrogen reduction\b", r"\bN2 reduction\b"],
    "Photocatalytic water splitting": [r"\bphotocatalytic water splitting\b", r"\bsolar water splitting\b", r"\bphotoelectrochemical water splitting\b"],
    "Plastic recycling and depolymerisation": [r"\bplastic (?:recycling|upcycling|depolymeri[sz]ation)\b", r"\bpolymer depolymeri[sz]ation\b", r"\bchemical recycling of plastics\b"],
    "Biomass valorisation": [r"\bbiomass valori[sz]ation\b", r"\blignin (?:valorization|valorisation|depolymeri[sz]ation)\b", r"\bcellulose conversion\b"],
    "PFAS remediation": [r"\bPFAS\b", r"\bper[ -]?(?:and )?polyfluoroalkyl substances?\b"],
    "Organic photovoltaics": [r"\borganic photovoltaics?\b", r"\bOPVs?\b"],
    "Dye-sensitised solar cells": [r"\bdye[ -]sensiti[sz]ed solar cells?\b", r"\bDSSCs?\b"],
    "OLED materials": [r"\bOLEDs?\b", r"\borganic light[ -]emitting diodes?\b"],
    "Thermoelectric materials": [r"\bthermoelectric materials?\b", r"\bthermoelectrics?\b"],
    "Luminescent materials": [r"\bphotoluminescen(?:ce|t)\b", r"\bchemiluminescen(?:ce|t)\b", r"\belectroluminescen(?:ce|t)\b"],
    "Supramolecular chemistry": [r"\bsupramolecular\b", r"\bhost[ -]guest chemistry\b", r"\bmolecular recognition\b"],
    "Molecular self-assembly": [r"\bmolecular self[ -]assembly\b", r"\bself[ -]assembled (?:monolayers|materials|nanostructures)\b"],
    "Mechanochemistry": [r"\bmechanochemistry\b", r"\bmechanochemical\b", r"\bball[ -]milling\b"],
    "Continuous-flow chemistry": [r"\bcontinuous[ -]flow chemistry\b", r"\bflow chemistry\b", r"\bflow synthesis\b", r"\bmicroreactors?\b"],
    "Microfluidic chemistry": [r"\bmicrofluidics?\b", r"\bmicrofluidic reactors?\b"],
    "C-H activation and functionalisation": [r"\bC[ -]?H activation\b", r"\bC[ -]?H functional(?:i[sz]ation|i[sz]ing)\b", r"\bdirect C[ -]?H arylation\b"],
    "Cross-coupling chemistry": [r"\bSuzuki[ -]?Miyaura\b", r"\bBuchwald[ -]?Hartwig\b", r"\bNegishi coupling\b", r"\bSonogashira coupling\b", r"\bStille coupling\b", r"\bKumada coupling\b"],
    "Olefin metathesis": [r"\bolefin metathesis\b", r"\bring[ -]closing metathesis\b", r"\bcross[ -]metathesis\b"],
    "Click chemistry": [r"\bclick chemistry\b", r"\bazide[ -]alkyne cycloaddition\b", r"\bCuAAC\b"],
    "Total synthesis of natural products": [r"\btotal synthesis\b", r"\bnatural product synthesis\b", r"\btotal syntheses\b"],
    "Peptide synthesis and modification": [r"\bpeptide synthesis\b", r"\bpeptide ligation\b", r"\bsolid[ -]phase peptide synthesis\b", r"\bSPPS\b"],
    "Protein bioconjugation": [r"\bbioconjugation\b", r"\bprotein conjugation\b", r"\bsite[ -]selective protein labelling\b"],
    "Chemical biology and bioorthogonal chemistry": [r"\bbioorthogonal\b", r"\bchemical biology\b", r"\blive[ -]cell labelling\b"],
    "Medicinal chemistry and drug discovery": [r"\bmedicinal chemistry\b", r"\bdrug discovery\b", r"\blead optimisation\b", r"\blead optimization\b"],
    "Polymerisation catalysis": [r"\bpolymeri[sz]ation catalys(?:is|t)\b", r"\bring[ -]opening polymeri[sz]ation\b", r"\bROP\b"],
    "Conducting polymers": [r"\bconducting polymers?\b", r"\bconjugated polymers?\b"],
    "Polymer electrolytes": [r"\bpolymer electrolytes?\b", r"\bsolid polymer electrolytes?\b"],
    "Chiral materials and chiroptical systems": [r"\bchiral materials?\b", r"\bcircularly polarised luminescence\b", r"\bCPL\b"],
    "Lanthanide and rare-earth chemistry": [r"\blanthanide complexes?\b", r"\brare[ -]earth (?:metals?|elements?|complexes?)\b"],
    "Actinide chemistry": [r"\bactinide chemistry\b", r"\buranium complexes?\b", r"\bplutonium complexes?\b"],
    "Metal-organic cages and capsules": [r"\bmetal[ -]organic cages?\b", r"\bmolecular cages?\b", r"\bmolecular capsules?\b"],
    "Coordination polymers": [r"\bcoordination polymers?\b", r"\bcoordination networks?\b"],
    "Ionic liquids": [r"\bionic liquids?\b", r"\bdeep eutectic solvents?\b"],
    "Organofluorine chemistry": [r"\borganofluorine\b", r"\btrifluoromethylation\b", r"\bC[ -]?F activation\b"],
    "Main-group catalysis": [r"\bmain[ -]group catalys(?:is|t)\b", r"\bfrustrated Lewis pairs?\b", r"\bFLP\b"],
    "Photochemistry": [r"\bphotochemistry\b", r"\bphotoinduced\b", r"\bphotochemical reaction\b"],
    "Radiochemistry": [r"\bradiochemistry\b", r"\bradiolabell?ing\b", r"\bradioisotope labell?ing\b"],
    "Nuclear waste separation": [r"\bnuclear waste (?:separation|reprocessing)\b", r"\bradionuclide separation\b"],
}


@st.cache_data(show_spinner=False, ttl=3600)
def extract_topics(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Identify specific curated chemistry research themes at paper level."""
    overall_columns = ["Topic", "Papers", "Share of retrieved papers (%)", "Title mentions"]
    yearly_columns = ["Year", "Topic", "Papers"]
    if df.empty:
        return pd.DataFrame(columns=overall_columns), pd.DataFrame(columns=yearly_columns)

    overall_records: list[dict[str, Any]] = []
    yearly_records: list[dict[str, Any]] = []
    denominator = len(df)

    for topic, patterns in CHEMISTRY_TOPICS.items():
        paper_years: list[int] = []
        title_mentions = 0
        for _, row in df.iterrows():
            title = str(row.get("Title", "") or "")
            abstract = str(row.get("Abstract", "") or "")
            full_text = f"{title} {abstract}"
            if any(re.search(pattern, full_text, flags=re.IGNORECASE) for pattern in patterns):
                year_value = row.get("Year")
                if pd.notna(year_value):
                    paper_years.append(int(year_value))
                if any(re.search(pattern, title, flags=re.IGNORECASE) for pattern in patterns):
                    title_mentions += 1

        if not paper_years and title_mentions == 0:
            # Papers without a valid publication year still count in the overall total.
            matches_without_year = sum(
                1 for _, row in df.iterrows()
                if any(re.search(pattern, f"{row.get('Title', '') or ''} {row.get('Abstract', '') or ''}", flags=re.IGNORECASE) for pattern in patterns)
            )
            if matches_without_year == 0:
                continue
            total_matches = matches_without_year
        else:
            total_matches = sum(
                1 for _, row in df.iterrows()
                if any(re.search(pattern, f"{row.get('Title', '') or ''} {row.get('Abstract', '') or ''}", flags=re.IGNORECASE) for pattern in patterns)
            )
        if total_matches == 0:
            continue

        overall_records.append({
            "Topic": topic,
            "Papers": total_matches,
            "Share of retrieved papers (%)": round(total_matches / denominator * 100, 2),
            "Title mentions": title_mentions,
        })
        if paper_years:
            year_counts = pd.Series(paper_years).value_counts()
            for year, count in year_counts.items():
                yearly_records.append({"Year": int(year), "Topic": topic, "Papers": int(count)})

    overall = pd.DataFrame(overall_records, columns=overall_columns)
    yearly = pd.DataFrame(yearly_records, columns=yearly_columns)
    if not overall.empty:
        overall = overall.sort_values(["Papers", "Title mentions"], ascending=False).reset_index(drop=True)
    if not yearly.empty:
        yearly = yearly.sort_values(["Year", "Papers"], ascending=[True, False]).reset_index(drop=True)
    return overall, yearly


@st.cache_data(show_spinner=False, ttl=3600)
def get_topic_paper_list(df: pd.DataFrame, patterns: list[str]) -> pd.DataFrame:
    """Return papers matching one curated research theme."""
    rows = []
    for _, row in df.iterrows():
        title = str(row.get("Title", "") or "")
        abstract = str(row.get("Abstract", "") or "")
        text = f"{title} {abstract}"
        if any(re.search(pattern, text, flags=re.IGNORECASE) for pattern in patterns):
            rows.append({
                "Year": row.get("Year"),
                "Title": title,
                "Authors": row.get("Authors", ""),
                "Journal": row.get("Journal", ""),
                "Citation count": row.get("Citation count", 0),
                "DOI": row.get("DOI", ""),
                "Source link": row.get("Source link", ""),
                "Matched in title": any(re.search(pattern, title, flags=re.IGNORECASE) for pattern in patterns),
            })
    return pd.DataFrame(rows)


@st.cache_data(show_spinner=False, ttl=3600)
def build_topic_paper_exports(df: pd.DataFrame) -> pd.DataFrame:
    """Build one record per paper-topic match, retaining DOI and source URL."""
    records = []
    for topic, patterns in CHEMISTRY_TOPICS.items():
        matches = get_topic_paper_list(df, patterns)
        if not matches.empty:
            matches.insert(0, "Topic", topic)
            records.append(matches)
    columns = ["Topic", "Year", "Title", "Authors", "Journal", "Citation count", "DOI", "Source link", "Matched in title"]
    return pd.concat(records, ignore_index=True) if records else pd.DataFrame(columns=columns)


def add_topic_dois_to_summary(summary: pd.DataFrame, paper_records: pd.DataFrame) -> pd.DataFrame:
    """Add multi-line, full formatted references to each topic summary for readability."""
    result = summary.copy()
    references_by_topic = {}
    if not paper_records.empty:
        for topic, group in paper_records.groupby("Topic"):
            refs = sorted({format_full_reference(row) for _, row in group.iterrows() if str(row.get("DOI", "") or "").strip()})
            references_by_topic[topic] = "\n".join(refs)
    result["References (including DOI links)"] = result["Topic"].map(references_by_topic).fillna("")
    return result


# Curated text patterns for reaction-family and functional-group screening.
# This is deliberately a transparent first-pass classifier, not reaction extraction
# from molecular structures or a claim that every paper experimentally performs the reaction.
REACTION_FAMILIES = {
    "[2+2] cycloaddition": [r"\[?\s*2\s*\+\s*2\s*\]?\s*(?:cycloaddition|cycloadditions)?", r"[2+2] cycloaddition", r"photochemical\s+cycloaddition"],
    "[4+2] cycloaddition / Diels–Alder": [r"\[?\s*4\s*\+\s*2\s*\]?\s*(?:cycloaddition)?", r"diels[–-]?alder"],
    "[3+2] cycloaddition": [r"\[?\s*3\s*\+\s*2\s*\]?\s*(?:cycloaddition)?", r"1,3-dipolar cycloaddition", r"hüisgen", r"huisgen", r"azide[- ]alkyne cycloaddition", r"click reaction"],
    "Suzuki–Miyaura coupling": [r"suzuki(?:[–-]miyaura)?", r"\bsuzuki coupling\b", r"\bsuzuki cross[- ]coupling\b"],
    "Heck coupling": [r"\bheck(?: reaction| coupling)?\b", r"\bmizoroki[–-]?heck\b", r"\bheck[–-]?mizoroki\b"],
    "Sonogashira coupling": [r"\bsonogashira\b"],
    "Negishi coupling": [r"\bnegishi\b"],
    "Stille coupling": [r"\bstille coupling\b", r"\bstille reaction\b"],
    "Buchwald–Hartwig amination": [r"buchwald[–-]hartwig", r"\bpalladium[- ]cataly[sz]ed amination\b", r"\bpalladium[- ]cataly[sz]ed c[- ]n coupling\b"],
    "Ullmann coupling": [r"\bullmann\b"],
    "C–H functionalisation": [r"\bc[–-]?h (?:activation|functionalization|functionalisation|arylation|alkylation|amination|borylation)\b", r"direct c[–-]?h", r"\bc[–-]?h bond (?:activation|functionalization|functionalisation)\b"],
    "Olefin metathesis": [r"\b(?:olefin|alkene) metathesis\b", r"\bring[ -]closing metathesis\b", r"\bcross metathesis\b", r"\brcm\b", r"\bgrubbs catalyst\b", r"\bschrock catalyst\b"],
    "Hydrogenation": [r"\bhydrogenation\b", r"\benantioselective hydrogenation\b"],
    "Oxidation": [r"\boxidation\b", r"\boxidative (?:coupling|functionalization|functionalisation|cyclization|cyclisation)\b"],
    "Reduction": [r"\breduction\b", r"\breductive (?:amination|coupling|cyclization|cyclisation)\b"],
    "Hydroboration": [r"\bhydroboration\b", r"\bborylative addition\b"],
    "Epoxidation": [r"\bepoxidation\b", r"\bepoxidation of\b", r"\boxirane synthesis\b"],
    "Cyclopropanation": [r"\bcyclopropanation\b"],
    "Amination": [r"\bamination\b", r"\bamination of\b"],
    "Borylation": [r"\bborylation\b"],
    "Fluorination": [r"\bfluorination\b", r"\btrifluoromethylation\b"],
    "Silylation": [r"\bsilylation\b"],
    "Acylation": [r"\bacylation\b", r"\bacylative\b"],
    "Nucleophilic substitution": [r"\bnucleophilic substitution\b", r"\bsn[12]\b"],
    "Electrophilic aromatic substitution": [r"\belectrophilic aromatic substitution\b", r"\baromatic electrophilic substitution\b"],
    "Radical functionalisation": [r"\bradical (?:addition|coupling|functionalization|functionalisation|cyclization|cyclisation)\b"],
    "Photoredox catalysis": [r"\bphotoredox\b", r"\bvisible[ -]light (?:photocatalysis|catalysis)\b", r"\bphotoinduced electron transfer\b", r"\bphotocatalytic (?:coupling|functionalization|functionalisation|amination|alkylation)\b"],
    "Electrochemical transformation": [r"\belectro(?:chemical|catalytic) (?:synthesis|oxidation|reduction|coupling|amination|functionalization|functionalisation)\b", r"\belectrosynthesis\b"],
    "Kumada coupling": [r"\bkumada(?:[- ]?corriu)?(?:[- ]?tamao)?\b"],
    "Hiyama coupling": [r"\bhiyama(?:[- ]?denmark)?\b"],
    "Chan–Lam coupling": [r"\bchan[–-]?lam\b"],
    "Tsuji–Trost reaction": [r"\btsuji[–-]?trost\b"],
    "Mitsunobu reaction": [r"\bmitsunobu\b"],
    "Friedel–Crafts reaction": [r"\bfriedel[–-]?crafts\b"],
    "Grignard reaction": [r"\bgrignard(?: reagent| reaction)?\b"],
    "Wittig reaction": [r"\bwittig(?: reaction| olefination)?\b"],
    "Horner–Wadsworth–Emmons reaction": [r"\bhorner[–-]?wadsworth[–-]?emmons\b", r"\bhwe reaction\b"],
    "Michael addition": [r"\bmichael addition\b", r"\bconjugate addition\b"],
    "Mannich reaction": [r"\bmannich reaction\b"],
    "Aldol reaction": [r"\baldol(?: condensation| reaction| addition)?\b"],
    "Mukaiyama aldol reaction": [r"\bmukaiyama aldol\b"],
    "Pauson–Khand reaction": [r"\bpauson[–-]?khand\b"],
    "Nazarov cyclisation": [r"\bnazarov cycli[sz]ation\b"],
    "Sharpless asymmetric epoxidation": [r"\bsharpless asymmetric epoxidation\b"],
    "Sharpless dihydroxylation": [r"\bsharpless (?:asymmetric )?dihydroxylation\b"],
    "Wacker oxidation": [r"\bwacker oxidation\b"],
    "Baeyer–Villiger oxidation": [r"\bbaeyer[–-]?villiger\b"],
    "Appel reaction": [r"\bappel reaction\b"],
    "Swern oxidation": [r"\bswern oxidation\b"],
    "Dess–Martin oxidation": [r"\bdess[–-]?martin\b"],
    "Curtius rearrangement": [r"\bcurtius rearrangement\b"],
    "Beckmann rearrangement": [r"\bbeckmann rearrangement\b"],
    "Sandmeyer reaction": [r"\bsandmeyer reaction\b"],
    "Click chemistry": [r"\bclick chemistry\b", r"\bcopper[- ]cataly[sz]ed azide[- ]alkyne\b"],
}

FUNCTIONAL_GROUPS = {
    "Alkenes": [r"\balkene?s?\b", r"\bolefin?s?\b", r"\bvinyl\b"],
    "Alkynes": [r"\balkyne?s?\b", r"\bacetylene?s?\b", r"\bethynyl\b"],
    "Arenes / aryl groups": [r"\barene?s?\b", r"\baryl\b", r"\baromatic ring\b"],
    "Aryl / alkyl halides": [r"\baryl halide?s?\b", r"\balkyl halide?s?\b", r"\bhalogenated (?:arene?s?|compound?s?)\b", r"\baryl chloride?s?\b", r"\baryl bromide?s?\b", r"\baryl iodide?s?\b"],
    "Alcohols / phenols": [r"\balcohol?s?\b", r"\bphenol?s?\b", r"\bhydroxyl group\b"],
    "Aldehydes / ketones": [r"\baldehyde?s?\b", r"\bketone?s?\b", r"\bcarbonyl group\b"],
    "Carboxylic acids": [r"\bcarboxylic acid?s?\b"],
    "Esters": [r"\bester?s?\b"],
    "Amides": [r"\bamide?s?\b", r"\blactam?s?\b"],
    "Amines": [r"\bamine?s?\b", r"\bamino group\b"],
    "Nitriles": [r"\bnitrile?s?\b", r"\bcyano group\b"],
    "Azides": [r"\bazide?s?\b"],
    "Epoxides": [r"\bepoxide?s?\b", r"\boxirane?s?\b"],
    "Boronic acids / boronates": [r"\bboronic acid?s?\b", r"\bboronate?s?\b", r"\borganoboron\b"],
    "Nitro compounds": [r"\bnitro (?:compound?s?|group)\b", r"\bnitroarene?s?\b"],
    "Sulfur-containing groups": [r"\bthiol?s?\b", r"\bsulfide?s?\b", r"\bsulfoxide?s?\b", r"\bsulfone?s?\b", r"\bthioether?s?\b"],
    "Heterocycles": [r"\bheterocycl(?:e|es|ic)\b", r"\bpyridine?s?\b", r"\bindole?s?\b", r"\bimidazole?s?\b", r"\bthiophene?s?\b", r"\bfuran?s?\b"],
}


def _count_pattern_matches(text: str, patterns: list[str]) -> bool:
    return any(re.search(pattern, text, flags=re.IGNORECASE) for pattern in patterns)


@st.cache_data(show_spinner=False, ttl=3600)
def analyse_reactivity(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Count papers mentioning curated reaction families and functional groups."""
    reaction_rows = []
    group_rows = []
    yearly_reactions = []
    yearly_groups = []
    for _, row in df.iterrows():
        year = int(row["Year"]) if pd.notna(row.get("Year")) else None
        text = f"{row.get('Title', '')} {row.get('Abstract', '')}"
        for name, patterns in REACTION_FAMILIES.items():
            if _count_pattern_matches(text, patterns):
                reaction_rows.append({"Category": name, "Year": year})
                if year is not None:
                    yearly_reactions.append({"Year": year, "Category": name})
        for name, patterns in FUNCTIONAL_GROUPS.items():
            if _count_pattern_matches(text, patterns):
                group_rows.append({"Functional group": name, "Year": year})
                if year is not None:
                    yearly_groups.append({"Year": year, "Functional group": name})

    def summarise(rows: list[dict[str, Any]], category_col: str) -> pd.DataFrame:
        if not rows:
            return pd.DataFrame(columns=[category_col, "Papers", "Share of retrieved papers"])
        counts = pd.DataFrame(rows).groupby(category_col).size().rename("Papers").reset_index()
        counts["Share of retrieved papers"] = (counts["Papers"] / max(len(df), 1) * 100).round(1)
        return counts.sort_values(["Papers", category_col], ascending=[False, True]).reset_index(drop=True)

    def yearly(rows: list[dict[str, Any]], category_col: str) -> pd.DataFrame:
        if not rows:
            return pd.DataFrame(columns=["Year", category_col, "Papers"])
        return pd.DataFrame(rows).groupby(["Year", category_col]).size().rename("Papers").reset_index()

    return (
        summarise(reaction_rows, "Category"),
        summarise(group_rows, "Functional group"),
        yearly(yearly_reactions, "Category"),
        yearly(yearly_groups, "Functional group"),
    )


def find_reactivity_evidence(text: str, patterns: list[str], max_evidence: int = 5) -> tuple[list[str], list[str]]:
    """Return exact matched phrases and short surrounding excerpts for transparency."""
    matched_phrases: list[str] = []
    snippets: list[str] = []
    seen_phrases: set[str] = set()
    seen_snippets: set[str] = set()
    for pattern in patterns:
        try:
            matches = re.finditer(pattern, text, flags=re.IGNORECASE)
            for match in matches:
                phrase = re.sub(r"\s+", " ", match.group(0)).strip()
                if phrase and phrase.casefold() not in seen_phrases:
                    seen_phrases.add(phrase.casefold())
                    matched_phrases.append(phrase)
                start = max(0, match.start() - 85)
                end = min(len(text), match.end() + 85)
                snippet = re.sub(r"\s+", " ", text[start:end]).strip()
                if start:
                    snippet = "…" + snippet
                if end < len(text):
                    snippet += "…"
                if snippet and snippet.casefold() not in seen_snippets:
                    seen_snippets.add(snippet.casefold())
                    snippets.append(snippet)
                if len(snippets) >= max_evidence:
                    return matched_phrases, snippets
        except re.error:
            continue
    return matched_phrases, snippets


@st.cache_data(show_spinner=False, ttl=3600)
def get_reactivity_paper_list(df: pd.DataFrame, patterns: list[str]) -> pd.DataFrame:
    """Return matched papers together with the text evidence that triggered each match."""
    columns = [
        "Year", "Title", "Authors", "Journal", "Citation count", "Citation signal",
        "Matched phrase(s)", "Evidence snippet(s)", "DOI", "PMID", "Source link",
    ]
    if df.empty:
        return pd.DataFrame(columns=columns)
    records: list[dict[str, Any]] = []
    for _, row in df.iterrows():
        title = str(row.get("Title", "") or "")
        abstract = str(row.get("Abstract", "") or "")
        phrases, snippets = find_reactivity_evidence(f"TITLE: {title} ABSTRACT: {abstract}", patterns)
        if phrases:
            records.append({
                "Year": row.get("Year", ""),
                "Title": title,
                "Authors": row.get("Authors", ""),
                "Journal": row.get("Journal", ""),
                "Citation count": row.get("Citation count", 0),
                "Citation signal": row.get("Citation signal", ""),
                "Matched phrase(s)": "; ".join(phrases),
                "Evidence snippet(s)": " || ".join(snippets),
                "DOI": row.get("DOI", ""),
                "PMID": row.get("PMID", ""),
                "Source link": row.get("Source link", ""),
            })
    if not records:
        return pd.DataFrame(columns=columns)
    return pd.DataFrame(records, columns=columns).sort_values(
        ["Year", "Citation count"], ascending=[False, False], na_position="last"
    ).reset_index(drop=True)


def build_reactivity_category_summary(df: pd.DataFrame, summary: pd.DataFrame, category_column: str, patterns_by_category: dict[str, list[str]]) -> pd.DataFrame:
    """Add one full formatted reference per line to category totals."""
    result = summary.copy()
    references_by_category = {}
    for category in result[category_column].tolist():
        matches = get_reactivity_paper_list(df, patterns_by_category.get(category, []))
        refs = sorted({format_full_reference(row) for _, row in matches.iterrows() if str(row.get("DOI", "") or "").strip()})
        references_by_category[category] = "\n".join(refs)
    result["References (including DOI links)"] = result[category_column].map(references_by_category).fillna("")
    return result


@st.cache_data(show_spinner=False, ttl=3600)
def build_reactivity_paper_exports(df: pd.DataFrame) -> pd.DataFrame:
    """Build a paper-by-category export for every detected category."""
    records: list[dict[str, Any]] = []
    for analysis, dictionary in [
        ("Reaction family", REACTION_FAMILIES),
        ("Functional group", FUNCTIONAL_GROUPS),
    ]:
        for category, patterns in dictionary.items():
            matches = get_reactivity_paper_list(df, patterns)
            for _, paper in matches.iterrows():
                records.append({
                    "Analysis": analysis,
                    "Category": category,
                    "Year": int(paper["Year"]) if pd.notna(paper["Year"]) else "",
                    "Title": paper["Title"],
                    "Authors": paper["Authors"],
                    "Journal": paper["Journal"],
                    "Citation count": int(paper["Citation count"]),
                    "Citation signal": paper["Citation signal"],
                    "Matched phrase(s)": paper["Matched phrase(s)"],
                    "Evidence snippet(s)": paper["Evidence snippet(s)"],
                    "DOI": paper["DOI"],
                    "PMID": paper["PMID"],
                    "Source link": paper["Source link"],
                })
    return pd.DataFrame(records, columns=[
        "Analysis", "Category", "Year", "Title", "Authors", "Journal",
        "Citation count", "Citation signal", "Matched phrase(s)", "Evidence snippet(s)",
        "DOI", "PMID", "Source link",
    ])



@st.cache_data(show_spinner=False, ttl=3600)
def analyse_research_gaps(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Build cautious, paper-level research-landscape indicators from the curated dictionaries."""
    reaction_columns = [
        "Reaction family", "Papers", "Share of retrieved papers (%)",
        "Recent-period share (%)", "Previous-period share (%)",
        "Share change (percentage points)", "Activity signal",
    ]
    pair_columns = ["Reaction family", "Functional group", "Papers", "Share of retrieved papers (%)"]
    citation_columns = ["Reaction family", "Papers", "Mean within-year citation percentile"]
    if df.empty or "Year" not in df.columns:
        return (
            pd.DataFrame(columns=reaction_columns),
            pd.DataFrame(columns=pair_columns),
            pd.DataFrame(columns=citation_columns),
        )

    work = df.copy()
    work["_year"] = pd.to_numeric(work["Year"], errors="coerce")
    valid_years = sorted(int(y) for y in work["_year"].dropna().unique())
    if not valid_years:
        return (
            pd.DataFrame(columns=reaction_columns),
            pd.DataFrame(columns=pair_columns),
            pd.DataFrame(columns=citation_columns),
        )

    latest_year = max(valid_years)
    recent_start = latest_year - 4
    previous_start = latest_year - 9
    previous_end = latest_year - 5
    recent_mask = work["_year"].between(recent_start, latest_year)
    previous_mask = work["_year"].between(previous_start, previous_end)
    recent_total = int(recent_mask.sum())
    previous_total = int(previous_mask.sum())
    enough_periods = (
        work.loc[recent_mask, "_year"].nunique() >= 3
        and work.loc[previous_mask, "_year"].nunique() >= 3
        and recent_total >= 10 and previous_total >= 10
    )

    # Citation percentiles are calculated against papers from the same year in this result set.
    work["_citation_percentile"] = pd.Series(index=work.index, dtype=float)
    citations = pd.to_numeric(work.get("Citation count", pd.Series(0, index=work.index)), errors="coerce").fillna(0)
    for year in valid_years:
        mask = work["_year"] == year
        work.loc[mask, "_citation_percentile"] = citations.loc[mask].rank(method="average", pct=True) * 100

    reaction_matches: dict[str, list[int]] = {name: [] for name in REACTION_FAMILIES}
    group_matches: dict[str, list[int]] = {name: [] for name in FUNCTIONAL_GROUPS}
    pair_counts: dict[tuple[str, str], set[int]] = {}
    for idx, row in work.iterrows():
        paper_text = f"{row.get('Title', '') or ''} {row.get('Abstract', '') or ''}"
        paper_reactions = [
            name for name, patterns in REACTION_FAMILIES.items()
            if _count_pattern_matches(paper_text, patterns)
        ]
        paper_groups = [
            name for name, patterns in FUNCTIONAL_GROUPS.items()
            if _count_pattern_matches(paper_text, patterns)
        ]
        for name in paper_reactions:
            reaction_matches[name].append(idx)
        for reaction in paper_reactions:
            for group in paper_groups:
                pair_counts.setdefault((reaction, group), set()).add(idx)

    records = []
    citation_records = []
    denominator = max(len(work), 1)
    for reaction, indices in reaction_matches.items():
        if not indices:
            continue
        matched = work.loc[indices]
        recent_count = int(matched["_year"].between(recent_start, latest_year).sum())
        previous_count = int(matched["_year"].between(previous_start, previous_end).sum())
        recent_share = (recent_count / recent_total * 100) if recent_total else float("nan")
        previous_share = (previous_count / previous_total * 100) if previous_total else float("nan")
        change = recent_share - previous_share if pd.notna(recent_share) and pd.notna(previous_share) else float("nan")
        if not enough_periods:
            signal = "Insufficient year coverage"
        elif recent_share >= previous_share * 1.25 and recent_share > previous_share:
            signal = "Growing share"
        elif previous_share >= recent_share * 1.25 and previous_share > recent_share:
            signal = "Falling share"
        else:
            signal = "Broadly stable"
        records.append({
            "Reaction family": reaction,
            "Papers": len(indices),
            "Share of retrieved papers (%)": round(len(indices) / denominator * 100, 2),
            "Recent-period share (%)": round(recent_share, 2) if pd.notna(recent_share) else "",
            "Previous-period share (%)": round(previous_share, 2) if pd.notna(previous_share) else "",
            "Share change (percentage points)": round(change, 2) if pd.notna(change) else "",
            "Activity signal": signal,
        })
        citation_values = matched["_citation_percentile"].dropna()
        citation_records.append({
            "Reaction family": reaction,
            "Papers": len(indices),
            "Mean within-year citation percentile": round(float(citation_values.mean()), 1) if not citation_values.empty else "",
        })

    pair_records = []
    for (reaction, group), indices in pair_counts.items():
        count = len(indices)
        pair_records.append({
            "Reaction family": reaction,
            "Functional group": group,
            "Papers": count,
            "Share of retrieved papers (%)": round(count / denominator * 100, 2),
        })

    reaction_landscape = pd.DataFrame(records, columns=reaction_columns)
    if not reaction_landscape.empty:
        reaction_landscape = reaction_landscape.sort_values(
            ["Share of retrieved papers (%)", "Papers"], ascending=[True, True]
        ).reset_index(drop=True)
    combinations = pd.DataFrame(pair_records, columns=pair_columns)
    if not combinations.empty:
        combinations = combinations.sort_values(
            ["Papers", "Reaction family", "Functional group"], ascending=[True, True, True]
        ).reset_index(drop=True)
    citation_landscape = pd.DataFrame(citation_records, columns=citation_columns)
    if not citation_landscape.empty:
        citation_landscape = citation_landscape.sort_values(
            "Mean within-year citation percentile", ascending=False
        ).reset_index(drop=True)
    return reaction_landscape, combinations, citation_landscape


def get_database_trends(terms: list[str], logic: str, years: tuple[int, int], include_preprints: bool, openalex_api_key: str = "", use_openalex: bool = False) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Retrieve yearly totals from selected scholarly databases independently of the paper-list cap."""
    keyword_records = []
    total_records = []
    year_list = list(range(years[0], years[1] + 1))
    databases = ["Europe PMC", "Crossref"] + (["OpenAlex"] if use_openalex else [])
    work_total = len(year_list) * (len(terms) + len(databases))
    progress = st.progress(0, text="Counting matching papers by year across scholarly databases…")
    done = 0

    def make_unbounded_query(terms_for_query: list[str], operator: str) -> str:
        joined = (f" {operator} ").join(quote_term(term) for term in terms_for_query)
        query = f"({joined})"
        if not include_preprints:
            query += " AND NOT PREPRINT:y"
        return query

    try:
        # Year-count calls are independent. Run them concurrently and preserve source-specific
        # failures as missing values so a single API cutoff/error never suppresses charts.
        with ThreadPoolExecutor(max_workers=12) as pool:
            for term in terms:
                term_query = make_unbounded_query([term], "OR")
                futures = {year: pool.submit(get_year_hit_count, term_query, year) for year in year_list}
                for year, future in futures.items():
                    try:
                        count = future.result()
                    except requests.RequestException as exc:
                        st.warning(f"Europe PMC count failed for {term}, {year}: {exc}")
                        count = None
                    keyword_records.append({"Year": year, "Keyword": term, "Paper count": count})
                    done += 1
                    progress.progress(done / work_total, text=f"Counting yearly matches: {term} — {year}")
            combined_query = make_unbounded_query(terms, "OR" if logic.startswith("Any") else "AND")
            search_text = " OR ".join(terms) if logic.startswith("Any") else " ".join(terms)
            count_futures = {}
            for year in year_list:
                count_futures[(year, "Europe PMC")] = pool.submit(get_year_hit_count, combined_query, year)
                count_futures[(year, "Crossref")] = pool.submit(get_crossref_year_hit_count, search_text, year)
                if use_openalex:
                    count_futures[(year, "OpenAlex")] = pool.submit(get_openalex_year_hit_count, search_text, year, openalex_api_key)
            for year in year_list:
                values = {}
                for database in databases:
                    future = count_futures[(year, database)]
                    try:
                        values[database] = future.result()
                    except requests.HTTPError as exc:
                        if database == "OpenAlex" and getattr(exc.response, "status_code", None) == 401:
                            st.warning("OpenAlex yearly totals returned HTTP 401. Provide a free API key in the sidebar; the other graph series still display.")
                        else:
                            st.warning(f"{database} yearly total failed for {year}; graph will show a gap for that source/year.")
                        values[database] = None
                    except requests.RequestException:
                        st.warning(f"{database} yearly total failed for {year}; graph will show a gap for that source/year.")
                        values[database] = None
                total_records.append({"Year": year, **values})
                done += 1
                progress.progress(done / work_total, text=f"Counting database totals: {year}")
    finally:
        progress.empty()
    return pd.DataFrame(keyword_records), pd.DataFrame(total_records)


if "papers_df" not in st.session_state:
    st.session_state.papers_df = pd.DataFrame()
    st.session_state.search_terms = []
    st.session_state.search_query = ""
    st.session_state.trend_keywords = pd.DataFrame()
    st.session_state.trend_totals = pd.DataFrame()
    st.session_state.retrieved_count = 0
    st.session_state.external_papers_df = pd.DataFrame()

if import_external_button and external_uploads:
    imported_records = []
    import_errors = []
    for uploaded_file in external_uploads:
        try:
            imported_records.extend(parse_external_export(uploaded_file))
        except ValueError as exc:
            import_errors.append(str(exc))
    if imported_records:
        st.session_state.external_papers_df = normalize(imported_records)
        st.success(f"Imported {len(imported_records):,} records from subscription database exports.")
    if import_errors:
        for import_error in import_errors:
            st.warning(import_error)
elif import_external_button:
    st.warning("Select at least one RIS or CSV export file first.")

if search_button:
    terms = clean_terms(keywords_raw)
    if not terms:
        st.warning("Please enter at least one keyword or phrase.")
    else:
        # Clear the previous result set immediately so that a failed or empty
        # second search cannot leave the previous search looking like the new one.
        st.session_state.papers_df = pd.DataFrame()
        st.session_state.search_terms = []
        st.session_state.search_query = ""
        st.session_state.trend_keywords = pd.DataFrame()
        st.session_state.trend_totals = pd.DataFrame()
        st.session_state.retrieved_count = 0
        query = build_query(terms, logic, year_range, include_preprints)
        with st.spinner("Searching selected databases and retrieving article metadata…"):
            try:
                results = fetch_papers(query, terms, logic, year_range, max_results, openalex_api_key, use_openalex)
                st.session_state.papers_df = normalize(results)
                st.session_state.search_terms = terms
                st.session_state.search_query = query
                st.session_state.retrieved_count = len(results)
                trend_keywords, trend_totals = get_database_trends(terms, logic, year_range, include_preprints, openalex_api_key, use_openalex)
                st.session_state.trend_keywords = trend_keywords
                st.session_state.trend_totals = trend_totals
            except requests.RequestException as exc:
                st.error(f"Could not reach Europe PMC: {exc}")
            except (ValueError, KeyError) as exc:
                st.error(f"The response could not be processed: {exc}")

df = combine_paper_frames(st.session_state.papers_df, st.session_state.external_papers_df)
if not df.empty:
    st.success(
        f"Retrieved {len(df):,} unique paper records from the selected databases for the papers table. "
        "The timeline uses database hit counts and is not limited by this retrieval cap."
    )
    tab_trends, tab_topics, tab_reactivity, tab_gaps, tab_results = st.tabs(["Publication trends", "Topic analysis", "Reactivity analysis", "Research gaps", "Papers"])
    with tab_trends:
        trend_data = st.session_state.trend_keywords
        total_by_year = st.session_state.trend_totals
        if trend_data.empty:
            st.info("No year-by-year database counts were available.")
        else:
            chart = px.line(
                trend_data, x="Year", y="Paper count", color="Keyword", markers=True,
                title="Matching papers per publication year (Europe PMC database counts)",
            )
            chart.update_layout(
                xaxis_title="Publication year", yaxis_title="Number of matching database records",
                hovermode="x unified", xaxis=dict(dtick=5, tickformat="d"),
            )
            st.plotly_chart(chart, use_container_width=True)
            database_chart = px.line(
                total_by_year, x="Year", y=[column for column in ["Europe PMC", "Crossref", "OpenAlex"] if column in total_by_year.columns], markers=True,
                title="Annual database totals for the combined search",
            )
            database_chart.update_layout(xaxis_title="Publication year", yaxis_title="Matching records in each index", hovermode="x unified", xaxis=dict(dtick=5, tickformat="d"))
            st.plotly_chart(database_chart, use_container_width=True)
            st.markdown("**Annual totals by database**")
            st.dataframe(total_by_year, use_container_width=True, hide_index=True)
        st.caption(
            "The annual database totals are each index's own hit count and are not deduplicated across databases; the same paper may be indexed by more than one source. "
            "Keyword lines are Europe PMC counts and can overlap because a paper may match multiple terms. Coverage and search behavior vary by index."
        )

    with tab_topics:
        st.subheader("Specific chemistry research themes")
        st.caption(
            "This analysis no longer ranks generic abstract vocabulary. It screens papers against a curated set of "
            "specific chemistry subjects, materials, applications and specialist methods. A paper is counted once per "
            "topic, even if the phrase appears repeatedly."
        )
        topic_overall, topic_yearly = extract_topics(df)
        if topic_overall.empty:
            st.info(
                "No papers matched the current curated research-theme dictionary. This does not mean the search has "
                "no meaningful topics: the dictionary is selective and may not yet include the terminology in your field."
            )
        else:
            topic_paper_exports = build_topic_paper_exports(df)
            topic_summary_with_dois = add_topic_dois_to_summary(topic_overall, topic_paper_exports)
            st.markdown("**Research themes found in this paper set**")
            topic_chart = px.bar(
                topic_overall.head(25).sort_values("Papers"),
                x="Papers", y="Topic", orientation="h",
                title="Specific research themes ranked by number of papers",
                hover_data=["Share of retrieved papers (%)", "Title mentions"],
            )
            topic_chart.update_layout(
                xaxis_title="Distinct papers matching topic", yaxis_title="",
                height=max(600, 28 * min(25, len(topic_overall))),
            )
            st.plotly_chart(topic_chart, use_container_width=True)
            st.dataframe(topic_overall, use_container_width=True, hide_index=True)
            st.download_button(
                "Download research-topic totals with DOIs as CSV",
                data=topic_summary_with_dois.to_csv(index=False).encode("utf-8-sig"),
                file_name="chemistry_research_topic_totals_with_dois.csv",
                mime="text/csv",
                key="download_topic_totals_doi_csv",
            )
            st.download_button(
                "Download paper records by research topic as CSV",
                data=topic_paper_exports.to_csv(index=False).encode("utf-8-sig"),
                file_name="chemistry_research_topic_paper_records.csv",
                mime="text/csv",
                key="download_topic_paper_records_csv",
            )

            if not topic_yearly.empty:
                default_topics = topic_overall.head(min(8, len(topic_overall)))["Topic"].tolist()
                selected_topics = st.multiselect(
                    "Research themes to compare over time",
                    topic_overall["Topic"].tolist(),
                    default=default_topics,
                    key="chemistry_topic_yearly_selection",
                )
                if selected_topics:
                    yearly_selected = topic_yearly[topic_yearly["Topic"].isin(selected_topics)]
                    yearly_chart = px.line(
                        yearly_selected, x="Year", y="Papers", color="Topic", markers=True,
                        title="Publication activity for selected research themes",
                    )
                    yearly_chart.update_layout(
                        xaxis_title="Publication year", yaxis_title="Distinct matching papers",
                        hovermode="x unified",
                    )
                    st.plotly_chart(yearly_chart, use_container_width=True)
                    yearly_pivot = yearly_selected.pivot(
                        index="Topic", columns="Year", values="Papers"
                    ).fillna(0).astype(int)
                    st.dataframe(yearly_pivot, use_container_width=True)

            st.markdown("**Inspect the papers behind each topic**")
            st.caption(
                "Expand a theme to see which retrieved papers triggered it. 'Matched in title' is a useful, "
                "but imperfect, signal that the theme is central rather than mentioned only in the abstract."
            )
            for topic in topic_overall["Topic"].tolist():
                patterns = CHEMISTRY_TOPICS[topic]
                matches = get_topic_paper_list(df, patterns)
                with st.expander(f"{topic} — {len(matches):,} papers", expanded=False):
                    st.dataframe(
                        matches.drop(columns=["DOI"]),
                        use_container_width=True,
                        hide_index=True,
                        column_config={"Source link": st.column_config.LinkColumn("Open paper")},
                    )

        st.warning(
            "Scope limitation: this is a curated research-theme screen, not an unrestricted discovery model. "
            "It deliberately excludes broad vocabulary such as synthesis, diffraction, structure and generic catalysis. "
            "It can miss valid topics absent from the dictionary, and an abstract mention does not prove that a topic "
            "is the paper's main contribution. The 'Matched in title' field helps assess centrality. Counts are limited "
            "to the retrieved paper set, so retrieve all matching papers before interpreting prevalence."
        )

    with tab_reactivity:
        st.subheader("Reaction-family and functional-group landscape")
        st.caption("A transparent text-screening tool: it recognises curated reaction names, synonyms and abbreviations alongside functional-group terms. Expand a paper to inspect the exact matched phrase and surrounding text. It does not infer reaction mechanisms or inspect molecular structures.")
        reaction_counts, group_counts, reaction_yearly, group_yearly = analyse_reactivity(df)
        reaction_counts_with_dois = build_reactivity_category_summary(df, reaction_counts, "Category", REACTION_FAMILIES)
        group_counts_with_dois = build_reactivity_category_summary(df, group_counts, "Functional group", FUNCTIONAL_GROUPS)
        if reaction_counts.empty and group_counts.empty:
            st.info("No reaction-family or functional-group mentions were detected in the retrieved titles and abstracts.")
        else:
            st.markdown("**Reaction families**")
            if not reaction_counts.empty:
                left, right = st.columns(2)
                with left:
                    st.metric("Most-mentioned transformation", reaction_counts.iloc[0]["Category"], f"{int(reaction_counts.iloc[0]['Papers']):,} papers")
                with right:
                    least = reaction_counts.iloc[-1]
                    st.metric("Least-mentioned detected transformation", least["Category"], f"{int(least['Papers']):,} papers")
                st.caption("The least-mentioned item means least frequent among the reaction families detected by this dictionary. It does not prove that the chemistry itself is rare.")
                reaction_chart = px.bar(reaction_counts.sort_values("Papers"), x="Papers", y="Category", orientation="h", title="Reaction families ranked by number of papers")
                reaction_chart.update_layout(xaxis_title="Papers mentioning transformation", yaxis_title="", height=max(500, 28 * len(reaction_counts)))
                st.plotly_chart(reaction_chart, use_container_width=True)
                st.dataframe(reaction_counts_with_dois, use_container_width=True, hide_index=True)
                if not reaction_yearly.empty:
                    selected_reactions = st.multiselect("Reaction families to compare over time", reaction_counts["Category"].tolist(), default=reaction_counts.head(min(8, len(reaction_counts)))["Category"].tolist(), key="reactivity_yearly_selection")
                    if selected_reactions:
                        chart_data = reaction_yearly[reaction_yearly["Category"].isin(selected_reactions)]
                        chart = px.line(chart_data, x="Year", y="Papers", color="Category", markers=True, title="Publication activity by reaction family")
                        chart.update_layout(xaxis_title="Publication year", yaxis_title="Papers mentioning transformation", hovermode="x unified")
                        st.plotly_chart(chart, use_container_width=True)
            st.markdown("**Functional groups**")
            if not group_counts.empty:
                group_chart = px.bar(group_counts.sort_values("Papers"), x="Papers", y="Functional group", orientation="h", title="Functional groups ranked by number of papers")
                group_chart.update_layout(xaxis_title="Papers mentioning group", yaxis_title="", height=max(420, 26 * len(group_counts)))
                st.plotly_chart(group_chart, use_container_width=True)
                st.dataframe(group_counts_with_dois, use_container_width=True, hide_index=True)
                if not group_yearly.empty:
                    selected_groups = st.multiselect("Functional groups to compare over time", group_counts["Functional group"].tolist(), default=group_counts.head(min(8, len(group_counts)))["Functional group"].tolist(), key="functional_group_yearly_selection")
                    if selected_groups:
                        group_chart_year = px.line(group_yearly[group_yearly["Functional group"].isin(selected_groups)], x="Year", y="Papers", color="Functional group", markers=True, title="Functional-group mentions by publication year")
                        group_chart_year.update_layout(xaxis_title="Publication year", yaxis_title="Papers mentioning group", hovermode="x unified")
                        st.plotly_chart(group_chart_year, use_container_width=True)
        st.markdown("### Papers in each category")
        st.caption("Expand any category to see the individual retrieved papers, the exact phrase(s) that triggered the match, and a short surrounding-text excerpt. A paper can appear under more than one category. Use the evidence to judge whether a match is relevant or incidental.")
        st.markdown("**Reaction families — expand a category to see its papers**")
        for category, patterns in REACTION_FAMILIES.items():
            matches = get_reactivity_paper_list(df, patterns)
            if not matches.empty:
                with st.expander(f"{category} — {len(matches):,} papers", expanded=False):
                    st.dataframe(
                        matches.drop(columns=["DOI", "PMID"]),
                        use_container_width=True,
                        hide_index=True,
                        column_config={"Source link": st.column_config.LinkColumn("Open paper")},
                    )
        st.markdown("**Functional groups — expand a category to see its papers**")
        for category, patterns in FUNCTIONAL_GROUPS.items():
            matches = get_reactivity_paper_list(df, patterns)
            if not matches.empty:
                with st.expander(f"{category} — {len(matches):,} papers", expanded=False):
                    st.dataframe(
                        matches.drop(columns=["DOI", "PMID"]),
                        use_container_width=True,
                        hide_index=True,
                        column_config={"Source link": st.column_config.LinkColumn("Open paper")},
                    )

        st.warning("Interpretation limits: this first version relies on a curated dictionary and titles/abstracts. Synonyms, unusual naming, and implicit transformations may be missed; papers can mention a reaction without studying it as their main result. Results are limited to the retrieved paper set, especially if you set a retrieval cap. Treat low counts as leads for manual investigation, not proof of a research gap.")

    with tab_gaps:
        st.subheader("Potential research opportunities")
        st.caption(
            "This tab looks for changes in the representation of named reaction families, "
            "reaction–functional-group co-occurrences, and citation performance. It is a screening "
            "tool to help prioritise reading, not an automated verdict that a research gap exists."
        )
        gap_reactions, gap_pairs, gap_citations = analyse_research_gaps(df)
        if gap_reactions.empty:
            st.info("No reaction-family matches were available for this analysis.")
        else:
            st.markdown("**1. Less represented reaction families**")
            st.caption(
                "These are the least frequent detected reaction families in the retrieved paper set. "
                "They are leads for investigation, not proof that the wider literature has neglected them."
            )
            st.dataframe(
                gap_reactions.head(15),
                use_container_width=True,
                hide_index=True,
            )

            st.markdown("**2. Areas gaining or losing share**")
            st.caption(
                "The comparison uses the latest five publication years against the preceding five years, "
                "normalised by the total number of retrieved papers in each period. A signal is shown only "
                "when both periods contain at least three represented years and ten papers."
            )
            if (gap_reactions["Activity signal"] != "Insufficient year coverage").any():
                trend_view = gap_reactions[gap_reactions["Activity signal"] != "Insufficient year coverage"].copy()
                trend_view = trend_view.sort_values("Share change (percentage points)", ascending=False)
                st.dataframe(trend_view, use_container_width=True, hide_index=True)
                growing = trend_view[trend_view["Activity signal"] == "Growing share"]
                falling = trend_view[trend_view["Activity signal"] == "Falling share"]
                left, right = st.columns(2)
                with left:
                    st.metric("Growing-share reaction families", len(growing))
                    if not growing.empty:
                        st.write(", ".join(growing["Reaction family"].tolist()))
                with right:
                    st.metric("Falling-share reaction families", len(falling))
                    if not falling.empty:
                        st.write(", ".join(falling["Reaction family"].tolist()))
            else:
                st.info("The retrieved publication years do not provide enough coverage for a meaningful two-period comparison.")

            st.markdown("**3. Reaction–functional-group combinations**")
            st.caption(
                "A combination means that the same retrieved paper mentions both a reaction family and a "
                "functional group. It does not establish that the reaction was performed on that group."
            )
            if gap_pairs.empty:
                st.info("No reaction–functional-group co-occurrences were detected.")
            else:
                rare_pairs = gap_pairs.head(30)
                st.dataframe(rare_pairs, use_container_width=True, hide_index=True)
                pair_chart = px.bar(
                    rare_pairs.head(20).sort_values("Papers"),
                    x="Papers",
                    y="Reaction family",
                    color="Functional group",
                    orientation="h",
                    title="Less frequent detected reaction–functional-group co-occurrences",
                    hover_data=["Share of retrieved papers (%)"],
                )
                pair_chart.update_layout(xaxis_title="Papers mentioning both", yaxis_title="")
                st.plotly_chart(pair_chart, use_container_width=True)

            st.markdown("**4. Citation performance by reaction family**")
            st.caption(
                "Mean within-year citation percentile compares each paper with other retrieved papers "
                "from the same publication year. It is not a field-normalised citation metric."
            )
            st.dataframe(gap_citations, use_container_width=True, hide_index=True)

            st.markdown("**5. Inspect the underlying papers**")
            gap_choice = st.selectbox(
                "Choose a reaction family",
                gap_reactions["Reaction family"].tolist(),
                key="research_gap_reaction_choice",
            )
            if gap_choice:
                gap_papers = get_reactivity_paper_list(df, REACTION_FAMILIES[gap_choice])
                st.dataframe(
                    gap_papers.drop(columns=["DOI", "PMID"]),
                    use_container_width=True,
                    hide_index=True,
                    column_config={"Source link": st.column_config.LinkColumn("Open paper")},
                )

            gap_export = pd.concat([
                gap_reactions.assign(Analysis="Reaction family landscape"),
                gap_pairs.assign(Analysis="Reaction–functional-group co-occurrence"),
                gap_citations.assign(Analysis="Citation performance"),
            ], ignore_index=True, sort=False)
            st.download_button(
                "Download research-gap indicators as CSV",
                data=gap_export.to_csv(index=False).encode("utf-8-sig"),
                file_name="chemistry_research_gap_indicators.csv",
                mime="text/csv",
                key="download_research_gaps_csv",
            )

        st.warning(
            "Interpretation limits: all indicators are based on curated phrase matching in titles and abstracts "
            "and on the retrieved paper set. Search terms, database coverage, retrieval caps, terminology changes "
            "and incidental mentions can distort apparent patterns. A low count or uncommon co-occurrence is only "
            "a lead for manual review; it is not evidence by itself that a topic is novel, feasible or unpublished."
        )


    with tab_results:
        sort_papers = st.selectbox(
            "Order papers",
            ["Newest first", "Most cited first", "Citation signal first"],
            key="paper_sort_order",
        )
        search_in = st.text_input("Filter displayed papers by title, abstract, author, or journal")
        if sort_papers == "Most cited first":
            shown = df.sort_values(["Citation count", "Year"], ascending=[False, False], na_position="last")
        elif sort_papers == "Citation signal first":
            signal_order = {
                "Top 10% for publication year": 0,
                "Top 25% for publication year": 1,
                "Typical / not flagged": 2,
            }
            shown = df.assign(_signal_order=df["Citation signal"].map(signal_order)).sort_values(
                ["_signal_order", "Citation count", "Year"], ascending=[True, False, False]
            ).drop(columns=["_signal_order"])
        else:
            shown = df
        if search_in.strip():
            needle = search_in.strip()
            searchable = df[["Title", "Abstract", "Authors", "Journal"]].fillna("").astype(str).agg(" ".join, axis=1)
            shown = df[searchable.str.contains(re.escape(needle), case=False, regex=True)]
        st.dataframe(
            shown.drop(columns=["Abstract"]),
            use_container_width=True,
            hide_index=True,
            column_config={"Source link": st.column_config.LinkColumn("Source link")},
        )
        st.subheader(f"Abstracts ({len(shown):,} records shown)")
        st.caption("Citation signals compare papers with others from the same publication year in this search's retrieved results. Citation counts are from Europe PMC and may not include citations indexed elsewhere.")
        with st.container(height=650):
            for _, row in shown.iterrows():
                st.markdown(f"**{row['Year']} — {row['Title']}**")
                st.caption(f"Citations: {row['Citation count']:,}  •  {row['Citation signal']}")
                st.write(row["Abstract"] or "Abstract not supplied by the source.")
                if row["Source link"]:
                    st.link_button("Open paper record", row["Source link"])
                st.divider()

    st.subheader("Export search results")
    st.caption("Download buttons are displayed here directly, below the results, so they are not hidden in a separate tab.")
    try:
        csv_bytes = df.to_csv(index=False).encode("utf-8-sig")
        st.download_button(
            "Download results as CSV",
            data=csv_bytes,
            file_name="chemistry_paper_search.csv",
            mime="text/csv",
            key="download_csv",
        )
        reaction_counts, group_counts, reaction_yearly, group_yearly = analyse_reactivity(df)
        reaction_counts_with_dois = build_reactivity_category_summary(df, reaction_counts, "Category", REACTION_FAMILIES)
        group_counts_with_dois = build_reactivity_category_summary(df, group_counts, "Functional group", FUNCTIONAL_GROUPS)
        reactivity_exports = []
        for category, summary in [("Reaction family", reaction_counts_with_dois), ("Functional group", group_counts_with_dois)]:
            if not summary.empty:
                category_column = "Category" if category == "Reaction family" else "Functional group"
                for _, item in summary.iterrows():
                    reactivity_exports.append({
                        "Analysis": category,
                        "Category": item[category_column],
                        "Year": "",
                        "Papers": int(item["Papers"]),
                        "Share of retrieved papers (%)": item["Share of retrieved papers"],
                        "DOIs": item.get("DOIs", ""),
                    })
        for category, yearly_data in [("Reaction family", reaction_yearly), ("Functional group", group_yearly)]:
            if not yearly_data.empty:
                category_column = "Category" if category == "Reaction family" else "Functional group"
                for _, item in yearly_data.iterrows():
                    reactivity_exports.append({
                        "Analysis": category,
                        "Category": item[category_column],
                        "Year": int(item["Year"]),
                        "Papers": int(item["Papers"]),
                        "Share of retrieved papers (%)": "",
                    })
        reactivity_summary_csv = pd.DataFrame(
            reactivity_exports,
            columns=["Analysis", "Category", "Year", "Papers", "Share of retrieved papers (%)", "DOIs"],
        )
        reactivity_paper_exports = build_reactivity_paper_exports(df)
        # Keep category summaries and individual paper records together in one CSV.
        reactivity_summary_csv["Record type"] = "Category summary"
        reactivity_paper_exports["Record type"] = "Matching paper"
        reactivity_paper_exports["Papers"] = ""
        reactivity_paper_exports["Share of retrieved papers (%)"] = ""
        reactivity_csv = pd.concat(
            [reactivity_summary_csv, reactivity_paper_exports],
            ignore_index=True, sort=False,
        ).to_csv(index=False).encode("utf-8-sig")
        st.download_button(
            "Download reactivity analysis as CSV",
            data=reactivity_csv,
            file_name="chemistry_reactivity_analysis.csv",
            mime="text/csv",
            key="download_reactivity_csv",
        )
        # Dedicated one-row-per-paper-per-category export: the category summary CSV
        # above is useful for counts, while this file preserves paper metadata/links.
        st.download_button(
            "Download reaction/functional-group paper records as CSV",
            data=reactivity_paper_exports.to_csv(index=False).encode("utf-8-sig"),
            file_name="chemistry_reactivity_paper_records.csv",
            mime="text/csv",
            key="download_reactivity_paper_records_csv",
        )
        reactivity_excel_buffer = io.BytesIO()
        with pd.ExcelWriter(reactivity_excel_buffer, engine="openpyxl") as writer:
            reaction_counts_with_dois.to_excel(writer, index=False, sheet_name="Reaction family totals")
            group_counts_with_dois.to_excel(writer, index=False, sheet_name="Functional group totals")
            reactivity_paper_exports.to_excel(writer, index=False, sheet_name="Paper DOI records")
            reaction_yearly.to_excel(writer, index=False, sheet_name="Reactions by year")
            group_yearly.to_excel(writer, index=False, sheet_name="Groups by year")
        st.download_button(
            "Download category totals and associated DOIs as Excel",
            data=reactivity_excel_buffer.getvalue(),
            file_name="chemistry_reactivity_categories_with_dois.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            key="download_reactivity_categories_excel",
        )
        excel_buffer = io.BytesIO()
        with pd.ExcelWriter(excel_buffer, engine="openpyxl") as writer:
            df.to_excel(writer, index=False, sheet_name="Papers")
            st.session_state.trend_keywords.to_excel(writer, index=False, sheet_name="Keyword trends")
            st.session_state.trend_totals.to_excel(writer, index=False, sheet_name="Combined yearly counts")
            topic_overall, topic_yearly = extract_topics(df)
            topic_paper_exports = build_topic_paper_exports(df)
            add_topic_dois_to_summary(topic_overall, topic_paper_exports).to_excel(writer, index=False, sheet_name="Topic terms")
            topic_yearly.to_excel(writer, index=False, sheet_name="Topic terms by year")
            topic_paper_exports.to_excel(writer, index=False, sheet_name="Topic paper records")
            reaction_counts, group_counts, reaction_yearly, group_yearly = analyse_reactivity(df)
            reaction_counts_with_dois.to_excel(writer, index=False, sheet_name="Reaction families")
            group_counts_with_dois.to_excel(writer, index=False, sheet_name="Functional groups")
            reaction_yearly.to_excel(writer, index=False, sheet_name="Reactions by year")
            group_yearly.to_excel(writer, index=False, sheet_name="Groups by year")
            reactivity_paper_exports.to_excel(writer, index=False, sheet_name="Reactivity paper lists")
            gap_reactions, gap_pairs, gap_citations = analyse_research_gaps(df)
            gap_reactions.to_excel(writer, index=False, sheet_name="Research gap landscape")
            gap_pairs.to_excel(writer, index=False, sheet_name="Reaction group pairs")
            gap_citations.to_excel(writer, index=False, sheet_name="Reaction citation signals")
        st.download_button(
            "Download results as Excel",
            data=excel_buffer.getvalue(),
            file_name="chemistry_paper_search.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            key="download_excel",
        )
    except Exception as exc:
        st.error(f"Could not prepare the export files: {exc}")
        st.info("The error above should identify whether CSV or Excel generation failed.")

    st.markdown("**Search query used**")
    st.code(st.session_state.search_query)
else:
    st.info("Enter keywords in the sidebar and select **Search papers** to begin.")

st.divider()
st.caption("Data sources: Europe PMC and Crossref; OpenAlex is optional and disabled by default. Search combines public scholarly indexes; coverage varies by source and paywalled full text is not retrieved.")