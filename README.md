# Chemistry Paper Search

A local Streamlit application for searching scholarly literature and analysing chemistry research themes, reactions, functional groups, publication trends, citation signals, and possible research gaps.

## Portable USB version (Windows, macOS and Linux)

Portable setup scripts are included for 64-bit Windows, macOS (Intel and Apple Silicon), and common 64-bit Linux systems. See [PORTABLE_README.txt](PORTABLE_README.txt) for platform instructions.

- Windows: double-click `START_APP_WINDOWS.bat`.
- Linux: in a terminal in this folder, run `sh SETUP_PORTABLE_MAC_LINUX.sh`, then `sh START_APP_MAC_LINUX.command`.
- macOS: run `sh SETUP_PORTABLE_MAC_LINUX.sh` in Terminal, then launch `START_APP_MAC_LINUX.command`.

The setup downloads a private Python runtime and installs required packages into `.portable-runtime` on the USB drive. No separate Python installation is required. The Linux/macOS launcher refreshes its environment for the current mount location; package downloads are cached on the USB.

**Internet is required** for first-time setup and for searching Europe PMC. The app runs locally but is not an offline literature database. Supported targets are 64-bit Windows (x86-64/ARM64), macOS (Intel/Apple Silicon), and common glibc-based 64-bit Linux (x86-64/ARM64). Compatibility with all operating systems, 32-bit systems, Alpine Linux, or unusual hardware is not guaranteed.

## Run from an existing Python installation

1. Install Python 3.12 or newer from https://www.python.org/downloads/.
2. Open Command Prompt or a terminal in this folder.
3. Install dependencies: `python -m pip install -r requirements.txt`
4. Start: `python -m streamlit run app.py`

## Data source and scope

The application queries the Europe PMC public API. Results and trend figures reflect Europe PMC coverage and the selected search/retrieval settings; they are not complete cross-database counts for Scopus, Web of Science, SciFinder, ACS, Wiley, or ScienceDirect. It does not automate Shibboleth sign-in or scrape institutional database pages.

API information: https://europepmc.org/RestfulWebService
