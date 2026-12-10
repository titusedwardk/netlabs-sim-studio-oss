"""Exercise package boundaries with small GUI-owned doubles, never companion engines."""
import importlib
import json
import sys
import threading
from types import ModuleType, SimpleNamespace

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QMessageBox
from netlabs_sim_studio.api import (
    AdmFormat, ApduLogEntry, ApplyResult, CardSecrets, Change,
    ChangeSet, Capability, CapabilityState, FileValue,
)
from netlabs_sim_studio.gui.context import Context
from netlabs_sim_studio.gui.dialogs import AdmDialog, ReviewDialog, SnapshotsDialog
from doubles import FakeService, FakeVault


@pytest.fixture
def connected(qtbot):
    ctx = Context(FakeService())
    ctx.connect_card(0)
    qtbot.waitUntil(lambda: ctx.snapshot() is not None)
    yield ctx
    ctx.shutdown()


def planner(monkeypatch, module, function, capture):
    fake = ModuleType('netlabs_sim_studio.plans.' + module)
    def plan(snapshot, *args, **kwargs):
        capture.append((snapshot, args, kwargs))
        return ChangeSet('Synthetic plan', [Change('MF/EF.TEST', '1234')])
    setattr(fake, function, plan)
    monkeypatch.setitem(sys.modules, fake.__name__, fake)


@pytest.mark.parametrize('tab,module,function,action,expected', [
    ('identity_tab', 'identity', 'plan_identity', 'identity', {'imsi': '001010000000999', 'mnc_length': 2}),
    ('network_tab', 'network', 'plan_test_plmn', 'preset', {'mcc': '001', 'mnc': '01'}),
    ('network_tab', 'network', 'plan_plmn_lists', 'list', {}),
    ('isim_tab', 'isim', 'plan_isim', 'isim', {'domain': 'ims.mnc001.mcc001.3gppnetwork.org'}),
    ('auth_tab', 'auth', 'plan_auth', 'auth', {'profile_id': 'sysmo-sja2', 'algorithm': 'milenage'}),
    ('fiveg_tab', 'fiveg', 'plan_suci', 'fiveg', {'routing_indicator': '0000', 'suci_by_usim': False}),
])
def test_planner_wiring(connected, qtbot, monkeypatch, tab, module, function, action, expected):
    ctx = connected
    calls = []
    planner(monkeypatch, module, function, calls)
    if tab == 'fiveg_tab':
        ctx.session().info.has_df_5gs = True
        ctx.capability_states = [CapabilityState(c, True) for c in Capability]
    page = importlib.import_module('netlabs_sim_studio.gui.tabs.' + tab).create_page(ctx)
    qtbot.addWidget(page)
    if action == 'identity':
        page.fields['imsi'].setText('001010000000999')
        page.fields['mnc_length'].setText('2')
        page._queue()
    elif action == 'preset':
        page.plan('network', 'plan_test_plmn', mcc='001', mnc='01', imsi=page.imsi.text(), spn=page.spn.text())
    elif action == 'list':
        page._add()
        page._queue_list()
    elif action == 'isim':
        page.domain.setText(expected['domain'])
        page._queue()
    elif action == 'auth':
        page.k.setText('00' * 16)
        page.operator.setText('11' * 16)
        page._queue()
    else:
        page._queue()
    qtbot.waitUntil(lambda: bool(ctx.pending))
    assert len(calls) == 1
    assert calls[0][0] is ctx.snapshot()
    for key, value in expected.items():
        assert calls[0][2][key] == value
    if action == 'list':
        assert calls[0][2]['hplmn'][0].act == frozenset({'utran', 'eutran', 'ngran', 'gsm'})


