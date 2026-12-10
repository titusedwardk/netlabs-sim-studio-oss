import io
import json
import sys
import types

import pytest

from netlabs_sim_studio.api import (AdmStatus, ApplyResult, AuthResponse, Change, ChangeSet,
                                    FileValue, ReaderInfo, Snapshot, StudioError)
from netlabs_sim_studio.cli.main import main

KEY = "000102030405060708090a0b0c0d0e0f"


class StubSession:
    def __init__(self):
        self.closed = False
        self.calls = []
    def close(self):
        self.closed = True
    def read_all(self):
        return Snapshot("8925620000000000001", "generic", "00", "now", "test", {
            "MF/SECRET": FileValue("MF/SECRET", raw=KEY, decoded={"k": KEY}, secret=True)})
    def adm_status(self):
        return AdmStatus(False, None)
    def authenticate(self, rand, autn, app="USIM"):
        self.calls.append((rand, autn, app))
        return AuthResponse("9000", "success", res=KEY, ck=KEY, ik=KEY)
    def apply(self, changes, *, confirmed=False):
        assert confirmed
        self.calls.append(changes)
        return ApplyResult(True, changes.changes, verified=True)
    def restore_plan(self, snapshot):
        return ChangeSet("restore", [Change("MF/EF.TEST", "00")])


class StubService:
    def __init__(self):
        self.session = StubSession()
        self.connections = 0
    def list_readers(self):
        return [ReaderInfo(0, "Synthetic reader", True)]
    def connect(self, reader_index):
        self.connections += 1
        return self.session


def invoke(args, **kwargs):
    out, err = io.StringIO(), io.StringIO()
    code = main(args, stdout=out, stderr=err, **kwargs)
    return code, out.getvalue(), err.getvalue()


def test_readers_does_not_connect():
    service = StubService()
    code, out, err = invoke(["readers"], service=service)
    assert code == 0 and "Synthetic reader" in out
    assert service.connections == 0


def test_read_and_snapshot_mask_secrets(tmp_path):
    service = StubService()
    code, out, err = invoke(["read", "--json"], service=service)
    assert code == 0 and KEY not in out and "**" in out
    assert service.session.closed
    path = tmp_path / "snapshot.json"
    code, _, _ = invoke(["snapshot", str(path)], service=StubService())
    assert code == 0 and KEY not in path.read_text()


def test_apply_requires_confirmation_before_connecting(tmp_path):
    path = tmp_path / "plan.json"
    path.write_text(json.dumps({"title": "test", "changes": [{"path": "MF/EF.KEY", "new_raw": KEY, "secret": True}]}))
    service = StubService()
    assert invoke(["apply-plan", str(path)], service=service)[0] == 2
    assert service.connections == 0
    code, out, _ = invoke(["apply-plan", str(path), "--yes"], service=service)
    assert code == 0 and KEY not in out


def test_adm_and_aka_are_safe():
    code, out, _ = invoke(["adm-status"], service=StubService())
    assert code == 0 and json.loads(out)["remaining"] is None
    code, out, _ = invoke(["aka-test", "--rand", "00" * 16, "--autn", "11" * 16], service=StubService())
    assert code == 0 and KEY not in out
    service = StubService()
    assert invoke(["aka-test", "--rand", "bad", "--autn", "11" * 16], service=service)[0] == 2
    assert service.connections == 0


def test_lazy_fake_service(monkeypatch):
    module = types.ModuleType("netlabs_sim_studio.engine.fake")
    calls = []
    def factory(cards):
        calls.append(cards)
        return StubService()
    module.FakeCardService = factory
    monkeypatch.setitem(sys.modules, module.__name__, module)
    assert invoke(["--fake=generic", "readers"])[0] == 0
    assert calls == [{0: "generic"}]
    assert invoke(["--fake", "readers"])[0] == 0
    assert calls[-1] == {0: "sysmo-sja2"}


def test_vault_cli_lifecycle():
    assert invoke(["vault", "on"], passphrase_reader=lambda _: "synthetic")[0] == 0
    code, out, _ = invoke(["vault", "unlock"], passphrase_reader=lambda _: "synthetic")
    assert code == 0 and "no background unlock" in out
    assert invoke(["vault", "off", "--wipe"])[0] == 2
    assert invoke(["vault", "off", "--wipe", "--yes"])[0] == 0


def test_push_dry_run_has_no_ssh_or_hardware(monkeypatch):
    # The core push dry-run path is exercised with hidden synthetic key input.
    def forbidden(*args, **kwargs):
        pytest.fail("Dry run attempted a process")
    monkeypatch.setattr("subprocess.run", forbidden)
    code, out, err = invoke(["push", "--dry-run", "--imsi", "001010000000001"], passphrase_reader=lambda _: KEY)
    assert code == 0 and KEY not in out and "updateOne" in out


def test_restore_plan_uses_only_shared_snapshot_api(monkeypatch, tmp_path):
    module = types.ModuleType("netlabs_sim_studio.engine.snapshot")
    module.load = lambda path: StubSession().read_all()
    module.save = lambda snapshot: tmp_path / "saved.json"
    monkeypatch.setitem(sys.modules, module.__name__, module)
    code, out, _ = invoke(["restore-plan", str(tmp_path / "synthetic.json")], service=StubService())
    assert code == 0 and json.loads(out)["title"] == "restore"
    plan_path = tmp_path / "plan.json"
    code, _, _ = invoke(["restore-plan", "synthetic.json", "--output", str(plan_path)], service=StubService())
    assert code == 0 and json.loads(plan_path.read_text())["changes"][0]["new_raw"] == "00"
    assert invoke(["snapshot"], service=StubService())[0] == 0


def test_invalid_plan_never_connects(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text('{"title":"bad","changes":[{"path":"MF/EF.TEST","new_raw":"secret-value"}]}')
    service = StubService()
    code, _, err = invoke(["apply-plan", str(path), "--yes"], service=service)
    assert code == 2 and service.connections == 0 and "secret-value" not in err


def test_card_error_does_not_leak_file_bytes():
    service = StubService()
    def fail():
        raise StudioError(KEY)
    service.session.read_all = fail
    code, out, err = invoke(["read"], service=service)
    assert code == 2 and KEY not in out + err
    assert service.session.closed


def test_explicit_adm_format_and_low_retry_confirmation(tmp_path):
    path = tmp_path / "plan.json"
    path.write_text(json.dumps({"title": "test", "changes": [{"path": "MF/EF.TEST", "new_raw": "00"}]}))
    service = StubService()
    attempts = []
    service.session.verify_adm = lambda *args, **kwargs: attempts.append((args, kwargs))
    args = ["apply-plan", str(path), "--yes", "--adm-format", "ascii-upper"]
    code, _, err = invoke(args, service=service, passphrase_reader=lambda _: "SYNTHADM")
    assert code == 2 and "--confirm-adm-risk" in err and attempts == []
    code, _, err = invoke([*args, "--confirm-adm-risk"], service=service, passphrase_reader=lambda _: "SYNTHADM")
    assert code == 0 and len(attempts) == 1 and attempts[0][1] == {"confirmed": True}
