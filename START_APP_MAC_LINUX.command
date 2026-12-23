#!/bin/sh
set -eu
ROOT="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
cd "$ROOT"

OS_NAME="$(uname -s)"
MACHINE="$(uname -m)"
case "$MACHINE" in
  x86_64|amd64) ARCH_NAME="x86_64" ;;
  arm64|aarch64) ARCH_NAME="aarch64" ;;
  *) echo "Unsupported processor architecture: $MACHINE"; read -r _; exit 1 ;;
esac
case "$OS_NAME" in
  Darwin) PLATFORM="macos" ;;
  Linux) PLATFORM="linux" ;;
  *) echo "Use this launcher on macOS or Linux."; read -r _; exit 1 ;;
esac

PYTHON="$ROOT/.portable-runtime/$PLATFORM-$ARCH_NAME/venv/bin/python"
if [ ! -x "$PYTHON" ]; then
  echo "First-time setup is needed. An internet connection is required."
  /bin/sh "$ROOT/SETUP_PORTABLE_MAC_LINUX.sh"
fi

echo "Starting Chemistry Paper Search..."
"$PYTHON" -m streamlit run "$ROOT/app.py" --server.address 127.0.0.1 --server.port 8501