def test_services_length_and_diff(connected, qtbot, monkeypatch):
    ctx = connected
    ctx.snapshot().files['MF/ADF.USIM/EF.UST'].raw = '01' + '00' * 11
    codecs = ModuleType('netlabs_sim_studio.codecs')
    codecs.service_names = lambda table: {1: 'Local phone book', 96: 'Synthetic service'}
    monkeypatch.setitem(sys.modules, codecs.__name__, codecs)
    calls = []
    planner(monkeypatch, 'services', 'plan_services', calls)
    from netlabs_sim_studio.gui.tabs.services_tab import create_page
    from PySide6.QtCore import Qt
    page = create_page(ctx)
    qtbot.addWidget(page)
    qtbot.waitUntil(lambda: page.list.count() == 96)
    assert page.original == {1}
    page.list.item(0).setCheckState(Qt.CheckState.Unchecked)
    page.list.item(95).setCheckState(Qt.CheckState.Checked)
    page._queue()
    qtbot.waitUntil(lambda: bool(calls))
    assert calls[0][2]['enable'] == {96}
    assert calls[0][2]['disable'] == {1}
    page.search.setText('Local phone')
    assert not page.list.item(0).isHidden()
    assert page.list.item(95).isHidden()


def test_adm_vault_format_and_no_reentrant_attempt(connected, qtbot):
    ctx = connected
    vault = FakeVault()
    vault.put(CardSecrets(ctx.session().info.iccid, adm1='12345678', adm_format=AdmFormat.ASCII_UPPER))
    ctx.set_vault(vault)
    dialog = AdmDialog(ctx)
    qtbot.addWidget(dialog)
    dialog._fill()
    assert dialog.selected_format() == AdmFormat.ASCII_UPPER
    assert dialog.input.text() == '12345678'
    gate = threading.Event()
    original = ctx.session().verify_adm
    ctx.session().verify_adm = lambda *a, **kw: (gate.wait(2), original(*a, **kw))[1]
    try:
        dialog.confirm.setChecked(True)
        dialog.verify.click()
        dialog.radios[AdmFormat.ASCII].setChecked(True)
        dialog.input.setText('87654321')
        assert not dialog.verify.isEnabled()
        dialog.verify.click()
    finally:
        gate.set()
    qtbot.waitUntil(lambda: ctx.session().verify_calls == 1)


def test_review_stops_and_preserves_unapplied(connected, qtbot):
    ctx = connected
    changes = [Change('MF/EF.A', '11'), Change('MF/EF.B', '22'), Change('MF/EF.C', '33')]
    ctx.queue(ChangeSet('Three files', changes))
    seen = []
    def apply(changeset, *, confirmed=False):
        seen.append(confirmed)
        return ApplyResult(False, [changes[0]], changes[1], 'Access denied (6982)', '/tmp/pre.json', True)
    ctx.session().apply = apply
    dialog = ReviewDialog(ctx)
    qtbot.addWidget(dialog)
    dialog.apply_confirmed()
    dialog.apply_confirmed()
    qtbot.waitUntil(lambda: 'Stopped' in dialog.result.text())
    assert seen == [True]
    assert ctx.pending.changes == changes[1:]
    assert dialog.table.item(1, 3).text() == 'Failed'
    assert dialog.table.item(2, 3).text() == 'Not attempted'
    assert '6982' in dialog.result.text()


def test_expert_blocks_writes_and_masks_history(connected, qtbot):
    from netlabs_sim_studio.gui.tabs.expert_tab import create_page, masked_log
    ctx = connected
    calls = []
    ctx.session().send_apdu = lambda apdu: (calls.append(apdu) or ('sensitive-response', '9000'))
    page = create_page(ctx)
    qtbot.addWidget(page)
    page.command.setText('00 D6 00 00 01 AA')
    page._send()
    qtbot.waitUntil(lambda: not ctx._jobs)
    assert calls == []
    page.command.setText('00 A4 00 04 02 3F 00')
    page._send()
    qtbot.waitUntil(lambda: bool(calls))
    qtbot.waitUntil(lambda: '9000' in page.console.toPlainText())
    assert 'sensitive-response' not in page.console.toPlainText()
    assert '3f00' not in page.console.toPlainText().lower()
    assert 'secret' not in masked_log(ApduLogEntry(1.0, '0020000a08secret', 'secret', '9000', 'Success', True))


def test_ui_event_loop_keeps_running(connected, qtbot):
    ctx = connected
    release = threading.Event()
    fired = []
    ctx.run(lambda: release.wait(2))
    QTimer.singleShot(10, lambda: fired.append(True))
    try:
        qtbot.waitUntil(lambda: bool(fired), timeout=500)
    finally:
        release.set()


