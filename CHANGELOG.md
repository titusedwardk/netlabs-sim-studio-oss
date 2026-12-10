# Changelog

No tagged public release is recorded here yet. Changes below describe the
development baseline and release preparation, not completed hardware acceptance.

## Unreleased

### Documentation and repository

- Replace the README with installation targets, a fake-card quick start, actual
  screenshots, and a plain-language safety model.
- Add a guide for all 15 tabs, an owner-led hardware acceptance checklist, and a
  release procedure with explicit validation gates.
- Declare `netlabs_sim_studio.__version__` as the canonical version and add
  `scripts/bump-version.sh`; remaining metadata consumers need integration
  before a version-changing release (see `docs/release.md`).

### Existing development baseline (0.1.0)

- PySide6 desktop interface and `netlabs-sim` CLI over a shared pySim-based engine.
- Fake sysmoISIM-SJA2, sysmoISIM-SJA5, Eastcompeace, and generic card profiles.
- Identity, PLMN/location, service, ISIM, SUCI, PIN, and supported authentication
  programming with queued review, snapshots, read-back checks, and masked audit.
- Milenage, XOR, and TUAK AKA testing, including sequence-number recovery guidance.
- Optional encrypted vault, synthetic-tested vendor import and ICCID-matched batch
  programming, and masked Open5GS/PyHSS previews with confirmed provisioning.
- Light/dark/system appearance, bundled fonts and branding, public reports,
  snapshot comparison/restore, and Expert APDU tools.

### Release blockers / known limits

- Physical reader/card behavior and real vendor/core integrations remain unverified.
- Installers and CI have not yet run on Windows or macOS.
- Eastcompeace K/OPc writability is unknown; SJA2 lacks DF.5GS; no physical SJA5
  has been validated. Secret values cannot be restored from ordinary snapshots.
- Windows code signing and Apple Developer ID signing/notarization need owner
  credentials. The official vector app icon remains a later improvement.
- **TODO (owner): choose the application licence before public distribution.**
