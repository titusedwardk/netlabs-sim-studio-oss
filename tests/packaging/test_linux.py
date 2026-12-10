"""Inspect real Debian archives and relocatable AppDirs using a tiny fake bundle."""
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
LINUX = ROOT / "packaging/linux"
pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux installer checks")


@pytest.fixture
def build_env(tmp_path):
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    executable = bundle / "netlabs-sim-studio"
    executable.write_text('#!/bin/sh\nprintf "%s\\n" "$*"\n')
    executable.chmod(0o755)
    (bundle / "_internal").mkdir()
    (bundle / "_internal/asset.ttf").write_bytes(b"bundled data")
    tool_dir = tmp_path / "tools"
    tool_dir.mkdir()
    for name, body in {
        "lintian": 'printf "lintian checked %s\\n" "$1"',
        "appimagetool": 'touch "$2"',
    }.items():
        tool = tool_dir / name
        tool.write_text(f"#!/bin/sh\n{body}\n")
        tool.chmod(0o755)
    return dict(os.environ, BUNDLE_DIR=str(bundle), BUILD_DIR=str(tmp_path / "work"),
                DIST_DIR=str(tmp_path / "dist"), PYTHON="/missing-python-must-not-run",
                PATH=f"{tool_dir}:{os.environ['PATH']}")


def run_script(name, env, *args):
    result = subprocess.run(["bash", str(LINUX / name), *args], env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    return result


@pytest.mark.skipif(shutil.which("dpkg-deb") is None, reason="dpkg-deb unavailable")
def test_debian_package_metadata_layout_permissions_and_upgrade_scripts(build_env, tmp_path):
    result = run_script("build-deb.sh", build_env, "0.1.0")
    package, = Path(build_env["DIST_DIR"]).glob("*.deb")
    assert "lintian checked" in result.stdout
    fields = subprocess.check_output(["dpkg-deb", "-f", str(package)], text=True)
    assert "Package: netlabs-sim-studio" in fields
    assert "Version: 0.1.0" in fields
    for dependency in ("pcscd", "libccid", "libpcsclite1", "libxcb-cursor0", "libegl1", "libxkbcommon-x11-0"):
        assert dependency in fields
    listing = subprocess.check_output(["dpkg-deb", "-c", str(package)], text=True)
    assert all(line.split()[1] == "root/root" for line in listing.splitlines())
    for line in listing.splitlines():
        if not line.startswith("l"):
            assert line[:10] in {"drwxr-xr-x", "-rwxr-xr-x", "-rw-r--r--"}, line
    extracted = tmp_path / "unpacked"
    subprocess.run(["dpkg-deb", "-R", str(package), str(extracted)], check=True)
    assert (extracted / "usr/bin/netlabs-sim-studio").resolve() == extracted / "opt/netlabs-sim-studio/netlabs-sim-studio"
    assert subprocess.check_output([str(extracted / "usr/bin/netlabs-sim-studio"), "--version"], text=True).strip() == "--version"
    assert (extracted / "opt/netlabs-sim-studio/_internal/asset.ttf").read_bytes() == b"bundled data"
    for size in (16, 32, 48, 64, 128, 256, 512):
        assert (extracted / f"usr/share/icons/hicolor/{size}x{size}/apps/netlabs-sim-studio.png").is_file()
    assert "Exec=netlabs-sim-studio" in (extracted / "usr/share/applications/netlabs-sim-studio.desktop").read_text()
    for script in ("postinst", "prerm"):
        assert (extracted / "DEBIAN" / script).stat().st_mode & 0o111 == 0o111
        subprocess.run(["sh", "-n", str(extracted / "DEBIAN" / script)], check=True)
    assert "enable pcscd.socket" in (extracted / "DEBIAN/postinst").read_text()
    # These paths do not run service commands or affect the host.
    subprocess.run([str(extracted / "DEBIAN/postinst"), "abort-upgrade"], check=True)
    subprocess.run([str(extracted / "DEBIAN/prerm"), "upgrade", "0.2.0"], check=True)


def test_appimage_uses_same_layout_and_launches_after_relocation(build_env, tmp_path):
    run_script("build-appimage.sh", build_env)
    appdir = Path(build_env["DIST_DIR"]) / "netlabs-sim-studio.AppDir"
    relocated = tmp_path / "relocated AppDir"
    appdir.rename(relocated)
    assert relocated.stat().st_mode & 0o777 == 0o755
    assert (relocated / "netlabs-sim-studio.desktop").is_file()
    assert (relocated / "netlabs-sim-studio.svg").is_file()
    assert (relocated / "usr/share/icons/hicolor/512x512/apps/netlabs-sim-studio.png").is_file()
    for launcher in ("AppRun", "usr/bin/netlabs-sim-studio"):
        result = subprocess.run([str(relocated / launcher), "--fake=sysmo-sja5"], env=build_env, capture_output=True, text=True)
        assert result.returncode == 0, result.stderr
        assert result.stdout.strip() == "--fake=sysmo-sja5"


@pytest.mark.parametrize("args", [[], ["bad/version"], ["0.1.0", "extra"]])
def test_debian_builder_rejects_bad_arguments_before_build(build_env, args):
    result = subprocess.run(["bash", str(LINUX / "build-deb.sh"), *args], env=build_env, capture_output=True, text=True)
    assert result.returncode == 2
    assert "Usage:" in result.stderr
    assert not Path(build_env["BUILD_DIR"]).exists()


def test_builders_reject_incomplete_onedir(build_env):
    Path(build_env["BUNDLE_DIR"], "netlabs-sim-studio").unlink()
    for script, args in (("build-appimage.sh", []), ("build-deb.sh", ["0.1.0"])):
        if script == "build-deb.sh" and shutil.which("dpkg") is None:
            continue
        result = subprocess.run(["bash", str(LINUX / script), *args], env=build_env, capture_output=True, text=True)
        assert result.returncode == 1
        assert "Missing onedir executable" in result.stderr
