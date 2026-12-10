"""End-to-end workflows use the real GUI, planners, codecs, crypto and fake engine."""
import json
from dataclasses import replace
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox, QInputDialog
from netlabs_sim_studio import codecs as c, paths
from netlabs_sim_studio.crypto import aka
from netlabs_sim_studio.engine import snapshot
from netlabs_sim_studio.gui.dialogs import ReviewDialog, SnapshotsDialog
from .conftest import worker

U = 'MF/ADF.USIM/'
K, OPC = '00112233445566778899aabbccddeeff', 'ffeeddccbbaa99887766554433221100'


def page(window, title):
    return next(p for m, p in zip(window.modules, window.pages, strict=False) if m.TITLE == title)


def apply(ctx, qtbot):
    qtbot.waitUntil(lambda: not ctx._jobs)
    assert ctx.pending
    dialog = ReviewDialog(ctx)
    qtbot.addWidget(dialog)
    dialog.apply_confirmed()
    qtbot.waitUntil(lambda: not ctx._jobs)
    assert 'Completed' in dialog.result.text(), dialog.result.text()
    assert not ctx.pending
    dialog.close()


@pytest.mark.parametrize('profile', ['sysmo-sja2', 'sysmo-sja5', 'eastcompeace', 'generic'])
@pytest.mark.parametrize('theme', ['dark', 'light'])
def test_all_tabs_with_real_fake(studio, profile, theme):
    ctx, window = studio(profile, theme, adm=False)
    assert [m.TITLE for m in window.modules] == [
        'Card', 'Overview', 'Identity', 'Network', 'Authentication', 'Services',
        'ISIM', '5G / SUCI', 'PINs', 'AKA test', 'Core network', 'Batch',
        'Vault', 'Expert', 'Settings']
    assert window.navigation.verticalScrollBar().maximum() == 0
    assert window.navigation.visualItemRect(window.navigation.item(14)).bottom() <= window.navigation.viewport().height()
    for n in range(window.navigation.count()):
        window.navigation.setCurrentRow(n)
        assert window.stack.currentWidget()
    overview = page(window, 'Overview')
    text = ' '.join(v.text() for v in overview.cards.values())
    assert 'Acc0' not in text and 'Rfu' not in text and 'None, None' not in text
    assert '2 digits' in text and '5G NG-RAN' in text
    assert ('LA not allowed' in text) == (profile == 'eastcompeace')
    assert overview.cards['Identity'].text().count('<b>AD</b>') == 1
    assert overview.location_chips['LOCI'].objectName() == ('rejectBadge' if profile == 'eastcompeace' else 'notUpdatedBadge')
    if profile == 'sysmo-sja5':
        assert set(overview.location_chips) >= {'5GS3GPPLOCI', '5GSN3GPPLOCI'}
        assert not overview.location_chips['5GS3GPPLOCI'].isHidden()
    assert page(window, 'Network').table.cellWidget(0, 2).isChecked()
    assert page(window, 'Network').table.cellWidget(0, 3).isChecked()
    loci = ctx.snapshot().files[U + 'EF.LOCI']
    overview._refresh(replace(ctx.snapshot(), files={**ctx.snapshot().files, loci.path: replace(loci, raw=loci.raw[:-2] + '00')}))
    assert overview.location_chips['LOCI'].objectName() == 'updatedBadge'
    assert overview.location_chips['LOCI'].text() == 'updated'


@pytest.mark.parametrize('profile', ['sysmo-sja2', 'eastcompeace'])
def test_test_plmn_preset(studio, qtbot, profile):
    ctx, window = studio(profile)
    if profile == 'eastcompeace':
        assert worker(ctx, qtbot, ctx.session().adm_status).remaining == 10
    network = page(window, 'Network')
    network.imsi.setText('001010000000999')
    network.spn.setText('netLabs Test')
    network.plan('network', 'plan_test_plmn', mcc='001', mnc='01', imsi=network.imsi.text(), spn=network.spn.text())
    apply(ctx, qtbot)
    snap = ctx.snapshot()
    assert c.decode_imsi(snap.files[U + 'EF.IMSI'].raw) == '001010000000999'
    assert snap.files[U + 'EF.HPLMNwAcT'].raw.startswith('00f110c8c0')
    assert all(snap.files[U + 'EF.' + name].raw.endswith('01') for name in ('LOCI', 'PSLOCI', 'EPSLOCI'))


