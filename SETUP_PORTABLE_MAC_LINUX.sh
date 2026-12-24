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
UV_DOWNLOADS="$RUNTIME/uv-download"
VENV="$RUNTIME/venv"
mkdir -p "$RUNTIME" "$UV_DOWNLOADS"

# Keep the managed Python installation and package cache on the USB drive.
export UV_PYTHON_INSTALL_DIR="$RUNTIME/python"
export UV_CACHE_DIR="$RUNTIME/cache"

if [ ! -x "$UV" ]; then
  echo "Downloading uv (the portable Python setup utility)..."
  ARCHIVE="$RUNTIME/uv.tar.gz"
  curl -fL "https://github.com/astral-sh/uv/releases/latest/download/uv-$UV_TARGET.tar.gz" -o "$ARCHIVE"
  # Linux USB filesystems commonly do not permit ownership changes. Suppress
  # archive ownership restoration on Linux; macOS uses its native tar behavior.
  if [ "$OS_NAME" = "Linux" ]; then
    tar --no-same-owner -xzf "$ARCHIVE" -C "$UV_DOWNLOADS"
  else
    tar -xzf "$ARCHIVE" -C "$UV_DOWNLOADS"
  fi
  FOUND_UV="$(find "$UV_DOWNLOADS" -type f -name uv | head -n 1)"
  if [ -z "$FOUND_UV" ]; then
    echo "ERROR: The downloaded archive did not contain the uv executable."
    exit 1
  fi
  cp "$FOUND_UV" "$UV"
  chmod +x "$UV"
fi

echo "Ensuring the private Python 3.12 runtime is present..."
"$UV" python install 3.12

# Rebuild the environment each time setup is invoked. This avoids stale absolute
# paths when the USB drive is mounted at a different location on another machine.
echo "Creating a fresh app environment at the current USB location..."
"$UV" venv --clear --python 3.12 --python-preference only-managed "$VENV"

echo "Installing the app dependencies (cached packages are reused)..."
"$UV" pip install --python "$VENV/bin/python" -r "$ROOT/requirements.txt"

echo ""
echo "Setup completed for $PLATFORM ($ARCH_NAME)."
