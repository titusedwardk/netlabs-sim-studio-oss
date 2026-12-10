"""Ops pages wired through the real host, encrypted vault and offline core builder."""
import json

import pytest
from PySide6.QtWidgets import QLineEdit

from netlabs_sim_studio.api import CardSecrets
from netlabs_sim_studio import paths
from netlabs_sim_studio.gui.tabs import core_tab
from .test_integrated_workflows import page, K, OPC


def test_vault_enable_unlock_save_fill_and_disable_keeps_file(studio, qtbot, monkeypatch):
    ctx, window = studio()
    vault_page = page(window, 'Vault')
    auth = page(window, 'Authentication')
    notices = []
    ctx.notice.connect(lambda text, _: notices.append(text))
    monkeypatch.setattr(vault_page, '_passphrase', lambda *a, **kw: 'synthetic integration passphrase')
    assert not ctx.vault().enabled and not auth.fill.isEnabled()
    vault_page.toggle.setChecked(True)
    qtbot.waitUntil(lambda: not ctx._jobs)
    assert ctx.vault().unlocked
    vault_page._lock()
    assert not ctx.vault().unlocked and not auth.fill.isEnabled()
    vault_page._unlock()
    qtbot.waitUntil(lambda: not ctx._jobs)
    assert auth.fill.isEnabled()
    iccid = ctx.snapshot().iccid
    ctx.vault().put(CardSecrets(iccid, imsi='001010000000017', note='Synthetic fixture'))
    auth.k.setText(K)
    auth.operator.setText(OPC)
    auth.save.click()
    assert ctx.vault().get(iccid).note == 'Synthetic fixture'
    assert vault_page.table.rowCount() == 1
    assert vault_page.table.item(0, 2).text() == '**'
    auth.k.clear()
    auth.operator.clear()
    auth.fill.click()
    assert auth.k.text() == K and auth.operator.text() == OPC
    assert auth.k.echoMode() == auth.operator.echoMode() == QLineEdit.EchoMode.Password
    assert auth.algorithm.currentData() == 'milenage' and auth.opc_radio.isChecked()
    file = ctx.vault().path
    assert file.parent == paths.data_dir()
    encrypted = file.read_bytes()  # Only the synthetic store in pytest's tmp_path.
    assert K.encode() not in encrypted and OPC.encode() not in encrypted
    vault_page.toggle.setChecked(False)
    qtbot.waitUntil(lambda: not ctx._jobs)
    assert not ctx.vault().enabled and not ctx.vault().unlocked
    assert file.exists() and file.read_bytes() == encrypted
    assert not auth.fill.isEnabled() and not auth.save.isEnabled()
    assert not ctx.settings()['vault_enabled']
    assert not json.loads(paths.settings_file().read_text())['vault_enabled']
    assert K not in str(notices) and OPC not in str(notices)


@pytest.mark.parametrize('pyhss', [False, True])
def test_core_offline_preview_real_builders_and_masking(studio, qtbot, monkeypatch, pyhss):
    ctx, window = studio()
    core = page(window, 'Core network')
    def forbidden(*a, **kw):
        pytest.fail('Offline core preview must not read or write the network.')
    monkeypatch.setattr(core_tab, 'read_existing', forbidden)
    monkeypatch.setattr(core_tab, 'push', forbidden)
    monkeypatch.setattr('netlabs_sim_studio.corenet.push.subprocess.run', forbidden)
    core.pyhss.setChecked(pyhss)
    assert core.edits['imsi'].text() == '001010000000017'
    assert core.edits['msisdn'].text() == '256700000017'
    assert core.edits['mcc'].text() == '001' and core.edits['mnc'].text() == '01'
    core.edits['k'].setText(K)
    core.edits['opc'].setText(OPC)
    expected = []
    real_preview = core_tab.preview
    def preview(*a, **kw):
        result = real_preview(*a, **kw)
        expected.append(result)
        return result
    monkeypatch.setattr(core_tab, 'preview', preview)
    assert core.dry_run.isChecked()
    core._preview()
    qtbot.waitUntil(lambda: not ctx._jobs)
    assert len(expected) == 1 and not expected[0].existing_known
    output = core.output.toPlainText()
    assert 'Offline dry run' in output and 'nothing was sent' in output
    assert expected[0].command_text in output and expected[0].stdin in output
    assert '001010000000017' in output and '**' in output
    assert K not in output and OPC not in output
    assert core._preview_for is None and not core.push_button.isEnabled()