def test_identity_and_plmn_act_edit(studio, qtbot):
    ctx, window = studio()
    identity = page(window, 'Identity')
    for key, value in {'imsi': '001010000000123', 'msisdn': '+256700000123', 'spn': 'Lab', 'acc': '0021', 'mnc_length': '2'}.items():
        identity.fields[key].setText(value)
    identity._queue()
    apply(ctx, qtbot)
    assert c.decode_acc(ctx.snapshot().files[U + 'EF.ACC'].raw) == {0, 5}
    assert c.decode_msisdn(ctx.snapshot().files[U + 'EF.MSISDN'].records[0])['number'] == '+256700000123'
    network = page(window, 'Network')
    network.table.item(0, 0).setText('641')
    network.table.item(0, 1).setText('10')
    network.table.cellWidget(0, 2).setChecked(False)
    network._queue_list()
    apply(ctx, qtbot)
    entry = c.decode_plmn_act(ctx.snapshot().files[U + 'EF.HPLMNwAcT'].raw[:10])
    assert (entry.mcc, entry.mnc) == ('641', '10')
    assert entry.act == frozenset({'eutran', 'ngran', 'gsm', 'gsm-compact'})


def test_services_eastcompeace_limit(studio, qtbot):
    ctx, window = studio('eastcompeace')
    services = page(window, 'Services')
    assert services.list.count() == 96
    services.list.item(95).setCheckState(Qt.CheckState.Checked)
    services._queue()
    apply(ctx, qtbot)
    assert len(ctx.snapshot().files[U + 'EF.UST'].raw) == 24
    assert int(ctx.snapshot().files[U + 'EF.UST'].raw[-2:], 16) & 128
    from netlabs_sim_studio.plans.services import plan_services
    with pytest.raises(ValueError):
        plan_services(ctx.snapshot(), 'UST', enable={124}, disable=set())


def test_isim_and_pcscf_alias(studio, qtbot):
    ctx, window = studio()
    isim = page(window, 'ISIM')
    isim.impi.setText('lab@ims.example.org')
    isim.domain.setText('ims.example.org')
    isim.impus.setPlainText('sip:lab@ims.example.org')
    isim.pcscf.setText('192.0.2.10')
    isim._queue()
    apply(ctx, qtbot)
    assert c.decode_impi(ctx.snapshot().files['MF/ADF.ISIM/EF.IMPI'].raw) == 'lab@ims.example.org'
    assert c.decode_pcscf(ctx.snapshot().files['MF/ADF.ISIM/EF.PCSCF'].records[0]) == '192.0.2.10'


def test_suci_sja5(studio, qtbot):
    ctx, window = studio('sysmo-sja5')
    fiveg = page(window, '5G / SUCI')
    fiveg._generate()
    qtbot.waitUntil(lambda: not ctx._jobs)
    private = fiveg.private.text()
    assert private
    fiveg._use_public()
    fiveg._queue()
    apply(ctx, qtbot)
    value = c.decode_suci_calc_info(ctx.snapshot().files[U + 'DF.5GS/EF.SUCI_Calc_Info'].raw)
    assert value['hnet_pubkey_list'][0]['hnet_pubkey'] == fiveg.public.text()
    assert private not in json.dumps(value)
    assert all(private not in p.read_text() for p in paths.snapshots_dir().rglob('*.json'))


def test_pin_change(studio, qtbot, monkeypatch):
    ctx, window = studio()
    monkeypatch.setattr(QMessageBox, 'question', lambda *a, **kw: QMessageBox.StandardButton.Yes)
    pins = page(window, 'PINs')
    pins.old.setText('1234')
    pins.new.setText('4321')
    pins._act('change')
    qtbot.waitUntil(lambda: not ctx._jobs)
    pins.old.setText('4321')
    pins._act('verify')
    qtbot.waitUntil(lambda: not ctx._jobs)
    assert 'verified' in pins.status.text()
    assert not pins.old.text() and not pins.new.text()
    assert '34333231' not in str(worker(ctx, qtbot, ctx.session().apdu_log))


