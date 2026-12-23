CHEMISTRY PAPER SEARCH — PORTABLE USB VERSION

WHAT THIS IS
This folder contains the Chemistry Paper Search application and setup/launchers for
64-bit Windows, macOS (Intel and Apple Silicon), and common 64-bit Linux systems.

You do not need to install Python yourself. The first time you launch the app on
each operating system, its launcher downloads a private Python runtime and the
required libraries into this folder on the USB drive. This first setup requires
an internet connection and can take several minutes.

HOW TO USE IT

WINDOWS 10 / 11
1. Open this folder on the USB drive.
2. Double-click START_APP_WINDOWS.bat.
3. On first use, allow the setup to finish. The app then starts in your browser.

macOS
1. Open this folder on the USB drive.
2. If macOS blocks the launcher, open Terminal, type "sh " (including the space),
   drag SETUP_PORTABLE_MAC_LINUX.sh into Terminal, and press Enter once.
3. After setup, run START_APP_MAC_LINUX.command. If needed, right-click it and
   choose Open.

LINUX
1. Open a terminal in this folder.
2. Run: sh SETUP_PORTABLE_MAC_LINUX.sh
3. Then run: sh START_APP_MAC_LINUX.command

USING THE USB ON MORE THAN ONE OPERATING SYSTEM
Run the launcher once on each computer/operating system. Each platform gets its
own runtime folder, so Windows, macOS and Linux installations can coexist on the
same USB drive. The USB must have enough free space for the runtimes and packages.

IMPORTANT LIMITATIONS
- The application runs on your computer, but literature searches still contact
  the Europe PMC online API. An internet connection is required to search.
- The first setup also needs internet access to download Python and libraries.
- This supports 64-bit Windows (Intel/AMD or ARM64), macOS (Intel or Apple
  Silicon), and common glibc-based 64-bit Linux distributions (Intel/AMD or ARM64).
  It does not promise support for every operating system, old 32-bit computers,
  Alpine Linux, or unusual processor architectures.
- Keep this whole folder together on the USB. Do not move individual files out
  of it. Do not rename the .portable-runtime folder.
- The USB drive must allow files to be written. exFAT is a suitable format for
  sharing between Windows and macOS.
- To stop the app, return to the terminal/command window and press Ctrl+C.

APP SOURCE
The app.py file in this folder is the application source. The runtime folders
are generated automatically and are not stored in the GitHub repository.
