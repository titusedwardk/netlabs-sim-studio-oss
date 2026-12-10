import json
import os
from pathlib import Path
import stat

import pytest

from netlabs_sim_studio import paths
from netlabs_sim_studio.api import Change
from netlabs_sim_studio.engine import audit, storage


@pytest.mark.parametrize('windows', [False, True])
def test_atomic_json_is_private_on_unix_and_keeps_original_on_error(monkeypatch, tmp_path, windows):
    if not windows and os.name == 'nt':
        pytest.skip('POSIX permissions are verified on Unix')
    monkeypatch.setattr(storage, '_WINDOWS', windows)
    target = tmp_path / 'facts.json'
    storage.atomic_json(target, {'value': 'original'})
    if not windows:
        assert stat.S_IMODE(target.stat().st_mode) == 0o600
    with pytest.raises(ValueError):
        storage.atomic_json(target, {'invalid': float('nan')})
    assert json.loads(target.read_text()) == {'value': 'original'}
    assert sorted(p.name for p in tmp_path.iterdir()) == ['facts.json']


def test_windows_json_and_audit_skip_fchmod_and_directory_fsync(monkeypatch, tmp_path):
    monkeypatch.setattr(storage, '_WINDOWS', True)
    monkeypatch.setattr(audit, '_WINDOWS', True)
    def forbidden(*args):
        pytest.fail('fchmod is unavailable on Windows')
    monkeypatch.setattr(os, 'fchmod', forbidden, raising=False)
    syncs = []
    def sync_file(fd):
        assert stat.S_ISREG(os.fstat(fd).st_mode)
        syncs.append(fd)
    monkeypatch.setattr(os, 'fsync', sync_file)
    storage.atomic_json(tmp_path / 'facts.json', {'value': 'new'})
    audit.append('12345', Change('MF/EF.ICCID', '00'), '11')
    audit.append('12345', Change('MF/EF.KEY', 'synthetic', secret=True), 'synthetic-old')
    entries = [json.loads(line) for line in next(paths.audit_dir().glob('*.jsonl')).read_text().splitlines()]
    assert entries[0]['old'] == '11' and entries[0]['new'] == '00'
    assert entries[1]['old'] == entries[1]['new'] == '**'
    assert len(syncs) == 3


@pytest.mark.skipif(os.name == 'nt', reason='Unix mode and directory-fsync guarantee')
def test_unix_json_syncs_file_and_directory_and_audit_repairs_mode(monkeypatch, tmp_path):
    seen = []
    original_sync = os.fsync
    def sync(fd):
        seen.append(stat.S_ISDIR(os.fstat(fd).st_mode))
        original_sync(fd)
    monkeypatch.setattr(os, 'fsync', sync)
    storage.atomic_json(tmp_path / 'facts.json', {})
    assert seen == [False, True]
    audit.append('12345', Change('MF/EF.ICCID', '00'), None)
    target = next(paths.audit_dir().glob('*.jsonl'))
    target.chmod(0o644)
    audit.append('12345', Change('MF/EF.ICCID', '11'), '00')
    assert stat.S_IMODE(target.stat().st_mode) == 0o600


@pytest.mark.parametrize('platform,variable,relative', [
    ('win32', 'APPDATA', 'roaming'),
    ('linux', 'XDG_DATA_HOME', 'xdg'),
])
def test_platform_data_locations(monkeypatch, tmp_path, platform, variable, relative):
    monkeypatch.delenv('NETLABS_SIM_STUDIO_HOME')
    monkeypatch.setattr(paths.sys, 'platform', platform)
    monkeypatch.setenv(variable, str(tmp_path / relative))
    assert paths.data_dir() == tmp_path / relative / 'netlabs-sim-studio'
    assert paths.cards_dir().is_dir()


@pytest.mark.parametrize('platform,relative', [
    ('win32', 'AppData/Roaming'),
    ('darwin', 'Library/Application Support'),
])
def test_home_fallbacks_and_override(monkeypatch, tmp_path, platform, relative):
    monkeypatch.delenv('NETLABS_SIM_STUDIO_HOME')
    monkeypatch.delenv('APPDATA', raising=False)
    monkeypatch.setattr(paths.sys, 'platform', platform)
    monkeypatch.setattr(Path, 'home', classmethod(lambda cls: tmp_path))
    assert paths.data_dir() == tmp_path / relative / 'netlabs-sim-studio'
    monkeypatch.setenv('NETLABS_SIM_STUDIO_HOME', str(tmp_path / 'override'))
    assert paths.data_dir() == tmp_path / 'override'
