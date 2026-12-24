CHEMISTRY PAPER SEARCH — PORTABLE USB VERSION

WHAT THIS IS
Portable launchers and setup scripts for 64-bit Windows, macOS (Intel and Apple
Silicon), and common 64-bit Linux systems.

MACOS AND LINUX
On the first run, internet access is required to download Python and dependencies.
Because some USB drives are mounted with "noexec", executable runtime files are
stored in a per-user cache on the computer (normally ~/.cache/paper-search-portable).
The app source and project files stay on the USB. Setup is performed separately
on each computer; later launches reuse its local runtime and package cache.

LINUX (USE A TERMINAL)
1. Open a terminal in the extracted project folder.
2. Run:
   sh SETUP_PORTABLE_MAC_LINUX.sh
3. Launch:
   sh START_APP_MAC_LINUX.command
4. Keep the terminal open while using the app. Press Ctrl+C to stop.

WINDOWS 10 / 11
Double-click START_APP_WINDOWS.bat. First setup downloads a private runtime.

macOS
Run sh SETUP_PORTABLE_MAC_LINUX.sh in Terminal, then launch
START_APP_MAC_LINUX.command (or run sh START_APP_MAC_LINUX.command).

MULTI-OS USE
Each platform/architecture has its own local runtime on each computer. Keep project
files together on the USB drive. The USB must be writable; exFAT is suitable for
sharing files between Windows and macOS.

IMPORTANT LIMITATIONS
- Internet is required for initial setup and literature searches (Europe PMC).
  The app runs locally but does not contain an offline literature database.
- Linux support is for common glibc-based 64-bit distributions, Intel/AMD or ARM64.
  Alpine Linux, 32-bit systems, and unusual architectures are not guaranteed.
- Some Linux distributions may lack system libraries required by Python packages.
- This setup stores runtime executable files on the host computer, not the USB,
  specifically to work around USB mount options such as noexec.
- To stop the app, press Ctrl+C in the terminal running it.

APP SOURCE
app.py is the source code. Runtime folders are created in the user's local cache.
