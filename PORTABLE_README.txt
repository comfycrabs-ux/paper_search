CHEMISTRY PAPER SEARCH — PORTABLE USB VERSION

WHAT THIS IS
Portable launchers and setup scripts for 64-bit Windows, macOS (Intel and Apple
Silicon), and common 64-bit Linux systems.

FIRST SETUP
Each operating system needs internet access on its first setup. The setup downloads
a private Python runtime and required packages into .portable-runtime on the USB.
You do not need to install Python separately.

LINUX (USE A TERMINAL)
1. Open a terminal.
2. Change into the extracted project folder. One easy way: in your file manager,
   open the folder, right-click an empty area, and choose "Open in Terminal".
3. Run this command:
   sh SETUP_PORTABLE_MAC_LINUX.sh
4. When it finishes, launch the app with:
   sh START_APP_MAC_LINUX.command
5. Keep that terminal window open while using the app. Press Ctrl+C in it to stop.

The Linux launcher now refreshes the environment each time, so it can adapt if
the USB is plugged into a computer where it has a different mount location.
Packages are cached on the USB, so later setup runs should be quicker.

WINDOWS 10 / 11
Double-click START_APP_WINDOWS.bat. First setup downloads the private runtime.

macOS
Run sh SETUP_PORTABLE_MAC_LINUX.sh in Terminal once, then launch
START_APP_MAC_LINUX.command (or use sh START_APP_MAC_LINUX.command in Terminal).

MULTI-OS USE
Each platform/architecture uses a separate runtime folder. Keep all files together
on the USB drive. The USB must be writable and have enough space. exFAT is a
suitable format for sharing files between Windows and macOS.

IMPORTANT LIMITATIONS
- Internet is required for initial setup and for literature searches (Europe PMC).
  The app runs locally but does not contain an offline literature database.
- Linux support is for common glibc-based 64-bit distributions, Intel/AMD or ARM64.
  Alpine Linux, 32-bit systems, and unusual architectures are not guaranteed.
- Some Linux distributions may lack system libraries required by Python packages.
  If setup reports an error, copy the full terminal error text.
- To stop the app, press Ctrl+C in the terminal running it.

APP SOURCE
app.py is the source code. Runtime folders are created on the USB by setup.
