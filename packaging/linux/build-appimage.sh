#!/usr/bin/env bash
# Build on the oldest supported Linux distribution. No downloads are performed.
set -euo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/common.sh"
APPDIR="$DIST_DIR/netlabs-sim-studio.AppDir"
build_bundle
STAGE_DIR="$(mktemp -d "$BUILD_DIR/AppDir.XXXXXX")"
trap 'rm -rf -- "$STAGE_DIR"' EXIT
stage_bundle "$STAGE_DIR"
install -m 755 "$PROJECT_DIR/packaging/linux/AppRun" "$STAGE_DIR/AppRun"
ln -s usr/share/applications/netlabs-sim-studio.desktop "$STAGE_DIR/netlabs-sim-studio.desktop"
ln -s usr/share/icons/hicolor/scalable/apps/netlabs-sim-studio.svg "$STAGE_DIR/netlabs-sim-studio.svg"
# Replace only the generated AppDir after staging succeeds.
rm -rf -- "$APPDIR"
mv -- "$STAGE_DIR" "$APPDIR"
if command -v appimagetool >/dev/null 2>&1; then
    ARCH="${ARCH:-$(uname -m)}" appimagetool "$APPDIR" "$DIST_DIR/netlabs-sim-studio-$(uname -m).AppImage"
else
    printf 'AppDir ready at %s\nappimagetool is not on PATH; stopping after AppDir.\n' "$APPDIR"
fi
