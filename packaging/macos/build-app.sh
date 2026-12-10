#!/usr/bin/env bash
# Build locally installed dependencies only. Never download tools here.
set -euo pipefail
PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
VERSION="${1:?Usage: build-app.sh <version>}"
if [[ ! "$VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.-]+)?$ ]]; then
    printf 'Expected a three-part release version, optionally with a prerelease suffix.\n' >&2
    exit 1
fi
PYTHON="${PYTHON:-python3}"
PLIST_BUDDY="${PLIST_BUDDY:-/usr/libexec/PlistBuddy}"
BUILD_DIR="${BUILD_DIR:-$PROJECT_DIR/build/macos}"
DIST_DIR="${DIST_DIR:-$PROJECT_DIR/dist/macos}"
if [[ "$(uname -s)" != Darwin ]]; then
    printf 'Build this package on macOS with the system PC/SC framework.\n' >&2
    exit 1
fi
ARCH="$(uname -m)"
if [[ "$ARCH" != arm64 && "$ARCH" != x86_64 ]]; then
    printf 'Unsupported macOS architecture: %s\n' "$ARCH" >&2
    exit 1
fi
mkdir -p "$BUILD_DIR" "$DIST_DIR"
BUILD_DIR="$(cd -- "$BUILD_DIR" && pwd)"
DIST_DIR="$(cd -- "$DIST_DIR" && pwd)"
KEYCHAIN=""
KEYCHAIN_DIR=""
CERT_FILE=""
cleanup() {
    if [[ -n "$KEYCHAIN" ]]; then security delete-keychain "$KEYCHAIN" >/dev/null 2>&1 || true; fi
    if [[ -n "$KEYCHAIN_DIR" ]]; then rm -rf -- "$KEYCHAIN_DIR"; fi
    if [[ -n "$CERT_FILE" ]]; then rm -f -- "$CERT_FILE"; fi
}
trap cleanup EXIT

SIGNED=0
if [[ -n "${MACOS_CERT_P12:-}${APPLE_ID:-}${APPLE_TEAM_ID:-}${APPLE_APP_PASSWORD:-}" ]]; then
    : "${MACOS_CERT_P12:?Provide the base64 Developer ID P12 certificate}"
    : "${APPLE_ID:?Provide the notarisation Apple ID}"
    : "${APPLE_TEAM_ID:?Provide the notarisation team ID}"
    : "${APPLE_APP_PASSWORD:?Provide the notarisation app-specific password}"
    SIGNED=1
fi

PYTHONPATH="$PROJECT_DIR/src${PYTHONPATH:+:$PYTHONPATH}" "$PYTHON" -m PyInstaller --noconfirm --clean \
    --workpath "$BUILD_DIR/pyinstaller" --distpath "$DIST_DIR" "$PROJECT_DIR/packaging/netlabs-sim-studio.spec"
APP="$DIST_DIR/netLabs!UG SIM Studio.app"
test -d "$APP/Contents/MacOS"
iconutil -c icns "$PROJECT_DIR/packaging/macos/netlabs-sim-studio.iconset" -o "$BUILD_DIR/netlabs-sim-studio.icns"
install -m 644 "$BUILD_DIR/netlabs-sim-studio.icns" "$APP/Contents/Resources/netlabs-sim-studio.icns"
set_plist() {
    "$PLIST_BUDDY" -c "Set :$1 $2" "$APP/Contents/Info.plist" 2>/dev/null || \
        "$PLIST_BUDDY" -c "Add :$1 string $2" "$APP/Contents/Info.plist"
}
set_plist CFBundleIconFile netlabs-sim-studio.icns
set_plist CFBundleShortVersionString "${VERSION%%-*}"
set_plist CFBundleVersion "${VERSION%%-*}"

if [[ "$SIGNED" == 1 ]]; then
    CERT_FILE="$(mktemp "$BUILD_DIR/certificate.XXXXXX")"
    export CERT_FILE
    "$PYTHON" - <<'PY'
import base64
import os
from pathlib import Path
Path(os.environ['CERT_FILE']).write_bytes(base64.b64decode(os.environ['MACOS_CERT_P12'], validate=True))
PY
    KEYCHAIN_DIR="$(mktemp -d "$BUILD_DIR/keychain.XXXXXX")"
    KEYCHAIN="$KEYCHAIN_DIR/signing.keychain-db"
    KEYCHAIN_PASSWORD="$(openssl rand -hex 24)"
    security create-keychain -p "$KEYCHAIN_PASSWORD" "$KEYCHAIN"
    security set-keychain-settings -lut 21600 "$KEYCHAIN"
    security unlock-keychain -p "$KEYCHAIN_PASSWORD" "$KEYCHAIN"
    security import "$CERT_FILE" -k "$KEYCHAIN" -P "${MACOS_CERT_PASSWORD:-}" -T /usr/bin/codesign >/dev/null
    security set-key-partition-list -S apple-tool:,apple:,codesign: -s -k "$KEYCHAIN_PASSWORD" "$KEYCHAIN" >/dev/null
    IDENTITY="${MACOS_SIGN_IDENTITY:-$(security find-identity -v -p codesigning "$KEYCHAIN" | sed -n 's/.*"\(Developer ID Application:.*\)".*/\1/p' | head -n 1)}"
    if [[ -z "$IDENTITY" ]]; then
        printf 'The P12 must contain a Developer ID Application signing identity.\n' >&2
        exit 1
    fi
    # Sign nested Mach-O code first, then bundles from the inside out. Python
    # extension modules need the same identity as the hardened app executable.
    while IFS= read -r -d '' code; do
        if file -b "$code" | grep -q 'Mach-O'; then
            codesign --force --options runtime --timestamp --keychain "$KEYCHAIN" --sign "$IDENTITY" "$code"
        fi
    done < <(find "$APP/Contents" -type f -print0)
    while IFS= read -r -d '' bundle; do
        codesign --force --options runtime --timestamp --keychain "$KEYCHAIN" --sign "$IDENTITY" "$bundle"
    done < <(find "$APP/Contents" -depth -type d \( -name '*.framework' -o -name '*.app' -o -name '*.bundle' \) -print0)
    codesign --force --options runtime --timestamp --keychain "$KEYCHAIN" --sign "$IDENTITY" "$APP"
else
    codesign --force --deep --sign - "$APP"
fi
codesign --verify --deep --strict "$APP"

notarise() {
    xcrun notarytool submit "$1" --apple-id "$APPLE_ID" --team-id "$APPLE_TEAM_ID" \
        --password "$APPLE_APP_PASSWORD" --wait --output-format json > "$BUILD_DIR/notary-result.json"
    "$PYTHON" - "$BUILD_DIR/notary-result.json" <<'PY'
import json
import sys
from pathlib import Path
if json.loads(Path(sys.argv[1]).read_text())['status'] != 'Accepted':
    raise SystemExit('Notarisation was not accepted. Inspect the notary result in the build directory.')
PY
}
if [[ "$SIGNED" == 1 ]]; then
    ditto -c -k --sequesterRsrc --keepParent "$APP" "$BUILD_DIR/notarise-app.zip"
    notarise "$BUILD_DIR/notarise-app.zip"
    xcrun stapler staple "$APP"
    xcrun stapler validate "$APP"
    spctl --assess --type execute --verbose "$APP"
fi

# A drag-to-Applications image needs both the app and the symlink at its root.
STAGE="$BUILD_DIR/dmg-stage"
mkdir -p "$STAGE"
if [[ -d "$STAGE/netLabs!UG SIM Studio.app" ]]; then rm -rf -- "$STAGE/netLabs!UG SIM Studio.app"; fi
ditto "$APP" "$STAGE/netLabs!UG SIM Studio.app"
ln -sfn /Applications "$STAGE/Applications"
DMG="$DIST_DIR/netLabs-SIM-Studio-$VERSION-$ARCH.dmg"
hdiutil create -volname "netLabs!UG SIM Studio" -srcfolder "$STAGE" -ov -format UDZO "$DMG"
if [[ "$SIGNED" == 1 ]]; then
    codesign --force --timestamp --keychain "$KEYCHAIN" --sign "$IDENTITY" "$DMG"
    notarise "$DMG"
    xcrun stapler staple "$DMG"
    xcrun stapler validate "$DMG"
fi
printf 'App and DMG ready: %s\n' "$DMG"
if [[ "$SIGNED" == 0 ]]; then
    printf 'Ad-hoc signature only; see packaging/macos/README.md for first-launch instructions.\n'
fi
