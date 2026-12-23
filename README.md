# Chemistry Paper Search

A beginner-friendly local Streamlit application for searching scholarly literature and examining publication frequency over time.

## Run on Windows

1. Install Python 3.11 or newer from https://www.python.org/downloads/ (select Add Python to PATH).
2. Open Command Prompt in this folder.
3. Install dependencies: `py -m pip install -r requirements.txt`
4. Start: `py -m streamlit run app.py`
5. Streamlit opens the application in your browser; it runs locally.

## Features

- Search Europe PMC article titles and abstracts with keywords or phrases.
- Combine terms with OR or AND, restrict publication years, and set a retrieval cap.
- Explore annual keyword trends and overall retrieved papers per year.
- Filter results, inspect abstracts, and export CSV or Excel.

## Scope and limitations

This first version queries the Europe PMC public API. The trend figures are based on the retrieved, capped records and are not complete cross-database counts for Scopus, Web of Science, SciFinder, ACS, Wiley, or ScienceDirect. It does not automate Shibboleth sign-in or scrape institutional database pages. Browser button-click access does not itself provide API access. Additional integrations can be added subject to provider support and University of Birmingham guidance.

API information: https://europepmc.org/RestfulWebService
