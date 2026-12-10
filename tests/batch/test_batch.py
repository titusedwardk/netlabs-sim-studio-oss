import sys
import types

import pytest

from netlabs_sim_studio.api import ApplyResult, CardSecrets, Change, ChangeSet, Snapshot, StudioError
from netlabs_sim_studio.batch import BatchRow, BatchRun, build_plan, read_csv

ICCID = "8925620000000000001"


@pytest.fixture
def planners(monkeypatch):
    calls = []
    for name, function in (("identity", "plan_identity"), ("network", "plan_test_plmn"), ("auth", "plan_auth")):
        module = types.ModuleType("netlabs_sim_studio.plans." + name)
        def plan(*args, _name=name, **kwargs):
            calls.append((_name, args, kwargs))
            return ChangeSet("synthetic", [Change("MF/ADF.USIM/EF." + _name, "00")])
        setattr(module, function, plan)
        monkeypatch.setitem(sys.modules, module.__name__, module)
    return calls


def snap(iccid=ICCID):
    return Snapshot(iccid, "sysmo-sja2", "00", "now", "test")


def test_csv_preserves_zeroes_and_rejects_ambiguous_adm(tmp_path):
    path = tmp_path / "batch.csv"
    path.write_text(f"ICCID,IMSI,PLMN,SPN,K,OPC,algorithm\n{ICCID},001010000000001,001/01,netLabs,{'00' * 16},{'11' * 16},milenage\n")
    row, = read_csv(path)
    assert row.imsi.startswith("001") and row.mcc == "001" and row.mnc == "01"
    assert "00" * 16 not in repr(row)
    path.write_text(f"ICCID,ADM\n{ICCID},SYNTHADM\n")
    with pytest.raises(StudioError, match="explicit ADM format"):
        read_csv(path)


def test_plans_lazily_composed_and_iccid_checked(planners):
    row = BatchRow(ICCID, imsi="001010000000001", spn="netLabs", mcc="001", mnc="01", ki="00" * 16, opc="11" * 16)
    with pytest.raises(StudioError, match="ICCID"):
        build_plan(snap("8925620000000000002"), row)
    assert planners == []
    plan = build_plan(snap(), row)
    assert len(plan.changes) == 2
    assert [call[0] for call in planners] == ["network", "auth"]
    assert planners[-1][2]["algorithm"] == "milenage"


def test_stepthrough_requires_verified_matching_plan(planners, tmp_path):
    run = BatchRun([BatchRow(ICCID, imsi="001010000000001")])
    plan = run.prepare(snap())
    assert not run.applied(ApplyResult(True, plan.changes, verified=False), ICCID)
    assert not run.applied(ApplyResult(True, plan.changes, verified=True), "other card")
    assert not run.applied(ApplyResult(True, [], verified=True), ICCID)
    with pytest.raises(StudioError):
        run.prepare(snap())
    assert run.applied(ApplyResult(True, plan.changes, verified=True), ICCID)
    assert run.current is None
    path = run.export_results(tmp_path / "results.csv")
    assert path.read_text().splitlines() == ["iccid,imsi,status,core_status", f"{ICCID},001010000000001,verified,not requested"]


def test_vault_reference_missing_is_not_ignored(planners):
    with pytest.raises(StudioError, match="vault reference"):
        build_plan(snap(), BatchRow(ICCID, vault_ref=ICCID))


def test_skip_is_explicit_and_never_skips_pending_plan(planners):
    run = BatchRun([BatchRow(ICCID, spn="netLabs")])
    run.prepare(snap())
    with pytest.raises(StudioError):
        run.skip()
    other = BatchRun([BatchRow(ICCID)])
    other.skip()
    assert other.current is None and other.results[0].status == "skipped"


def test_failure_does_not_advance_and_export_covers_unprocessed_cards(planners, tmp_path):
    run = BatchRun([BatchRow(ICCID, spn="netLabs"), BatchRow("8925620000000000002", spn="netLabs")])
    plan = run.prepare(snap())
    assert not run.applied(ApplyResult(False, failed=plan.changes[0], error="synthetic-secret"), ICCID)
    assert run.index == 0 and run.pending is plan
    text = run.export_results(tmp_path / "failed.csv").read_text()
    assert "failed; inspect before retry" in text and "not processed" in text
    assert "synthetic-secret" not in text
    assert run.applied(ApplyResult(True, plan.changes, verified=True), ICCID)
    assert len(run.results) == 1 and run.results[0].status == "verified"


def test_vault_original_imsi_does_not_override_new_plmn(planners):
    class StubVault:
        def get(self, iccid):
            return CardSecrets(iccid, imsi="641200000000001")
    build_plan(snap(), BatchRow(ICCID, mcc="001", mnc="01", vault_ref=ICCID), StubVault())
    assert planners[0][2]["imsi"] is None
