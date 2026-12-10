# macOS packaging

Build on macOS with Python 3.12 and the pinned build/runtime requirements.
Run `PYTHON=/path/to/python ./packaging/macos/build-app.sh 0.1.0`.
`BUILD_DIR` and `DIST_DIR` may override the output directories. The script
creates the `.app`, applies an ad-hoc signature, verifies it, and creates
`netLabs-SIM-Studio-<version>-<arm64|x86_64>.dmg` with an Applications symlink
using `hdiutil`. No files are downloaded by the script. The native tools and
installer layout still need their first macOS CI run.

Ad-hoc signing is for local testing. It does not provide an Apple Developer ID
or notarization. Gatekeeper may block downloaded builds; review the origin and
use the OS's explicit Open/Open Anyway flow for a trusted build. Production
distribution should use a Developer ID and notarization. Do not disable
Gatekeeper globally.

For Developer ID signing, set all four CI secrets: `MACOS_CERT_P12` (single-line base64 P12
containing the Developer ID Application certificate and private key), `APPLE_ID`,
`APPLE_TEAM_ID`, and `APPLE_APP_PASSWORD` (an app-specific password).
`MACOS_CERT_PASSWORD` is optional for a password-protected P12; an empty password
is assumed otherwise. `MACOS_SIGN_IDENTITY` can select the certificate explicitly.
A partial signing configuration fails instead of silently producing an ad-hoc
build. The script imports the certificate into a temporary keychain, signs nested
code with the hardened runtime, notarises/staples the app and DMG, and deletes the
keychain/P12 on exit. Do not enable shell tracing when signing.

pyscard uses macOS's PC/SC framework. Use a supported CCID reader or the reader
manufacturer's driver. Do not bundle Linux pcscd, install a competing daemon,
or run the app as root. Verify framework/driver compatibility on the destination
macOS release. CI artifacts are architecture-specific to their runner. First
launch should use `--fake`; hardware validation belongs to a separate approved
test session and must not try ADM automatically.
