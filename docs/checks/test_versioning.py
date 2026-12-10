"""Documentation checks: version edits run only in isolated checkout copies."""
from __future__ import annotations

import ast
import os
from pathlib import Path
import shutil
import subprocess
import sys
from urllib.parse import unquote, urlsplit

import pytest


ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def checkout(tmp_path):
    root = tmp_path / "checkout with spaces"
    (root / "scripts").mkdir(parents=True)
    (root / "src/netlabs_sim_studio").mkdir(parents=True)
    script = root / "scripts/bump-version.sh"
    shutil.copy2(ROOT / "scripts/bump-version.sh", script)
    source = root / "src/netlabs_sim_studio/__init__.py"
    source.write_text('"""A dependency-free package."""\n__version__ = "0.1.0"\n', encoding="utf-8")
    source.chmod(0o640)
    sentinel = root / "pyproject.toml"
    sentinel.write_text("# An unowned file must stay unchanged.\n", encoding="utf-8")
    return root, script, source, sentinel


@pytest.fixture(autouse=True)
def isolated_app_home(tmp_path, monkeypatch):
    monkeypatch.setenv("NETLABS_SIM_STUDIO_HOME", str(tmp_path))


def invoke(checkout, *args):
    root, script, _, _ = checkout
    environment = dict(os.environ, PYTHON=sys.executable)
    return subprocess.run(["bash", str(script), *args], cwd=root.parent,
                          env=environment, text=True, capture_output=True, check=False)


@pytest.mark.parametrize("version", ["1.2.3", "0.1.0rc1", "2.0.0a0", "2.0.0b12"])
def test_bump_from_other_directory_preserves_unowned_files(checkout, version):
    root, _, source, sentinel = checkout
    before = sentinel.read_bytes()
    original_mode = source.stat().st_mode
    result = invoke(checkout, version)
    assert result.returncode == 0, result.stderr
    assert source.read_text(encoding="utf-8") == (
        f'"""A dependency-free package."""\n__version__ = "{version}"\n')
    assert sentinel.read_bytes() == before
    assert source.stat().st_mode == original_mode
    assert not list(root.rglob(".version-*"))
    assert invoke(checkout, "--check").stdout.strip() == version


@pytest.mark.parametrize("version", ["v1.2.3", "0.1.0-rc1", "01.2.3", "1.2", "-1.2.3",
                                    "1.2.3rc01", "1.2.3\n", "$(touch must-not-exist)"])
def test_invalid_version_cannot_mutate_checkout(checkout, version):
    root, _, source, sentinel = checkout
    before = source.read_bytes(), sentinel.read_bytes()
    result = invoke(checkout, version)
    assert result.returncode != 0
    assert (source.read_bytes(), sentinel.read_bytes()) == before
    assert not (root.parent / "must-not-exist").exists()


@pytest.mark.parametrize("args", [(), ("1.2.3", "extra")])
def test_argument_errors_do_not_write(checkout, args):
    source = checkout[2]
    before = source.read_bytes()
    result = invoke(checkout, *args)
    assert result.returncode == 2
    assert "Usage:" in result.stderr
    assert source.read_bytes() == before


def test_check_and_same_version_leave_file_identity_unchanged(checkout):
    source = checkout[2]
    before = source.read_bytes(), source.stat().st_ino, source.stat().st_mtime_ns
    result = invoke(checkout, "--check")
    assert result.returncode == 0
    assert result.stdout.strip() == "0.1.0"
    assert invoke(checkout, "0.1.0").returncode == 0
    assert (source.read_bytes(), source.stat().st_ino, source.stat().st_mtime_ns) == before


@pytest.mark.parametrize("content", ['__version__ = "0.1.0"\n__version__ = "0.2.0"\n',
                                    '# Missing version\n', '__version__ = "invalid"\n'])
def test_ambiguous_or_invalid_source_refuses_edit(checkout, content):
    source = checkout[2]
    source.write_text(content, encoding="utf-8")
    result = invoke(checkout, "1.2.3")
    assert result.returncode != 0
    assert source.read_text(encoding="utf-8") == content


def test_rc_to_stable_transition(checkout):
    assert invoke(checkout, "0.1.0rc1").returncode == 0
    assert invoke(checkout, "0.1.0").returncode == 0
    assert invoke(checkout, "--check").stdout.strip() == "0.1.0"


def test_user_guide_covers_every_registered_tab():
    registry = ast.parse((ROOT / "src/netlabs_sim_studio/gui/tabs/__init__.py").read_text())
    sections = next(ast.literal_eval(node.value) for node in registry.body
                    if isinstance(node, ast.Assign)
                    and any(isinstance(target, ast.Name) and target.id == "SECTIONS"
                            for target in node.targets))
    guide = (ROOT / "docs/user-guide.md").read_text(encoding="utf-8")
    headings = [line.removeprefix("## ") for line in guide.splitlines() if line.startswith("## ")]
    for _, titles in sections:
        for title in titles:
            assert headings.count(title) == 1, title


def test_current_documentation_local_links_resolve():
    import re

    files = [ROOT / "README.md", ROOT / "CHANGELOG.md"]
    files.extend(ROOT / name for name in ["docs/user-guide.md", "docs/release.md",
                                         "docs/hardware-validation.md"])
    for file in files:
        for link in re.findall(r"\]\(([^\s)]+)\)", file.read_text(encoding="utf-8")):
            target = urlsplit(link)
            if not target.scheme and target.path:
                assert (file.parent / unquote(target.path)).is_file(), (file, link)
