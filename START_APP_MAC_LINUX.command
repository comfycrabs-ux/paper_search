#!/bin/sh
set -eu
ROOT="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
cd "$ROOT"

OS_NAME="$(uname -s)"
MACHINE="$(uname -m)"
case "$MACHINE" in
  x86_64|amd64) ARCH_NAME="x86_64" ;;
  arm64|aarch64) ARCH_NAME="aarch64" ;;
  *) echo "Unsupported processor architecture: $MACHINE"; exit 1 ;;
esac
case "$OS_NAME" in
  Darwin) PLATFORM="macos" ;;
  Linux) PLATFORM="linux" ;;
  *) echo "Use this launcher on macOS or Linux."; exit 1 ;;
esac

CACHE_BASE="${XDG_CACHE_HOME:-$HOME/.cache}"
RUNTIME="$CACHE_BASE/paper-search-portable/$PLATFORM-$ARCH_NAME"
PYTHON="$RUNTIME/venv/bin/python"

echo "Preparing the app environment on this computer..."
/bin/sh "$ROOT/SETUP_PORTABLE_MAC_LINUX.sh"

if [ ! -x "$PYTHON" ]; then
  echo "ERROR: Setup finished but the environment's Python executable is missing."
  exit 1
fi

echo "Starting Chemistry Paper Search..."
"$PYTHON" -m streamlit run "$ROOT/app.py" --server.address 127.0.0.1 --server.port 8501
