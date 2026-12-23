from __future__ import annotations

import io
import re
import time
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
    keywords_raw = st.text_area(
        "Keywords or phrases (one per line)",
        value="catalysis\nphotocatalysis",
        help='Use one keyword or phrase per line. Phrases can be written in quotation marks.',
    )
    logic = st.radio("Combine terms", ["Any term (OR)", "All terms (AND)"], horizontal=False)
    year_now = date.today().year
    year_range = st.slider("Publication years", 1900, year_now, (2000, year_now))
    retrieve_all = st.checkbox("Retrieve all matching papers (no cap)", value=True, help="Fetch every matching record using paginated requests. Very broad searches can take a while.")
    max_results = None if retrieve_all else st.select_slider("Maximum papers to retrieve", options=[1000, 5000, 10000, 25000, 50000, 100000], value=10000)
    include_preprints = st.checkbox("Include preprints", value=False)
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


def request_with_retry(url: str, *, params: dict[str, Any], timeout: int = REQUEST_TIMEOUT) -> requests.Response:
    """Retry transient API disconnects and timeouts with exponential backoff."""
    last_error: Exception | None = None
    for attempt in range(6):
        try:
            response = requests.get(url, params=params, timeout=timeout, headers={"User-Agent": "ChemistryPaperSearch/1.1 (academic research)"})
            response.raise_for_status()
            return response
        except (ConnectionError, Timeout, requests.HTTPError) as exc:
            last_error = exc
            status = getattr(getattr(exc, "response", None), "status_code", None)
            if status not in (None, 429, 500, 502, 503, 504):
                raise
            if attempt == 5:
                break
            retry_after = getattr(getattr(exc, "response", None), "headers", {}).get("Retry-After")
            try:
                delay = min(60, float(retry_after)) if retry_after else min(30, 1.5 ** attempt)
            except (TypeError, ValueError):
                delay = min(30, 1.5 ** attempt)
            time.sleep(delay)
    raise requests.RequestException(f"Europe PMC request failed after 6 attempts: {last_error}") from last_error


def fetch_papers(query: str, limit: int | None) -> list[dict[str, Any]]:
    papers: list[dict[str, Any]] = []
    cursor = "*"
    progress = st.progress(0, text="Retrieving article records from Europe PMC…")
    try:
        while limit is None or len(papers) < limit:
            page_size = PAGE_SIZE if limit is None else min(PAGE_SIZE, limit - len(papers))
            response = request_with_retry(API_URL, params={"query": query, "format": "json", "pageSize": page_size, "cursorMark": cursor, "resultType": "core", "sort": "PUB_YEAR desc"})
            payload = response.json()
            batch = payload.get("resultList", {}).get("result", [])
            if not batch:
                break
            papers.extend(batch)
            progress.progress(min(1.0, len(papers) / limit) if limit else 0.0, text=f"Retrieved {len(papers):,} records…")
            next_cursor = payload.get("nextCursorMark")
            if not next_cursor or next_cursor == cursor or len(batch) < page_size:
                break
            cursor = next_cursor
            time.sleep(0.25)
    finally:
        progress.empty()
    return papers if limit is None else papers[:limit]


@st.cache_data(show_spinner=False, ttl=3600)
def get_year_hit_count(base_query: str, year: int) -> int:
    """Ask Europe PMC for its total hit count for one calendar publication year."""
    year_query = f"({base_query}) AND PUB_YEAR:{year}"
    response = request_with_retry(API_URL, params={"query": year_query, "format": "json", "pageSize": 1, "resultType": "lite"})
    return int(response.json().get("hitCount", 0))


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
        })
    df = pd.DataFrame(rows)
    if not df.empty:
        df = df.drop_duplicates(subset=["DOI", "Title"], keep="first")
        df["Year"] = pd.to_numeric(df["Year"], errors="coerce").astype("Int64")
        df["Citation count"] = pd.to_numeric(df["Citation count"], errors="coerce").fillna(0).astype(int)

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


TOPIC_STOPWORDS = set("""a an the and or but if while with without of to in on for from by as at into over under between during through about against after before above below up down out off again further then once here there when where why how all any both each few more most other some such no nor not only own same so than too very can will just should now is are was were be been being have has had do does did this that these those it its their theirs them they we our ours you your yours i me my mine he she his her who whom which what paper papers study studies article articles research result results""".split())


