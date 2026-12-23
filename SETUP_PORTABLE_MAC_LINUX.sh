#!/bin/sh
set -eu

ROOT="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
OS_NAME="$(uname -s)"
MACHINE="$(uname -m)"

case "$MACHINE" in
  x86_64|amd64) ARCH_NAME="x86_64" ;;
  arm64|aarch64) ARCH_NAME="aarch64" ;;
  *) echo "Unsupported processor architecture: $MACHINE"; exit 1 ;;
esac

case "$OS_NAME" in
  Darwin)
    PLATFORM="macos"
    if [ "$ARCH_NAME" = "x86_64" ]; then UV_TARGET="x86_64-apple-darwin"; else UV_TARGET="aarch64-apple-darwin"; fi
    ;;
  Linux)
    PLATFORM="linux"
    if [ "$ARCH_NAME" = "x86_64" ]; then UV_TARGET="x86_64-unknown-linux-gnu"; else UV_TARGET="aarch64-unknown-linux-gnu"; fi
    ;;
  *)
    echo "This setup script supports macOS and Linux."
    exit 1
    ;;
esac

RUNTIME="$ROOT/.portable-runtime/$PLATFORM-$ARCH_NAME"
UV="$RUNTIME/uv"
VENV="$RUNTIME/venv"
DOWNLOADS="$RUNTIME/uv-download"
mkdir -p "$RUNTIME" "$DOWNLOADS"
export UV_PYTHON_INSTALL_DIR="$RUNTIME/python"
export UV_CACHE_DIR="$RUNTIME/cache"

if [ ! -x "$UV" ]; then
  echo "Downloading the small setup utility..."
  ARCHIVE="$RUNTIME/uv.tar.gz"
  curl -fL "https://github.com/astral-sh/uv/releases/latest/download/uv-$UV_TARGET.tar.gz" -o "$ARCHIVE"
  tar -xzf "$ARCHIVE" -C "$DOWNLOADS"
  FOUND_UV="$(find "$DOWNLOADS" -type f -name uv | head -n 1)"
  if [ -z "$FOUND_UV" ]; then echo "Could not find uv in the downloaded archive."; exit 1; fi
  cp "$FOUND_UV" "$UV"
  chmod +x "$UV"
fi

echo "Installing a private Python runtime on this USB drive..."
"$UV" python install 3.12

echo "Creating the portable app environment..."
"$UV" venv --python 3.12 --python-preference only-managed "$VENV"

echo "Installing the app and its libraries..."
"$UV" pip install --python "$VENV/bin/python" -r "$ROOT/requirements.txt"

echo ""
echo "Portable setup is complete for this $PLATFORM computer."
echo "You can now use START_APP_MAC_LINUX.command."
