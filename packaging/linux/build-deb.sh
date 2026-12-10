#!/usr/bin/env bash
# Build an offline, unprivileged Debian package from the frozen onedir.
set -euo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/common.sh"
if [[ $# != 1 ]] || [[ ! "$1" =~ ^[0-9][A-Za-z0-9.+~:-]*$ ]]; then
    printf 'Usage: %s <version>\n' "$0" >&2
    exit 2
fi
VERSION="$1"
dpkg --validate-version "$VERSION"
ARCH="${DEB_ARCH:-$(dpkg --print-architecture)}"
build_bundle
STAGE_DIR="$(mktemp -d "$BUILD_DIR/deb.XXXXXX")"
trap 'rm -rf -- "$STAGE_DIR"' EXIT
stage_bundle "$STAGE_DIR"
INSTALLED_SIZE="$(du -sk "$STAGE_DIR" | cut -f1)"
install -d -m 755 "$STAGE_DIR/DEBIAN"
cat > "$STAGE_DIR/DEBIAN/control" <<EOF
Package: netlabs-sim-studio
Version: $VERSION
Section: utils
Priority: optional
Architecture: $ARCH
Maintainer: netLabs!UG <info@netlabsug.org>
Installed-Size: $INSTALLED_SIZE
Depends: pcscd, libccid, libpcsclite1, libxcb-cursor0, libegl1, libxkbcommon-x11-0
Homepage: https://github.com/titusedwardk/netlabs-sim-studio-oss
Description: Desktop USIM and ISIM card programmer
 Read, decode, plan and program SIM cards with pySim and a PC/SC reader.
 Includes an offline fake-card mode for training and build verification.
EOF
chmod 644 "$STAGE_DIR/DEBIAN/control"
install -m 755 "$PROJECT_DIR/packaging/linux/postinst" "$STAGE_DIR/DEBIAN/postinst"
install -m 755 "$PROJECT_DIR/packaging/linux/prerm" "$STAGE_DIR/DEBIAN/prerm"
PACKAGE="$DIST_DIR/netlabs-sim-studio_${VERSION}_${ARCH}.deb"
dpkg-deb --build --root-owner-group "$STAGE_DIR" "$PACKAGE"
dpkg-deb -I "$PACKAGE"
dpkg-deb -c "$PACKAGE" > "$DIST_DIR/netlabs-sim-studio_${VERSION}_${ARCH}.contents.txt"
if command -v lintian >/dev/null 2>&1; then
    lintian "$PACKAGE"
else
    printf 'lintian is not on PATH; metadata and contents checked with dpkg-deb.\n'
fi
printf 'Debian package ready: %s\n' "$PACKAGE"
