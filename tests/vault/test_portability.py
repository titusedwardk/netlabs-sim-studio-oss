"""Lock and durability tests use only synthetic files under tmp_path."""
import errno
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest

from netlabs_sim_studio import vault


def test_lock_serializes_processes_and_releases_on_exception(tmp_path):
    target = tmp_path / 'synthetic.bin'
    code = '''
import sys
from pathlib import Path
from netlabs_sim_studio.vault import _file_lock
print('ready', flush=True)
with _file_lock(Path(sys.argv[1])):
    print('acquired', flush=True)
'''
    child = None
    try:
        with pytest.raises(ValueError, match='release'):
            with vault._file_lock(target):
                child = subprocess.Popen(
                    [sys.executable, '-c', code, str(target)],
                    env=dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[2] / 'src')),
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                )
                assert child.stdout.readline().strip() == 'ready'
                with pytest.raises(subprocess.TimeoutExpired):
                    child.wait(timeout=0.15)
                raise ValueError('release')
        output, error = child.communicate(timeout=10)
        assert child.returncode == 0, error
        assert output.strip() == 'acquired'
    finally:
        if child is not None and child.poll() is None:
            child.kill()
            child.communicate()


def test_windows_lock_uses_same_byte_and_retries_only_contention(monkeypatch, tmp_path):
    calls = []
    def locking(fd, operation, length):
        calls.append((operation, length, os.lseek(fd, 0, os.SEEK_CUR)))
        if len(calls) == 1:
            raise OSError(errno.EACCES, 'synthetic contention')
    monkeypatch.setattr(vault, '_WINDOWS', True)
    monkeypatch.setitem(sys.modules, 'msvcrt', SimpleNamespace(locking=locking, LK_NBLCK=2, LK_UNLCK=0))
    sleeps = []
    monkeypatch.setattr(vault.time, 'sleep', sleeps.append)
    with vault._file_lock(tmp_path / 'synthetic.bin'):
        assert (tmp_path / 'synthetic.bin.lock').read_bytes() == b'\0'
    assert calls == [(2, 1, 0), (2, 1, 0), (0, 1, 0)]
    assert sleeps == [0.05]


def test_failed_windows_lock_closes_fd_without_unlock(monkeypatch, tmp_path):
    descriptors = []
    def fail(fd, operation, length):
        descriptors.append(fd)
        raise OSError(errno.EBADF, 'synthetic failure')
    monkeypatch.setattr(vault, '_WINDOWS', True)
    monkeypatch.setitem(sys.modules, 'msvcrt', SimpleNamespace(locking=fail, LK_NBLCK=2, LK_UNLCK=0))
    with pytest.raises(OSError, match='synthetic failure'):
        with vault._file_lock(tmp_path / 'synthetic.bin'):
            pytest.fail('must not enter the protected section')
    assert len(descriptors) == 1
    with pytest.raises(OSError):
        os.fstat(descriptors[0])


def test_windows_atomic_write_flushes_file_without_posix_operations(monkeypatch, tmp_path):
    monkeypatch.setattr(vault, '_WINDOWS', True)
    def forbidden(*args):
        pytest.fail('Windows must not fchmod or open a directory for fsync')
    monkeypatch.setattr(vault.os, 'fchmod', forbidden, raising=False)
    original_open = vault.os.open
    def open_file(path, flags, *args, **kwargs):
        assert Path(path) != tmp_path
        return original_open(path, flags, *args, **kwargs)
    monkeypatch.setattr(vault.os, 'open', open_file)
    syncs = []
    monkeypatch.setattr(vault.os, 'fsync', lambda fd: syncs.append(fd))
    target = tmp_path / 'synthetic.bin'
    target.write_bytes(b'old')
    vault.atomic_write(target, b'new')
    assert target.read_bytes() == b'new'
    assert len(syncs) == 1


def test_atomic_write_failure_preserves_original_and_removes_temp(monkeypatch, tmp_path):
    target = tmp_path / 'synthetic.bin'
    target.write_bytes(b'old')
    def fail(*args):
        raise OSError('synthetic replace failure')
    monkeypatch.setattr(vault.os, 'replace', fail)
    with pytest.raises(OSError, match='replace'):
        vault.atomic_write(target, b'new')
    assert target.read_bytes() == b'old'
    assert sorted(p.name for p in tmp_path.iterdir()) == ['synthetic.bin']
