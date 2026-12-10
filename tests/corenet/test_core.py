import io
import json
import runpy
import shutil
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest

from netlabs_sim_studio.api import ConfirmationRequired, StudioError
from netlabs_sim_studio.corenet import Subscriber, build_oai_uicc, build_open5gs, build_pyhss
from netlabs_sim_studio.corenet import push as module
from netlabs_sim_studio.corenet.targets import DEFAULT_TARGETS, load_targets, save_targets

K = "000102030405060708090a0b0c0d0e0f"
OPC = "101112131415161718191a1b1c1d1e1f"


@pytest.fixture
def subscriber():
    return Subscriber("001010000000001", K, OPC, msisdn="100001")


def test_builders_full_shapes(subscriber):
    doc = build_open5gs(subscriber)
    assert doc["schema_version"] == 1 and doc["security"]["sqn"] == 0
    assert doc["msisdn"] == ["100001"]
    sessions = doc["slice"][0]["session"]
    assert [s["qos"]["index"] for s in sessions] == [9, 5]
    assert all(s["type"] == 3 for s in sessions)
    assert len(sessions[1]["pcc_rule"]) == 2
    records = build_pyhss(subscriber, auc_id=1, internet_id=2, ims_id=3)
    assert records["subscriber"]["apn_list"] == "2,3"
    assert records["ims_subscriber"]["scscf_realm"] == "ims.mnc001.mcc001.3gppnetwork.org"
    assert 'nssai_sd = 0x000001;' in build_oai_uicc(subscriber)
    assert K not in build_oai_uicc(subscriber, masked=True)
    assert K not in repr(subscriber)


def test_validation_no_secret_in_error():
    with pytest.raises(StudioError) as error:
        Subscriber("001010000000001", "invalid-secret", OPC)
    assert "invalid-secret" not in str(error.value)


def test_preview_never_runs_and_masks_nested_fields(subscriber):
    def forbidden(*args, **kwargs):
        pytest.fail("A dry run must not run SSH")
    preview = module.push(DEFAULT_TARGETS["lab"], build_open5gs(subscriber), dry_run=True, runner=forbidden)
    assert K not in repr(preview) and OPC not in repr(preview)
    assert "BatchMode=yes" in preview.command
    assert 'updateOne' in preview.stdin and 'upsert: true' in preview.stdin
    assert 'deleteOne' not in preview.stdin
    assert 'Long.fromString' in preview.stdin
    assert "**" in preview.stdin


def test_diff_preserves_sqn_and_masks_changed_keys(subscriber):
    doc = build_open5gs(subscriber)
    existing = build_open5gs(subscriber)
    existing["security"].update(k="ff" * 16, sqn=9000)
    existing["unmanaged"] = "kept"
    diff = module.diff_documents(existing, doc)
    assert [(d.path, d.old, d.new) for d in diff] == [("security.k", "**", "**")]


@pytest.mark.parametrize("outcome", ["created", "updated", "unchanged"])
def test_push_confirmed_read_then_write(subscriber, outcome):
    calls = []
    def runner(argv, **kwargs):
        calls.append((argv, kwargs))
        payload = {"existing": None} if len(calls) == 1 else {"outcome": outcome, "imsi": subscriber.imsi}
        return subprocess.CompletedProcess(argv, 0, "NETLABS_JSON:" + json.dumps(payload), "")
    target, doc = DEFAULT_TARGETS["lab"], build_open5gs(subscriber)
    with pytest.raises(ConfirmationRequired):
        module.push(target, doc, runner=runner)
    assert calls == []
    result = module.push(target, doc, confirmed=True, runner=runner)
    assert result.outcome == outcome and len(calls) == 2
    assert all(call[1]["timeout"] == 30 for call in calls)
    assert K not in str(calls[0][0]) and K in calls[1][1]["input"]


def test_errors_do_not_echo_remote_output(subscriber):
    def runner(argv, **kwargs):
        return subprocess.CompletedProcess(argv, 1, K, OPC)
    with pytest.raises(StudioError) as error:
        module.push(DEFAULT_TARGETS["lab"], build_open5gs(subscriber), confirmed=True, runner=runner)
    assert K not in str(error.value) and OPC not in str(error.value)


def test_timeout_and_invalid_remote_response_are_clear(subscriber):
    def timeout(argv, **kwargs):
        raise subprocess.TimeoutExpired(argv, 1, output=K, stderr=OPC)
    target, document = DEFAULT_TARGETS["lab"], build_open5gs(subscriber)
    with pytest.raises(StudioError, match="timed out") as error:
        module.read_existing(target, document, runner=timeout)
    assert K not in str(error.value) and OPC not in str(error.value)
    for text in [K, "NETLABS_JSON:[]", 'NETLABS_JSON:{"outcome":"created"}']:
        def invalid(argv, response=text, **kwargs):
            return subprocess.CompletedProcess(argv, 0, response, "")
        with pytest.raises(StudioError):
            module.read_existing(target, document, runner=invalid)


