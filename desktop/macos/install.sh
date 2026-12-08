#!/bin/sh
set -eu
umask 077

if [ "$(uname -s)" != Darwin ]; then
    printf '%s\n' 'Run this installer on macOS 12 or later.' >&2
    exit 1
fi
if [ "$#" -gt 1 ]; then
    printf '%s\n' 'Usage: /bin/sh install.sh [applications-directory]' >&2
    exit 2
fi
if [ "$(sw_vers -productVersion | cut -d. -f1)" -lt 12 ]; then
    printf '%s\n' 'EuroPortfolio requires macOS 12 or later.' >&2
    exit 1
fi

kit=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
if [ ! -f "$kit/payload/frontend/dist/index.html" ] || [ ! -f "$kit/AppIcon.icns" ]; then
    printf '%s\n' 'Extract the complete EuroPortfolio developer kit ZIP before installing.' >&2
    exit 1
fi

python=${EUROPORTFOLIO_PYTHON:-python3}
if ! command -v "$python" >/dev/null 2>&1 || ! "$python" -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then
    printf '%s\n' 'Install Python 3.11 or later, then run this installer again.' >&2
    exit 1
fi
if ! /usr/bin/xcrun --find swiftc >/dev/null 2>&1; then
    printf '%s\n' 'Install the Apple Command Line Tools with xcode-select --install, then retry.' >&2
    exit 1
fi

applications=${1:-"$HOME/Applications"}
mkdir -p -- "$applications"
applications=$(CDPATH='' cd -- "$applications" && pwd)
installed="$applications/EuroPortfolio.app"
if [ -e "$installed" ] || [ -L "$installed" ]; then
    printf 'An app already exists at %s. Choose another directory or move the existing app first.\n' "$installed" >&2
    exit 1
fi

stage=$(mktemp -d "$applications/.EuroPortfolio-install.XXXXXX")
trap 'rm -rf -- "$stage"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
app="$stage/EuroPortfolio.app"
resources="$app/Contents/Resources"
mkdir -p "$app/Contents/MacOS" "$resources"
cp "$kit/Info.plist" "$app/Contents/Info.plist"
cp "$kit/AppIcon.icns" "$resources/AppIcon.icns"
cp -R "$kit/payload" "$resources/app"

printf '%s\n' 'Preparing the bundled Python environment…'
"$python" -m venv --copies "$resources/runtime"
"$resources/runtime/bin/python" -m pip install --disable-pip-version-check -r "$resources/app/backend/requirements.txt"

printf '%s\n' 'Building the native EuroPortfolio window…'
/usr/bin/xcrun swiftc -swift-version 5 -O -target "$(uname -m)-apple-macos12.0" \
    -framework AppKit -framework WebKit "$kit/EuroPortfolio.swift" \
    -o "$app/Contents/MacOS/EuroPortfolio"
/usr/bin/plutil -lint "$app/Contents/Info.plist"
/usr/bin/codesign --force --sign - "$app"
/usr/bin/codesign --verify "$app"

# macOS mv -n keeps a concurrently created destination untouched.
mv -n "$app" "$applications/"
if [ -e "$app" ]; then
    printf '%s\n' 'An app appeared at the install destination. Choose another directory and retry.' >&2
    exit 1
fi
printf 'Installed %s\nOpen EuroPortfolio.app in Finder.\n' "$installed"