@pytest.mark.parametrize('algorithm,profile', [('milenage', 'sysmo-sja2'), ('xor', 'sysmo-sja2'), ('tuak', 'sysmo-sja5')])
def test_auth_programming_and_aka_pass(studio, qtbot, algorithm, profile):
    ctx, window = studio(profile)
    auth = page(window, 'Authentication')
    auth.algorithm.setCurrentIndex(auth.algorithm.findData(algorithm))
    auth.k.setText(K)
    operator = OPC * 2 if algorithm == 'tuak' else OPC
    auth.operator.setText(operator)
    auth._queue()
    qtbot.waitUntil(lambda: not ctx._jobs)
    assert ctx.pending.changes and all(change.secret and change.old_text == '<secret>' for change in ctx.pending.changes)
    apply(ctx, qtbot)
    vector = aka.generate_vector(k=K, **({} if algorithm == 'xor' else {'opc': operator}), sqn=10, algorithm=algorithm)
    response = worker(ctx, qtbot, lambda: ctx.session().authenticate(vector.rand, vector.autn))
    assert aka.check(vector, response).ok
    tester = page(window, 'AKA test')
    tester.algorithm.setCurrentIndex(tester.algorithm.findData(algorithm))
    tester.k.setText(K)
    tester.opc.setText(operator)
    tester.sqn.setText('11')
    tester._test()
    qtbot.waitUntil(lambda: not ctx._jobs)
    assert tester.result.text() == 'PASS'
    assert all(value.raw is None for value in ctx.snapshot().files.values() if value.secret)
    for file in [*paths.audit_dir().glob('*.jsonl'), *paths.snapshots_dir().rglob('*.json')]:
        assert K not in file.read_text() and operator not in file.read_text()
    ctx.drop_card()
    assert 'Verify ADM' in tester.current_config.text()
    assert not tester.milenage_constants


@pytest.mark.parametrize('algorithm', ['milenage', 'xor', 'tuak'])
def test_sync_failure_and_sqn_recovery(studio, qtbot, algorithm):
    ctx, window = studio('sysmo-sja5' if algorithm == 'tuak' else 'sysmo-sja2')
    from netlabs_sim_studio.plans.auth import plan_auth
    operator = OPC * 2 if algorithm == 'tuak' else OPC
    plan = plan_auth(ctx.snapshot(), ctx.snapshot().profile_id, algorithm=algorithm, k=K,
                     **({} if algorithm == 'xor' else {'opc': operator}))
    assert worker(ctx, qtbot, lambda: ctx.session().apply(plan, confirmed=True)).ok
    vector = aka.generate_vector(k=K, **({} if algorithm == 'xor' else {'opc': operator}), sqn=99, algorithm=algorithm)
    assert worker(ctx, qtbot, lambda: ctx.session().authenticate(vector.rand, vector.autn)).kind == 'success'
    tester = page(window, 'AKA test')
    tester.algorithm.setCurrentIndex(tester.algorithm.findData(algorithm))
    tester.k.setText(K)
    tester.opc.setText(operator)
    tester.sqn.setText('1')
    tester._test()
    qtbot.waitUntil(lambda: not ctx._jobs)
    assert tester.result.text() == 'FAIL'
    assert 'SQN to 99' in tester.explanation.text()
    tester.sqn.setText('100')
    tester._test()
    qtbot.waitUntil(lambda: not ctx._jobs)
    assert tester.result.text() == 'PASS'


def test_advanced_auth_current_values_and_private_working_snapshot(studio, qtbot):
    ctx, window = studio()
    auth = page(window, 'Authentication')
    assert auth.working_snapshot is not ctx.snapshot()
    assert auth.parameters.rotations['r1'].value() == 64
    auth.advanced.setChecked(True)
    auth.parameters.reset_standard()
    auth.parameters.rotations['r1'].setValue(63)
    auth.parameters.edit_sqn.setChecked(True)
    auth.parameters.delta_max.setText('123456')
    auth.res.setCurrentIndex(auth.res.findData(4))
    auth.k.setText(K)
    auth.operator.setText(OPC)
    auth._queue()
    apply(ctx, qtbot)
    from pySim.sysmocom_sja2 import EF_MILENAGE_CFG, EF_USIM_SQN
    config = worker(ctx, qtbot, lambda: ctx.session().read_file('MF/DF.SYSTEM/EF.MILENAGE_CFG'))
    sqn = worker(ctx, qtbot, lambda: ctx.session().read_file(U + 'EF.USIM_SQN'))
    assert EF_MILENAGE_CFG().decode_hex(config.raw)['r1'] == 63
    assert EF_USIM_SQN().decode_hex(sqn.raw)['delta_max'] == 123456
    assert all(v.raw is None and v.decoded is None for v in ctx.snapshot().files.values() if v.secret)
    # A reset changes the proposed values while retaining the card/default comparison.
    assert auth.parameters.current_constants['r1'].text() == '63 bits'
    auth.parameters.edit_constants.setChecked(False)
    assert auth.parameters.reset_button.isEnabled()
    auth.parameters.reset_button.click()
    assert auth.parameters.rotations['r1'].value() == 64
    assert auth.parameters.current_constants['r1'].text() == '63 bits'
    assert auth.parameters.edit_constants.isChecked()