def test_targets_roundtrip_and_pyhss_preview(subscriber):
    targets = load_targets()
    targets["other"] = replace(targets["lab"], name="other", host="lab-alias")
    save_targets(targets)
    assert load_targets()["other"].host == "lab-alias"
    preview = module.preview(targets["lab-ims"], build_pyhss(subscriber))
    assert "urllib.request" in preview.command[-1]
    assert K not in preview.stdin and OPC not in preview.stdin


def test_remote_pyhss_idempotency_and_foreign_keys(subscriber, monkeypatch, capsys):
    # Execute only the remote program against an in-process HTTP fake.
    namespace = runpy.run_path(str(Path(module.__file__).with_name("_pyhss_remote.py")), run_name="test_remote")
    records = build_pyhss(subscriber)
    calls = []
    state = {}
    def urlopen(request, timeout):
        route = request.full_url.removeprefix("http://127.0.0.1:8080")
        body = json.loads(request.data) if request.data else None
        calls.append((request.method, route, body))
        if route == "/apn/list":
            value = [{"apn": "internet", "apn_id": 10}, {"apn": "ims", "apn_id": 11}]
        else:
            kind = route.split("/")[1]
            if request.method == "GET":
                if kind not in state:
                    import urllib.error
                    raise urllib.error.HTTPError(request.full_url, 404, "absent", {}, None)
                value = state[kind]
            else:
                value = dict(body, **{kind + "_id": len(state) + 1})
                state[kind] = value
        return io.BytesIO(json.dumps(value).encode())
    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    payload = json.dumps({"api_url": "http://127.0.0.1:8080", "apply": True, "records": records})
    monkeypatch.setattr("sys.stdin", io.StringIO(payload))
    namespace["main"]()
    assert state["subscriber"]["auc_id"] == state["auc"]["auc_id"]
    assert state["subscriber"]["apn_list"] == "10,11"
    state["auc"]["sqn"] = 12345
    calls.clear()
    monkeypatch.setattr("sys.stdin", io.StringIO(payload))
    namespace["main"]()
    assert all(method == "GET" for method, _, _ in calls)
    assert '"outcome": "unchanged"' in capsys.readouterr().out


def test_push_rejects_stale_preview_before_write(subscriber):
    target, document = DEFAULT_TARGETS["lab"], build_open5gs(subscriber)
    current = build_open5gs(replace(subscriber, msisdn="100099"))
    calls = []
    def runner(argv, **kwargs):
        calls.append(kwargs)
        return subprocess.CompletedProcess(argv, 0, "NETLABS_JSON:" + json.dumps({"existing": current}), "")
    with pytest.raises(StudioError, match="changed since preview"):
        module.push(target, document, confirmed=True, expected_existing=document, runner=runner)
    assert len(calls) == 1


@pytest.mark.parametrize("mode", ["created", "updated", "unchanged", "stale"])
def test_generated_mongo_program_with_in_memory_database(subscriber, mode):
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node is optional for executing the generated JS against the local fake")
    document = build_open5gs(subscriber)
    existing = None if mode == "created" else build_open5gs(subscriber)
    if existing:
        existing["security"]["sqn"] = 98765
        existing["unmanaged"] = "preserved"
    if mode in {"updated", "stale"}:
        existing["msisdn"] = ["100099"]
    expected = document if mode == "stale" else existing
    script = module._mongo_script(document, apply=True, expected=expected)
    # This is a DB double, not a mongosh instance or core connection.
    harness = f'''let saved = {json.dumps(existing)};
const Long = {{fromString: Number}};
const EJSON = {{serialize: value => value}};
const print = console.log;
const assign = (key, value) => {{const parts = key.split("."); let parent = saved;
  for (const part of parts.slice(0, -1)) parent = parent[part] ??= {{}};
  parent[parts.at(-1)] = value;}};
const db = {{subscribers: {{findOne: query => saved,
  updateOne: (query, update, options) => {{
    const inserted = saved === null;
    if (inserted) saved = {{}};
    for (const [key, value] of Object.entries(update.$set)) assign(key, value);
    if (inserted) for (const [key, value] of Object.entries(update.$setOnInsert)) assign(key, value);
    return {{acknowledged: true, upsertedCount: inserted ? 1 : 0, modifiedCount: inserted ? 0 : 1}};
  }} }} }};
try {{ {script} }} catch (error) {{console.log("STALE:" + error.message);}}
console.log("SAVED:" + JSON.stringify(saved));
'''
    completed = subprocess.run([node, "-e", harness], capture_output=True, text=True, check=True, timeout=5)
    lines = completed.stdout.splitlines()
    if mode == "stale":
        assert lines[0].startswith("STALE:")
    else:
        assert json.loads(lines[0].removeprefix("NETLABS_JSON:"))["outcome"] == mode
    saved = json.loads(lines[-1].removeprefix("SAVED:"))
    assert saved["security"]["sqn"] == (0 if mode == "created" else 98765)
    if mode != "created":
        assert saved["unmanaged"] == "preserved"
