#!/usr/bin/env bash
# Shared, offline onedir build and filesystem layout for Debian and AppImage.
# Source this file from a builder; BUNDLE_DIR reuses a previously built onedir.
PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
PYTHON="${PYTHON:-${PY:-python3}}"
BUILD_DIR="${BUILD_DIR:-$PROJECT_DIR/build/linux}"
DIST_DIR="${DIST_DIR:-$PROJECT_DIR/dist/linux}"

build_bundle() {
    mkdir -p "$BUILD_DIR" "$DIST_DIR"
    if [[ -z "${BUNDLE_DIR:-}" ]]; then
        PYINSTALLER_CONFIG_DIR="${PYINSTALLER_CONFIG_DIR:-$BUILD_DIR/pyinstaller-cache}" \
            PYTHONPATH="$PROJECT_DIR/src${PYTHONPATH:+:$PYTHONPATH}" "$PYTHON" -m PyInstaller --noconfirm --clean \
            --workpath "$BUILD_DIR/pyinstaller" --distpath "$DIST_DIR" "$PROJECT_DIR/packaging/netlabs-sim-studio.spec"
        BUNDLE_DIR="$DIST_DIR/netlabs-sim-studio"
    fi
    if [[ ! -x "$BUNDLE_DIR/netlabs-sim-studio" ]]; then
        printf 'Missing onedir executable: %s/netlabs-sim-studio\n' "$BUNDLE_DIR" >&2
        return 1
    fi
}

stage_bundle() {
    local stage_root="$1" size
    mkdir -p "$stage_root/opt" "$stage_root/usr/bin" "$stage_root/usr/share/applications" \
        "$stage_root/usr/share/icons/hicolor/scalable/apps"
    cp -a "$BUNDLE_DIR" "$stage_root/opt/netlabs-sim-studio"
    ln -s ../../opt/netlabs-sim-studio/netlabs-sim-studio "$stage_root/usr/bin/netlabs-sim-studio"
    install -m 644 "$PROJECT_DIR/packaging/linux/netlabs-sim-studio.desktop" "$stage_root/usr/share/applications/"
    install -m 644 "$PROJECT_DIR/packaging/linux/netlabs-sim-studio.svg" \
        "$stage_root/usr/share/icons/hicolor/scalable/apps/"
    for size in 16 32 48 64 128 256 512; do
        install -D -m 644 "$PROJECT_DIR/src/netlabs_sim_studio/gui/assets/brand/icon-$size.png" \
            "$stage_root/usr/share/icons/hicolor/${size}x${size}/apps/netlabs-sim-studio.png"
    done
    # mktemp creates a private (0700) root and the builder may use umask 0002.
    # Packages and AppDirs must be traversable by their eventual normal user.
    find "$stage_root" -type d -exec chmod 755 {} +
    find "$stage_root" -type f -perm /111 -exec chmod 755 {} +
    find "$stage_root" -type f ! -perm /111 -exec chmod 644 {} +
}
