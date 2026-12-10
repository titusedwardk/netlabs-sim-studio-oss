# Linux reader access

SIM Studio uses pyscard and the system PC/SC service. Install your distribution's
`pcscd`, PC/SC libraries and a CCID driver (commonly `libccid`). On Debian/Ubuntu,
the runtime packages are typically `pcscd libpcsclite1 libccid`. Start the service
or its socket with your distribution's service manager.

Run the GUI as your normal user. The AppImage does not bundle a privileged
daemon, add groups, modify udev rules or bypass polkit. Follow the distribution's
PC/SC polkit policy for local user access. Some reader drivers also need a
device-specific udev rule or a group supplied by the distribution. Use the
reader manufacturer's documented USB IDs and permissions; avoid world-writable
USB rules. Re-login after any group change.

Close other SIM tools that may hold an exclusive connection. Troubleshoot reader
discovery separately from card programming; do not test ADM values to diagnose
permissions. The application can be exercised with `--fake` without a reader.

Build using `PYTHON=/path/to/venv/bin/python packaging/linux/build-appimage.sh`.
The environment must already contain PyInstaller and the project dependencies.
The script performs no downloads. With `appimagetool` on PATH it produces an
AppImage; otherwise it leaves a complete AppDir. External PC/SC libraries and
reader drivers must be compatible with the target distribution. Build on
Ubuntu 22.04 for the supported Linux baseline and verify on the deployment host.

Build a Debian package with
`PYTHON=/path/to/venv/bin/python packaging/linux/build-deb.sh 0.1.0`.
Both builders accept `BUILD_DIR` and `DIST_DIR` overrides. To package an existing
onedir without rebuilding it, set `BUNDLE_DIR=/path/to/dist/netlabs-sim-studio`.
The shared layout installs the application in `/opt/netlabs-sim-studio`, with a
launcher in `/usr/bin`, a desktop entry and icons from 16 to 512 pixels. The
Debian package declares its PC/SC and Qt runtime dependencies and enables
`pcscd.socket` when configured on a systemd host. Removing SIM Studio leaves this
shared service running for other PC/SC applications.

Check a frozen build without hardware or access to your saved settings/vault:
`/path/to/netlabs-sim-studio --self-test`. It uses an isolated temporary data
directory and the offscreen Qt platform, checks every bundled visual asset and
the runtime dependencies, and opens the full GUI on an in-memory SJA5 card.
`--version` prints the application version without starting Qt.
