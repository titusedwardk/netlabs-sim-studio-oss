# Release procedure

SIM Studio has no tagged release yet. This page lists the steps for making one. Hardware acceptance
([hardware validation](hardware-validation.md)) is a separate gate; do not claim a card or reader is supported
until that record exists for it.

## Before tagging

- [ ] The test suites pass locally and in CI on all three operating systems with Python 3.12
  (`.github/workflows/ci.yml`).
- [ ] `requirements/release.txt` pins exact versions and pySim revision `2761d16`. pySim is not a PyPI package.
- [ ] [CHANGELOG.md](../CHANGELOG.md), installer limitations, screenshots, licence notices and known issues
  are reviewed. Nothing says "hardware verified" without evidence.

## Version

The canonical PEP 440 version is the literal `__version__` in `src/netlabs_sim_studio/__init__.py`. The helper
changes only that file and runs no Git commands:

```sh
scripts/bump-version.sh --check
scripts/bump-version.sh 0.1.0rc1
PYTHONPATH=src python3 -c 'from netlabs_sim_studio import __version__; print(__version__)'
```

Accepted forms are `N.N.N`, `N.N.NaN`, `N.N.NbN` and `N.N.NrcN`, without a `v` prefix. A Git tag `v0.1.0-rc1`
corresponds to the version `0.1.0rc1`. `pyproject.toml`, `packaging/netlabs-sim-studio.spec` and the native
installer scripts still carry their own `0.1.0` literals; update them together until they read the canonical
version.

## Local verification

```sh
QT_QPA_PLATFORM=offscreen python3 -m pytest -q tests
python3 -m pytest -q docs/checks
```

## Build and frozen smoke checks

```sh
PYTHONPATH=src pyinstaller --noconfirm \
  --distpath /tmp/netlabs-release-dist --workpath /tmp/netlabs-release-work \
  packaging/netlabs-sim-studio.spec
NETLABS_SIM_STUDIO_HOME="$(mktemp -d)" QT_QPA_PLATFORM=offscreen \
  /tmp/netlabs-release-dist/netlabs-sim-studio/netlabs-sim-studio --self-test
```

- [ ] The frozen self-test exits zero and confirms fonts, logos, icons, imports and an offscreen fake-card main
  window.
- [ ] Linux: `packaging/linux/build-deb.sh <version>` builds the `.deb`; check it with `dpkg-deb -I`, `dpkg-deb -c`
  and `lintian`. Build the AppImage with `packaging/linux/build-appimage.sh`.
- [ ] Windows: `packaging/windows/build-msi.ps1 <version>` with WiX v4 on a Windows runner. Not yet run.
- [ ] macOS: `packaging/macos/build-app.sh` on arm64 and Intel runners. Ad-hoc signing is the default. Not yet run.
- [ ] On each target OS, install the artifact and run a fake-card session: connect, read, queue an SPN change,
  ADM, review and apply, then restore. Check themes, masked secrets and clean shutdown.

## Tag and publish

Pushing a `v*` tag runs `.github/workflows/release.yml`, which builds on the three operating systems and drafts a
release with `SHA256SUMS`. A failed job or mismatching version keeps the release a draft. Fixes to a published
release get a new version and fresh checksums.

## Documentation screenshots

The README's two PNGs come from the screenshot tool. It uses the fake card service with temporary application
data, never hardware:

```sh
PYTHONPATH=src QT_QPA_PLATFORM=offscreen python3 -m netlabs_sim_studio.gui.screenshot \
  --real-fake --profiles sysmo-sja5 --theme light --out /tmp/shots-light
PYTHONPATH=src QT_QPA_PLATFORM=offscreen python3 -m netlabs_sim_studio.gui.screenshot \
  --real-fake --profiles sysmo-sja5 --theme dark --out /tmp/shots-dark
```

Copy `sysmo-sja5/01-overview.png` from the light output to `docs/images/overview-light.png`, and
`sysmo-sja5/03-network.png` from the dark output to `docs/images/network-dark.png`. Review both at full size for
legibility and accidental secret disclosure. Add `--contact-sheet` for a wider UI review.
