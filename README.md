# netLabs!UG SIM Studio

A PySide6 desktop application for reading and programming USIM/ISIM cards on
the netLabs!UG 5G SA testbed. It uses pySim as a library and PC/SC for card-reader
access. A command-line companion, `netlabs-sim`, uses the same engine.

Read a card, prepare changes, review the differences, and apply them with
read-back verification. The app covers subscriber identity, network selection,
authentication keys, AKA testing, service tables, ISIM, SUCI, PINs, credential
storage, batch programming, and subscriber provisioning for Open5GS/PyHSS.

**Pre-release:** the test suites pass with fake cards, but no physical reader or card has been validated yet, and no installer has been published. The installation section describes the release targets. See the [release procedure](docs/release.md) and the [hardware checklist](docs/hardware-validation.md).

## Screenshots

Actual app captures from the screenshot tool, using an in-memory sysmoISIM-SJA5
and synthetic public card data. No reader, real credentials, or live core was used.

![Overview in the light theme: identity, network, location, and service summaries](docs/images/overview-light.png)

![Network editor in the dark theme: the test PLMN preset and network-list controls](docs/images/network-dark.png)

To regenerate these captures, see [screenshot instructions](docs/release.md#documentation-screenshots).

## Install

Use an artifact from the project's release page once a release is available.
Check its checksum against `SHA256SUMS` from that same release and select the
correct operating system and architecture. Python is bundled in the installers.

### Ubuntu / Debian (amd64)

The primary installer target is a `.deb`:

```sh
sudo apt install ./netlabs-sim-studio_0.1.0_amd64.deb
netlabs-sim-studio --fake=sysmo-sja2
```

The package is intended to install PC/SC runtime dependencies and enable
`pcscd.socket`. A portable AppImage is the second Linux target:

```sh
chmod +x ./netlabs-sim-studio-*.AppImage
./netlabs-sim-studio-*.AppImage --fake=sysmo-sja2
```

An AppImage needs the host's PC/SC daemon and compatible reader driver. See
[Linux reader setup](packaging/linux/99-netlabs-sim-studio.md). Run the desktop
app as your normal user.

### Windows 10 / 11 (x64)

The installer target is `netlabs-sim-studio-<version>-x64.msi`. Open it and follow
the installer, then launch **netLabs!UG SIM Studio** from the Start menu. For a
safe first run, start the installed `netlabs-sim-studio.exe` with
`--fake=sysmo-sja2` from a terminal. Windows provides PC/SC through WinSCard;
reader compatibility still needs validation.

Unsigned builds may show a SmartScreen warning. Verify the build's provenance
before proceeding. Windows builds remain pending the first successful CI and
installation checks.

### macOS 12+ (Apple Silicon / Intel)

Choose the matching `netLabs-SIM-Studio-<version>-arm64.dmg` or `-x86_64.dmg`.
Open the disk image and drag the app to **Applications**. For a fake-card first
run from Terminal:

```sh
open -a 'netLabs!UG SIM Studio' --args --fake=sysmo-sja2
```

PC/SC is provided by macOS. Builds without Developer ID signing/notarization
are ad-hoc signed; for a trusted build, use the system's right-click → Open /
Open Anyway flow if Gatekeeper requests it. Architecture-specific build and
installation checks are still pending. See [macOS packaging](packaging/macos/README.md).

## Quick start without hardware

From a source checkout using the existing development environment:

```sh
PY="$HOME/netlabs-sim-studio/.venv/bin/python"
export NETLABS_SIM_STUDIO_HOME="$(mktemp -d /tmp/netlabs-sim-demo.XXXXXX)"
PYTHONPATH=src "$PY" -m netlabs_sim_studio.gui.app --fake=sysmo-sja2,sysmo-sja5,eastcompeace,generic
```

This keeps demo settings, snapshots, and any synthetic vault separate from your
normal app data. Keep this temporary directory for as long as you need the demo.
The source environment must already contain PySide6, pySim, pyscard, cryptography,
and pycryptodomex. The validated pySim revision is `2761d16`; it is not a PyPI
package.

1. In **Card**, choose a fake reader and **Connect**. Inspect **Overview**.
2. In **Identity**, enter a new SPN and choose **Queue identity changes**.
3. Use the **ADM** button and explicitly select **ASCII**. The synthetic sysmo
   ADM is `12345678`; acknowledge unknown retries when prompted and verify once.
   This value is only for the fake sysmo cards.
4. Open **Pending changes**, inspect the old/new values, and choose **Apply
   changes…**. Check the verified result and the pre-write snapshot path.
5. Open **Snapshots…** to compare captures or queue a non-secret restore.

Fake mode replaces the card service only. Keep **Offline dry run** checked in
**Core network**; live core actions still use real configured network targets.
The [user guide](docs/user-guide.md) covers every tab and the shared workflows.

For a physical card, use the [owner-led hardware checklist](docs/hardware-validation.md)
before attempting any credential verification or write.

## Safety model

- **You choose the ADM format.** Hex, ASCII, and upper-case ASCII are different.
  One click makes one verification attempt. Unknown or low retry counts require
  an extra acknowledgement; the app never retries automatically.
- **Queue, review, then write.** Normal edits become pending changes. Before
  the first write in a session, the engine saves a snapshot, then writes and
  reads back each change. It stops at the first failure; earlier writes can
  already have succeeded. There is no automatic rollback.
- **Snapshots exclude secrets.** They can restore supported writable public
  files on the same card, but cannot recover K, OP/OPc, ADM, PINs, or PUKs.
  Store required credentials securely before changing them.
- **Capabilities matter.** Unavailable controls explain the limitation. SJA2
  cannot gain DF.5GS through this app; Eastcompeace key writes remain unproven
  and unavailable.
- **Secrets are masked in ordinary views and audit output.** The optional
  encrypted vault can be locked or disabled. Turning it off retains its encrypted
  file unless you separately confirm deletion. Public identifiers in snapshots
  and reports still deserve careful handling.
- **Expert and core actions need care.** Unrestricted APDUs and external
  pySim-shell give direct control. Live core provisioning needs a reviewed live
  preview and explicit confirmation. A fake card does not make SSH targets fake.

Developer safety rules and the card facts the profiles encode are in [CONTRACT.md](CONTRACT.md).

## Development and documentation

Create a Python 3.12 virtual environment and install the pinned set, which includes pySim at revision `2761d16`.
`--no-deps` is deliberate; [requirements/README.md](requirements/README.md) explains why:

```sh
python3.12 -m venv .venv && . .venv/bin/activate
python -m pip install --no-deps -r requirements/build.txt
python -m pip install --no-deps --no-build-isolation -r requirements/release.txt
python -m pip install --no-deps --no-build-isolation .
python -m pip install --no-deps -r requirements/test.txt
python -m pip check
QT_QPA_PLATFORM=offscreen python -m pytest -q tests
python -m pytest -q docs/checks
```

Tests isolate app data with `NETLABS_SIM_STUDIO_HOME` and use fake cards and synthetic credentials. Never use a
real card or reader in tests: ADM attempts are limited.

- [User guide](docs/user-guide.md): one section per tab, and recovery guidance.
- [Hardware validation](docs/hardware-validation.md): the acceptance checklist for real readers and cards.
- [Release procedure](docs/release.md): versioning, builds and smoke checks.
- [Changelog](CHANGELOG.md): changes and known limits.
- [Style guide](STYLE.md): interface vocabulary and branding.

SIM Studio was built for the netLabs!UG 5G SA testbed. The build manual, crash course and companion kit for
that network are at [netlabs-open-ran](https://github.com/titusedwardk/netlabs-open-ran); Chapter 8 covers test
SIMs and phones.

## Licence

SIM Studio is free software under the GNU General Public License, version 2 or (at your option) any later
version. See [LICENSE](LICENSE). It uses [Osmocom pySim](https://gitea.osmocom.org/sim-card/pysim), which is
GPL-2.0-or-later. The bundled Instrument Sans and IBM Plex Mono fonts keep their SIL Open Font License notices,
shown in the app's About dialog and in the font asset directory. The netLabs!UG name and logo identify this
project and are not covered by the software licence.
