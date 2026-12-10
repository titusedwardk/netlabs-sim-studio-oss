"""Static packaging validation only; never invoke a build or download tool."""
import ast
import importlib.util
import os
import struct
import subprocess
from pathlib import Path
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[2]


def test_packaging_scripts_parse_without_building():
    scripts = [ROOT / "packaging/linux/build-appimage.sh", ROOT / "packaging/linux/AppRun",
               ROOT / "packaging/macos/build-app.sh"]
    for script in scripts:
        result = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True, timeout=5)
        assert result.returncode == 0, result.stderr
        if os.name != 'nt':
            assert script.stat().st_mode & 0o111
    ast.parse((ROOT / "packaging/netlabs-sim-studio.spec").read_text())
    ElementTree.parse(ROOT / "packaging/linux/netlabs-sim-studio.svg")


def test_ci_and_release_workflows():
    # PyYAML is already present in the shared venv; BaseLoader preserves 'on'.
    import yaml
    workflow = yaml.load((ROOT / ".github/workflows/release.yml").read_text(), Loader=yaml.BaseLoader)
    assert workflow["on"]["push"]["tags"] == ["v*"]
    assert "workflow_dispatch" in workflow["on"]
    builds = workflow['jobs']['build']['strategy']['matrix']['include']
    assert {(job['platform'], job['arch']) for job in builds} == {
        ('linux', 'amd64'), ('windows', 'x64'), ('macos', 'arm64'), ('macos', 'x86_64')}
    assert workflow['jobs']['build']['needs'] == 'tests'
    assert workflow['jobs']['tests']['uses'] == './.github/workflows/ci.yml'
    assert workflow['jobs']['publish']['permissions'] == {'contents': 'write'}
    assert workflow["permissions"] == {"contents": "read"}
    ci = yaml.load((ROOT / '.github/workflows/ci.yml').read_text(), Loader=yaml.BaseLoader)
    assert set(ci['jobs']['test']['strategy']['matrix']['os']) == {'ubuntu-22.04', 'windows-latest', 'macos-15'}
    assert 'workflow_call' in ci['on'] and 'pull_request' in ci['on']
    for job in (ci['jobs']['test'], ci['jobs']['lint'], workflow['jobs']['build']):
        setup = next(step for step in job['steps'] if step.get('uses') == 'actions/setup-python@v5')
        assert setup['with']['python-version'] == '3.12'


def test_release_requirements_are_pinned():
    from packaging.requirements import Requirement
    import tomllib
    for file in (ROOT / 'requirements').glob('*.txt'):
        for line in file.read_text().splitlines():
            if not line or line.startswith('#'):
                continue
            requirement = Requirement(line)
            if requirement.url:
                assert requirement.url.rsplit('@', 1)[-1] != requirement.url
            else:
                assert len(requirement.specifier) == 1
                assert next(iter(requirement.specifier)).operator == '=='
    project = tomllib.loads((ROOT / 'pyproject.toml').read_text())['project']
    assert 'pySim @ git+https://gitea.osmocom.org/sim-card/pysim.git@2761d16' in project['dependencies']


def test_windows_icon_contains_each_png_size(tmp_path):
    spec = importlib.util.spec_from_file_location('windows_icon', ROOT / 'packaging/windows/make-icon.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    target = tmp_path / 'studio.ico'
    module.make_icon(target)
    data = target.read_bytes()
    assert struct.unpack('<HHH', data[:6]) == (0, 1, 6)
    for n, size in enumerate((16, 32, 48, 64, 128, 256)):
        width, height, _, _, planes, bits, length, offset = struct.unpack('<BBBBHHII', data[6+16*n:22+16*n])
        assert (width or 256, height or 256, planes, bits) == (size, size, 1, 32)
        assert data[offset:offset+length] == (ROOT / f'src/netlabs_sim_studio/gui/assets/brand/icon-{size}.png').read_bytes()


def test_wix_upgrade_and_shortcut_identity():
    ns = {'w': 'http://wixtoolset.org/schemas/v4/wxs'}
    root = ElementTree.parse(ROOT / 'packaging/windows/netlabs-sim-studio.wxs')
    package = root.find('w:Package', ns)
    assert package.attrib['Scope'] == 'perMachine'
    assert package.attrib['UpgradeCode'] == '9A1D54A7-E913-441E-9DDD-6CD6E60893BD'
    shortcut = package.find('.//w:Shortcut', ns)
    assert shortcut.attrib['Target'] == '[INSTALLFOLDER]netlabs-sim-studio.exe'