def extract_topics(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Extract transparent frequency-based topic terms from titles and abstracts."""
    if df.empty:
        return pd.DataFrame(columns=["Term", "Frequency"]), pd.DataFrame(columns=["Year", "Term", "Frequency"])
    records: list[dict[str, Any]] = []
    for _, row in df.iterrows():
        year = row.get("Year")
        text = f"{row.get('Title', '')} {row.get('Abstract', '')}".lower()
        tokens = re.findall(r"[a-z][a-z-]{2,}", text)
        tokens = [token.strip("-") for token in tokens]
        tokens = [token for token in tokens if len(token) >= 3 and token not in TOPIC_STOPWORDS and not token.isdigit()]
        for token in set(tokens):
            records.append({"Year": int(year) if pd.notna(year) else None, "Term": token, "Frequency": tokens.count(token)})
    if not records:
        return pd.DataFrame(columns=["Term", "Frequency"]), pd.DataFrame(columns=["Year", "Term", "Frequency"])
    word_df = pd.DataFrame(records)
    overall = word_df.groupby("Term", as_index=False)["Frequency"].sum().sort_values("Frequency", ascending=False).head(30)
    yearly = word_df.dropna(subset=["Year"]).groupby(["Year", "Term"], as_index=False)["Frequency"].sum()
    return overall.reset_index(drop=True), yearly.reset_index(drop=True)


def get_database_trends(terms: list[str], logic: str, years: tuple[int, int], include_preprints: bool) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Retrieve yearly total counts from the API, independent of the papers table result cap."""
    keyword_records = []
    total_records = []
    year_list = list(range(years[0], years[1] + 1))
    work_total = len(year_list) * (len(terms) + 1)
    progress = st.progress(0, text="Counting matching papers by year from Europe PMC…")
    done = 0

    def make_unbounded_query(terms_for_query: list[str], operator: str) -> str:
        joined = (f" {operator} ").join(quote_term(term) for term in terms_for_query)
        query = f"({joined})"
        if not include_preprints:
            query += " AND NOT PREPRINT:y"
        return query

    try:
        for term in terms:
            term_query = make_unbounded_query([term], "OR")
            for year in year_list:
                count = get_year_hit_count(term_query, year)
                keyword_records.append({"Year": year, "Keyword": term, "Paper count": count})
                done += 1
                progress.progress(done / work_total, text=f"Counting yearly matches: {term} — {year}")
        combined_query = make_unbounded_query(terms, "OR" if logic.startswith("Any") else "AND")
        for year in year_list:
            count = get_year_hit_count(combined_query, year)
            total_records.append({"Year": year, "Papers": count})
            done += 1
            progress.progress(done / work_total, text=f"Counting total matches: {year}")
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
        with st.spinner("Searching Europe PMC and retrieving article metadata…"):
            try:
                results = fetch_papers(query, max_results)
                st.session_state.papers_df = normalize(results)
                st.session_state.search_terms = terms
                st.session_state.search_query = query
                st.session_state.retrieved_count = len(results)
                trend_keywords, trend_totals = get_database_trends(terms, logic, year_range, include_preprints)
                st.session_state.trend_keywords = trend_keywords
                st.session_state.trend_totals = trend_totals
            except requests.RequestException as exc:
                st.error(f"Could not reach Europe PMC: {exc}")
            except (ValueError, KeyError) as exc:
                st.error(f"The response could not be processed: {exc}")

df = st.session_state.papers_df
if not df.empty:
    st.success(
        f"Retrieved {len(df):,} unique paper records for the papers table. "
        "The timeline uses database hit counts and is not limited by this retrieval cap."
    )
    tab_trends, tab_topics, tab_results = st.tabs(["Publication trends", "Topic analysis", "Papers"])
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
            bar = px.bar(total_by_year, x="Year", y="Papers", title="All papers matching the combined search per year")
            bar.update_layout(xaxis_title="Publication year", yaxis_title="Matching database records", xaxis=dict(dtick=5, tickformat="d"))
            st.plotly_chart(bar, use_container_width=True)
        st.caption(
            "These annual counts come from Europe PMC's total hitCount for each year, independently of the capped paper list. "
            "Keyword lines may overlap because a paper can match multiple terms. Europe PMC coverage varies by journal and publication type."
        )

    with tab_topics:
        st.subheader("Most frequent topic terms")
        st.caption("This is a transparent, frequency-based exploration of words appearing in titles and abstracts, not an AI-generated classification. Closely related terms may appear separately (for example, catalyst and catalysis).")
        topic_overall, topic_yearly = extract_topics(df)
        if topic_overall.empty:
            st.info("No title or abstract text was available for topic analysis.")
        else:
            topic_chart = px.bar(topic_overall.head(20).sort_values("Frequency"), x="Frequency", y="Term", orientation="h", title="Top 20 terms across retrieved papers")
            topic_chart.update_layout(xaxis_title="Term frequency", yaxis_title="", height=650)
            st.plotly_chart(topic_chart, use_container_width=True)
            st.dataframe(topic_overall, use_container_width=True, hide_index=True)
            if not topic_yearly.empty:
                top_terms = topic_overall.head(12)["Term"].tolist()
                yearly_top = topic_yearly[topic_yearly["Term"].isin(top_terms)]
                yearly_chart = px.line(yearly_top, x="Year", y="Frequency", color="Term", markers=True, title="How the most frequent terms change by publication year")
                yearly_chart.update_layout(xaxis_title="Publication year", yaxis_title="Term frequency", hovermode="x unified")
                st.plotly_chart(yearly_chart, use_container_width=True)
                pivot = yearly_top.pivot(index="Term", columns="Year", values="Frequency").fillna(0)
                st.dataframe(pivot, use_container_width=True)
            st.caption(f"Topic terms are derived from the {len(df):,} papers currently retrieved. Results may be incomplete when retrieval is capped, and word frequency is not the same as topic importance.")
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
        excel_buffer = io.BytesIO()
        with pd.ExcelWriter(excel_buffer, engine="openpyxl") as writer:
            df.to_excel(writer, index=False, sheet_name="Papers")
            st.session_state.trend_keywords.to_excel(writer, index=False, sheet_name="Keyword trends")
            st.session_state.trend_totals.to_excel(writer, index=False, sheet_name="Combined yearly counts")
            topic_overall, topic_yearly = extract_topics(df)
            topic_overall.to_excel(writer, index=False, sheet_name="Topic terms")
            topic_yearly.to_excel(writer, index=False, sheet_name="Topic terms by year")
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
st.caption("Data source: Europe PMC. This app searches article titles and abstracts through a public API; it does not sign in to university database websites or retrieve paywalled full text.")