def test_settings_secret_filter_and_theme(connected, qtbot):
    from netlabs_sim_studio.gui.tabs.settings_tab import create_page
    from netlabs_sim_studio import paths
    ctx = connected
    page = create_page(ctx)
    qtbot.addWidget(page)
    ctx.settings()['ki'] = 'synthetic-must-not-persist'
    ctx.settings()['core'] = {'target': 'lab', 'ssh_host': 'core1', 'passphrase': 'synthetic-must-not-persist'}
    page.theme.setCurrentIndex(page.theme.findData('dark'))
    page._save()
    persisted = paths.settings_file().read_text()
    assert 'synthetic-must-not-persist' not in persisted
    assert json.loads(persisted)['theme'] == 'dark'
    assert json.loads(persisted)['core'] == {'target': 'lab', 'ssh_host': 'core1'}


def test_snapshot_workflow_uses_current_iccid(connected, qtbot, monkeypatch, tmp_path):
    ctx = connected
    snapshot = ctx.snapshot()
    saved = tmp_path / 'snapshot.json'
    calls = []
    module = ModuleType('netlabs_sim_studio.engine.snapshot')
    module.list_snapshots = lambda iccid: (calls.append(('list', iccid)) or [saved])
    module.load = lambda path: snapshot
    module.diff = lambda a, b: [('MF/EF.TEST', '00', '11')]
    monkeypatch.setitem(sys.modules, module.__name__, module)
    ctx.session().restore_plan = lambda snap: ChangeSet('Restore', [Change('MF/EF.TEST', '00')])
    dialog = SnapshotsDialog(ctx)
    qtbot.addWidget(dialog)
    qtbot.waitUntil(lambda: dialog.first.count() == 1)
    dialog._diff()
    qtbot.waitUntil(lambda: 'MF/EF.TEST' in dialog.output.toPlainText())
    dialog._restore()
    qtbot.waitUntil(lambda: bool(ctx.pending))
    assert calls == [('list', snapshot.iccid)]


def test_aka_success_and_resync(connected, qtbot, monkeypatch):
    from netlabs_sim_studio.gui.tabs.aka_tab import create_page
    ctx = connected
    module = ModuleType('netlabs_sim_studio.crypto.aka')
    module.generate_vector = lambda *a, **kw: SimpleNamespace(rand=b'\x00' * 16, autn=b'\x00' * 16)
    module.check = lambda *a: SimpleNamespace(ok=True, kind='success')
    monkeypatch.setitem(sys.modules, module.__name__, module)
    page = create_page(ctx)
    qtbot.addWidget(page)
    page.k.setText('00' * 16)
    page.opc.setText('11' * 16)
    page._test()
    qtbot.waitUntil(lambda: page.result.text() == 'PASS')
    assert page.history.rowCount() == 1
    from netlabs_sim_studio.api import AuthResponse
    ctx.session().authenticate = lambda *a: AuthResponse('9000', 'sync_failure', auts='00' * 14)
    module.check = lambda *a: SimpleNamespace(ok=False, kind='sync_failure')
    module.resync_sqn = lambda *a, **kw: 123
    page._test()
    qtbot.waitUntil(lambda: page.result.text() == 'FAIL')
    assert 'SQN to 123' in page.explanation.text()
    assert page.history.rowCount() == 2
    ctx.drop_card()
    assert page.history.rowCount() == 0
    assert page.k.text() == ''


def test_report_excludes_secret_files(connected, qtbot, monkeypatch, tmp_path):
    from PySide6.QtWidgets import QFileDialog
    from netlabs_sim_studio.gui.tabs.overview_tab import create_page
    ctx = connected
    snapshot = ctx.snapshot()
    snapshot.files['MF/DF.SYSTEM/EF.AUTH_KEY'] = FileValue('MF/DF.SYSTEM/EF.AUTH_KEY', raw='0123456789abcdef', decoded={'ki': '0123456789abcdef'}, secret=True)
    report = tmp_path / 'report.json'
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *a, **kw: (str(report), 'JSON (*.json)'))
    page = create_page(ctx)
    qtbot.addWidget(page)
    page._export()
    content = report.read_text()
    assert 'AUTH_KEY' not in content
    assert '0123456789abcdef' not in content
    assert snapshot.iccid in content
    assert page.badges['Location state'].text() == 'Registration rejected'


