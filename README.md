# Chemistry Paper Search

A local Streamlit application for searching scholarly literature and analysing chemistry research themes, reactions, functional groups, publication trends, citation signals, and possible research gaps.

## Portable USB version (Windows, macOS and Linux)

The repository includes launchers for 64-bit Windows, macOS (Intel and Apple Silicon), and common 64-bit Linux systems.

1. Copy the entire repository folder to a USB drive.
2. On Windows, double-click `START_APP_WINDOWS.bat`.
3. On macOS, run `SETUP_PORTABLE_MAC_LINUX.sh` in Terminal once, then open `START_APP_MAC_LINUX.command`.
4. On Linux, run `sh SETUP_PORTABLE_MAC_LINUX.sh` once, then `sh START_APP_MAC_LINUX.command`.

The first launch on each operating system downloads a private Python runtime and installs the required packages into `.portable-runtime` on the USB. You do not need to install Python separately. Each operating system gets a separate runtime folder, so the same USB can be prepared for multiple platforms.

See [PORTABLE_README.txt](PORTABLE_README.txt) for full instructions and limitations.

**Internet is still required** both for first-time setup and for searching Europe PMC. The app runs locally; it is not an offline copy of the literature database. Supported targets are 64-bit Windows (x86-64/ARM64), macOS (Intel/Apple Silicon), and common glibc-based 64-bit Linux (x86-64/ARM64). This does not guarantee compatibility with every OS, 32-bit systems, Alpine Linux, or unusual hardware.

## Run from an existing Python installation

1. Install Python 3.12 or newer from https://www.python.org/downloads/.
2. Open Command Prompt or a terminal in this folder.
3. Install dependencies: `python -m pip install -r requirements.txt`
4. Start: `python -m streamlit run app.py`

## Data source and scope

The application queries the Europe PMC public API. Results and trend figures therefore reflect Europe PMC coverage and the selected search/retrieval settings; they are not complete cross-database counts for Scopus, Web of Science, SciFinder, ACS, Wiley, or ScienceDirect. It does not automate Shibboleth sign-in or scrape institutional database pages. Browser access to institutional subscriptions does not itself provide API access.

API information: https://europepmc.org/RestfulWebService
