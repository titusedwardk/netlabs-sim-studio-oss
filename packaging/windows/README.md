# Windows x64 packaging

Use Python 3.12 x64 and the pinned build/runtime requirements. pyscard needs
SWIG and Visual C++ Build Tools if no wheel is available. Install WiX v4 outside
the offline sandbox (`dotnet tool install --global wix --version 4.0.6`), then:

```powershell
./packaging/windows/build-msi.ps1 -Version 0.1.0
```

The MSI installs per machine into Program Files, adds a Start-menu shortcut,
and uses a fixed UpgradeCode. Prerelease suffixes are retained in the filename;
MSI's numeric version uses the first three components. Same-version upgrades
allow a final release to replace its release candidate. Keep the UpgradeCode and
path-derived component IDs stable. No Windows signing certificate is configured;
unsigned downloads may show SmartScreen warnings.

Windows 10/11 provide PC/SC via WinSCard. OpenSSH Client is an optional Windows
feature: install/enable it for core pushes and ensure `ssh.exe` is on PATH.
The existing `subprocess.run(['ssh', ...])` resolves it using Windows executable
search without a shell. CI checks discovery only, never makes a connection.

pySim-shell opens in Windows Terminal when `wt.exe` is present; otherwise it
uses `cmd.exe /d /k call`. The cmd fallback rejects shell expansion characters
in paths. A frozen app needs a separate Python/pySim installation on PATH and
the shell script selected in Settings; its own exe is not a Python interpreter.

The first native CI run must validate MSI installation, upgrade/uninstall and
fake-card startup on a clean Windows machine. No reader or real card is needed.
