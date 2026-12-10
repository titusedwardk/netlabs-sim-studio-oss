import json
import os
import stat

import pytest

from netlabs_sim_studio import paths
from netlabs_sim_studio.api import AdmFormat, CardSecrets, Vault, VaultLocked
from netlabs_sim_studio.vault import VaultError, open_vault

ICCID = "8925620000000000001"
KEY = "000102030405060708090a0b0c0d0e0f"


def test_disabled_is_opt_in():
    vault = open_vault()
    assert isinstance(vault, Vault)
    assert not vault.enabled and not vault.unlocked
    vault.put(CardSecrets(ICCID, ki=KEY))
    assert vault.get(ICCID) is None
    assert vault.list() == []
    assert not vault.path.exists()


def test_lifecycle_private_encryption_and_settings_merge():
    paths.settings_file().write_text(json.dumps({"theme": "test"}))
    vault = open_vault()
    vault.set_enabled(True, "test passphrase")
    vault.put(CardSecrets(ICCID, ki=KEY, adm1="SYNTHADM", adm_format=AdmFormat.ASCII_UPPER))
    ciphertext = vault.path.read_bytes()
    assert KEY.encode() not in ciphertext and b"SYNTHADM" not in ciphertext
    if os.name != 'nt':
        assert stat.S_IMODE(vault.path.stat().st_mode) == 0o600
    entry = vault.get(ICCID)
    entry.ki = "changed outside vault"
    assert vault.get(ICCID).ki == KEY
    vault.set_enabled(False)
    assert not vault.unlocked and vault.path.read_bytes() == ciphertext
    assert vault.get(ICCID) is None
    vault.set_enabled(True, "test passphrase")
    assert vault.get(ICCID).adm_format == AdmFormat.ASCII_UPPER
    assert json.loads(paths.settings_file().read_text())["theme"] == "test"
    vault.lock()
    with pytest.raises(VaultLocked):
        vault.get(ICCID)
    with pytest.raises(VaultLocked):
        vault.put(CardSecrets(ICCID))
    vault.unlock("test passphrase")
    vault.delete(ICCID)
    assert vault.list() == []
    vault.set_enabled(False, wipe=True)
    assert not vault.path.exists()


def test_authentication_tampering_and_timeout(monkeypatch):
    vault = open_vault()
    vault.set_enabled(True, "test passphrase")
    with pytest.raises(VaultError, match="passphrase is incorrect"):
        vault.unlock("wrong")
    assert not vault.unlocked
    vault.unlock("test passphrase")
    vault.set_auto_lock_minutes(1)
    monkeypatch.setattr("netlabs_sim_studio.vault.time.monotonic", lambda: vault._last_used + 61)
    assert not vault.unlocked
    data = vault.path.read_bytes()
    vault.path.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
    with pytest.raises(VaultError):
        vault.unlock("test passphrase")


def test_change_passphrase_and_encrypted_backup(tmp_path):
    vault = open_vault()
    vault.set_enabled(True, "old")
    vault.put(CardSecrets(ICCID, ki=KEY))
    vault.change_passphrase("old", "new")
    with pytest.raises(VaultError):
        vault.unlock("old")
    vault.unlock("new")
    backup = vault.export_encrypted(tmp_path / "backup.bin")
    if os.name != 'nt':
        assert stat.S_IMODE(backup.stat().st_mode) == 0o600
    with pytest.raises(VaultError, match="already exists"):
        vault.import_encrypted(backup, "new")
    vault.delete(ICCID)
    vault.import_encrypted(backup, "new", overwrite=True)
    assert not vault.unlocked
    vault.unlock("new")
    assert vault.get(ICCID).ki == KEY


def test_bad_inputs_do_not_overwrite_settings():
    vault = open_vault()
    with pytest.raises(VaultError):
        vault.set_enabled(True, "")
    with pytest.raises(VaultError):
        vault.set_auto_lock_minutes(-1)
    paths.settings_file().write_text("not json")
    with pytest.raises(VaultError, match="Settings"):
        vault.set_enabled(False)
    assert paths.settings_file().read_text() == "not json"


def test_failed_write_rolls_back_entry(monkeypatch):
    vault = open_vault()
    vault.set_enabled(True, "test")
    def fail(*args):
        raise OSError("synthetic disk failure")
    monkeypatch.setattr("netlabs_sim_studio.vault.atomic_write", fail)
    with pytest.raises(OSError):
        vault.put(CardSecrets(ICCID, ki=KEY))
    assert vault.list() == []


def test_second_handle_cannot_overwrite_newer_entries():
    first = open_vault()
    first.set_enabled(True, "synthetic")
    second = open_vault()
    second.unlock("synthetic")
    first.put(CardSecrets(ICCID, ki=KEY))
    with pytest.raises(VaultError, match="changed in another process"):
        second.put(CardSecrets("8925620000000000002", ki=KEY))
    second.unlock("synthetic")
    assert second.get(ICCID).ki == KEY


def test_bulk_import_is_all_or_nothing(monkeypatch):
    vault = open_vault()
    vault.set_enabled(True, "synthetic")
    assert vault.put_many([CardSecrets(ICCID, ki=KEY)]) == 1
    with pytest.raises(VaultError, match="existing ICCIDs"):
        vault.put_many([CardSecrets(ICCID), CardSecrets("8925620000000000002")])
    assert vault.list() == [ICCID]
    def fail(*args):
        raise OSError("synthetic disk failure")
    monkeypatch.setattr("netlabs_sim_studio.vault.atomic_write", fail)
    with pytest.raises(OSError):
        vault.put_many([CardSecrets("8925620000000000002")])
    assert vault.list() == [ICCID]


def test_idle_callback_erases_state_without_a_gui_poll(monkeypatch):
    vault = open_vault()
    vault.set_enabled(True, "synthetic")
    vault.put(CardSecrets(ICCID, ki=KEY))
    vault.set_auto_lock_minutes(1)
    monkeypatch.setattr("netlabs_sim_studio.vault.time.monotonic", lambda: vault._last_used + 61)
    vault._idle_expired()
    assert vault._key is None and vault._entries == {} and vault._idle_timer is None