def test_review_cancel_never_sends_apply(connected, qtbot, monkeypatch):
    ctx = connected
    calls = []
    ctx.session().apply = lambda *a, **kw: calls.append(True)
    ctx.queue(ChangeSet('One file', [Change('MF/EF.TEST', '11')]))
    dialog = ReviewDialog(ctx)
    qtbot.addWidget(dialog)
    monkeypatch.setattr(QMessageBox, 'question', lambda *a, **kw: QMessageBox.StandardButton.Cancel)
    dialog._confirm_apply()
    assert calls == []
    assert len(ctx.pending.changes) == 1


def test_startup_fake_missing_shows_clear_dialog(qapp, monkeypatch):
    import builtins
    from netlabs_sim_studio.gui.app import main
    real_import = builtins.__import__
    def fail_engine(name, *args, **kwargs):
        if name.startswith('netlabs_sim_studio.engine'):
            raise ModuleNotFoundError('Fake engine package is missing.', name=name)
        return real_import(name, *args, **kwargs)
    monkeypatch.setattr(builtins, '__import__', fail_engine)
    messages = []
    monkeypatch.setattr(QMessageBox, 'critical', lambda parent, title, message: messages.append(message))
    assert main(['--fake=sysmo-sja2']) == 1
    assert 'Fake engine package is missing' in messages[0]


def test_pending_plan_discarded_after_card_change(connected, qtbot, monkeypatch):
    ctx = connected
    from netlabs_sim_studio.gui.tabs.identity_tab import create_page
    module = ModuleType('netlabs_sim_studio.plans.identity')
    entered, release = threading.Event(), threading.Event()
    def build(snapshot, **kwargs):
        entered.set()
        release.wait(2)
        return ChangeSet('Stale', [Change('MF/EF.TEST', '11')])
    module.plan_identity = build
    monkeypatch.setitem(sys.modules, module.__name__, module)
    page = create_page(ctx)
    qtbot.addWidget(page)
    page.fields['imsi'].setText('001010000000999')
    page._queue()
    try:
        qtbot.waitUntil(entered.is_set)
        ctx.drop_card()
    finally:
        release.set()
    qtbot.waitUntil(lambda: not ctx._jobs)
    assert not ctx.pending


def test_suci_public_import_never_queues_private_key(connected, qtbot, monkeypatch):
    ctx = connected
    ctx.session().info.has_df_5gs = True
    ctx.capability_states = [CapabilityState(c, True) for c in Capability]
    from netlabs_sim_studio.gui.tabs.fiveg_tab import create_page
    calls = []
    planner(monkeypatch, 'fiveg', 'plan_suci', calls)
    page = create_page(ctx)
    qtbot.addWidget(page)
    page.public.setText('11' * 32)
    page.private.setText('22' * 32)
    page._use_public()
    page._queue()
    qtbot.waitUntil(lambda: bool(calls))
    assert calls[0][2]['hn_keys'][0]['hnet_pubkey'] == '11' * 32
    assert '22' * 32 not in str(calls)
    ctx.drop_card()
    assert not page.private.text()


def test_closed_adm_dialog_finishes_without_touching_deleted_widgets(connected, qtbot):
    from PySide6.QtCore import Qt
    from shiboken6 import isValid
    ctx = connected
    release = threading.Event()
    original = ctx.session().verify_adm
    ctx.session().verify_adm = lambda *a, **kw: (release.wait(2), original(*a, **kw))[1]
    dialog = AdmDialog(ctx)
    dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    dialog.show()
    dialog.radios[AdmFormat.ASCII].setChecked(True)
    dialog.input.setText('12345678')
    dialog.confirm.setChecked(True)
    dialog.verify.click()
    dialog.reject()
    try:
        qtbot.waitUntil(lambda: not isValid(dialog))
    finally:
        release.set()
    qtbot.waitUntil(lambda: ctx.adm.verified)
    assert ctx.session().verify_calls == 1


def test_screenshot_helper_is_fake_and_renders_all_tabs(qapp, tmp_path):
    from netlabs_sim_studio.gui.screenshot import render
    from netlabs_sim_studio.gui.tabs import load_tabs
    outputs = render(tmp_path / 'screenshots')
    assert len(outputs) == len(load_tabs())
    assert all(path.read_bytes().startswith(b'\x89PNG') for path in outputs)