def test_snapshot_restore_and_stale_card_refusal(studio, qtbot):
    ctx, window = studio()
    saved = worker(ctx, qtbot, lambda: snapshot.save(ctx.snapshot()))
    identity = page(window, 'Identity')
    identity.fields['spn'].setText('Changed')
    identity._queue()
    apply(ctx, qtbot)
    dialog = SnapshotsDialog(ctx)
    qtbot.addWidget(dialog)
    qtbot.waitUntil(lambda: not ctx._jobs)
    dialog.first.setCurrentIndex(dialog.first.findData(str(saved)))
    dialog._restore()
    apply(ctx, qtbot)
    assert c.decode_spn(ctx.snapshot().files[U + 'EF.SPN'].raw)['spn'] == 'netLabs!UG-5G'
    from netlabs_sim_studio.plans.identity import plan_identity
    stale = plan_identity(ctx.snapshot(), acc=2)
    other = plan_identity(ctx.snapshot(), acc=4)
    assert worker(ctx, qtbot, lambda: ctx.session().apply(other, confirmed=True)).ok
    result = worker(ctx, qtbot, lambda: ctx.session().apply(stale, confirmed=True))
    assert not result.ok and 'changed since snapshot' in result.error.lower()


def test_unrestricted_unlock_masking_and_audit(studio, qtbot, monkeypatch):
    ctx, window = studio()
    expert = page(window, 'Expert')
    monkeypatch.setattr(QInputDialog, 'getText', lambda *a, **kw: ('wrong', True))
    expert._unlock()
    assert not expert.unrestricted
    monkeypatch.setattr(QInputDialog, 'getText', lambda *a, **kw: ('I UNDERSTAND', True))
    expert._unlock()
    assert expert.unrestricted and not window.unrestricted_banner.isHidden()
    qtbot.waitUntil(lambda: window.navigation.verticalScrollBar().maximum() == 0)
    worker(ctx, qtbot, lambda: ctx.session().read_file(U + 'EF.ACC'))
    expert.command.setText('00d60000020021')
    expert._send()
    qtbot.waitUntil(lambda: not ctx._jobs)
    assert ctx.session()._io.state.files[U + 'EF.ACC'].raw == '0021'
    assert snapshot.list_snapshots(ctx.snapshot().iccid)
    command = '002000010831323334ffffffff'
    expert.command.setText(command)
    expert._send()
    qtbot.waitUntil(lambda: not ctx._jobs)
    logs = worker(ctx, qtbot, ctx.session().apdu_log)
    assert logs[-1].masked and '31323334' not in logs[-1].command
    audit = '\n'.join(p.read_text() for p in paths.audit_dir().glob('*.jsonl'))
    assert 'unrestricted' in audit and '31323334' not in audit and command not in audit
    ctx.drop_card()
    assert not expert.unrestricted and window.unrestricted_banner.isHidden()


def test_secret_presence_does_not_read_keys_or_persist(studio, qtbot):
    ctx, _ = studio(adm=False)
    snap = ctx.snapshot()
    secret = snap.files[U + 'EF.USIM_AUTH_KEY']
    assert secret.secret and secret.raw is None and secret.decoded is None and secret.size == 33
    assert secret.access['update'] == 'ADM1' and secret.structure == 'transparent'
    # SELECT-only presence checks work while ADM is locked.
    assert not ctx.adm.verified
    file = worker(ctx, qtbot, lambda: snapshot.save(snap))
    assert 'AUTH_KEY' not in file.read_text()


def test_eastcompeace_probe_through_gui(studio, qtbot):
    ctx, window = studio('eastcompeace', adm=False)
    card = page(window, 'Card')
    start = len(worker(ctx, qtbot, ctx.session().apdu_log))
    card._probe()
    qtbot.waitUntil(lambda: not ctx._jobs)
    entries = worker(ctx, qtbot, ctx.session().apdu_log)[start:]
    assert all(entry.command[2:4] == 'A4' for entry in entries)
    assert 'No known proprietary candidates' in card.probe_result.text()
