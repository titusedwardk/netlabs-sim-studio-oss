"""Vault power and header shortcuts with only an encrypted temporary test store."""
import json

import pytest
from PySide6.QtCore import QAbstractAnimation, Qt
from PySide6.QtGui import QAccessible
from PySide6.QtWidgets import QInputDialog, QLineEdit, QMessageBox

from netlabs_sim_studio import paths
from netlabs_sim_studio.gui.theme import NavigationDelegate
from .test_integrated_workflows import page

PASSPHRASE = 'synthetic unrelated words for testing'


def answers(monkeypatch, values):
    responses = iter(values)
    prompts = []

    def get_text(parent, title, label, echo):
        prompts.append((title, label, echo))
        return next(responses)

    monkeypatch.setattr(QInputDialog, 'getText', get_text)
    return prompts


def wait_for_vault(ctx, qtbot):
    qtbot.waitUntil(lambda: not ctx._jobs, timeout=5000)


def test_first_enable_from_keyboard_confirms_and_shows_strength_hint(studio, qtbot, monkeypatch):
    ctx, window = studio(adm=False)
    vault = page(window, 'Vault')
    window.navigation.setCurrentRow(window.pages.index(vault))
    prompts = answers(monkeypatch, [(PASSPHRASE, True), (PASSPHRASE, True)])
    assert vault.status.text() == 'Off'
    assert not ctx.vault().path.exists()
    assert vault.toggle.width() >= 100 and vault.toggle.height() >= 48
    accessible = QAccessible.queryAccessibleInterface(vault.toggle)
    assert accessible.text(QAccessible.Text.Name) == 'Credential vault'
    assert accessible.state().checkable and not accessible.state().checked
    vault.toggle.setFocus()
    assert vault.toggle.hasFocus()
    qtbot.keyClick(vault.toggle, Qt.Key.Key_Space)
    wait_for_vault(ctx, qtbot)
    assert ctx.vault().enabled and ctx.vault().unlocked
    assert accessible.state().checked
    assert ctx.vault().path.exists() and vault.toggle.isChecked()
    assert len(prompts) == 2
    assert 'Strength hint' in prompts[0][1] and '4 unrelated words' in prompts[0][1]
    assert prompts[1][1] == 'Repeat passphrase'
    assert all(prompt[2] == QLineEdit.EchoMode.Password for prompt in prompts)
    assert vault.status.text() == 'On · unlocked (auto-locks in 5 min)'
    qtbot.waitUntil(lambda: vault.toggle.animation.state() == QAbstractAnimation.State.Stopped)
    assert vault.toggle.position == 1.0
    vault.minutes.setValue(0)
    wait_for_vault(ctx, qtbot)
    assert vault.status.text() == 'On · unlocked (auto-lock off)'
    vault.minutes.setValue(1)
    wait_for_vault(ctx, qtbot)
    assert vault.status.text() == 'On · unlocked (auto-locks in 1 min)'


@pytest.mark.parametrize('responses', [
    [('', False)],
    [('', True)],
    [(PASSPHRASE, True), ('', False)],
    [(PASSPHRASE, True), ('different synthetic passphrase', True)],
])
def test_cancel_or_mismatch_leaves_first_enable_off(studio, qtbot, monkeypatch, responses):
    ctx, window = studio(adm=False)
    vault = page(window, 'Vault')
    answers(monkeypatch, responses)
    vault.toggle.click()
    wait_for_vault(ctx, qtbot)
    assert not ctx.vault().enabled and not ctx.vault().unlocked
    assert not vault.toggle.isChecked() and vault.status.text() == 'Off'
    assert not ctx.vault().path.exists()


def test_off_keeps_ciphertext_and_reenable_uses_existing_passphrase(studio, qtbot, monkeypatch):
    ctx, window = studio(adm=False)
    vault = page(window, 'Vault')
    answers(monkeypatch, [(PASSPHRASE, True), (PASSPHRASE, True)])
    vault.toggle.click()
    wait_for_vault(ctx, qtbot)
    file = ctx.vault().path
    encrypted = file.read_bytes()  # Synthetic file under pytest's temporary app home.
    prompts = answers(monkeypatch, [])
    vault.toggle.click()
    wait_for_vault(ctx, qtbot)
    assert not prompts  # Ordinary OFF never prompts or deletes.
    assert not ctx.vault().enabled and not ctx.vault().unlocked
    assert file.read_bytes() == encrypted and vault.status.text() == 'Off'
    assert json.loads(paths.settings_file().read_text())['vault_enabled'] is False
    prompts = answers(monkeypatch, [('incorrect synthetic passphrase', True), (PASSPHRASE, True)])
    vault.toggle.click()
    wait_for_vault(ctx, qtbot)
    assert not ctx.vault().enabled and not vault.toggle.isChecked()
    assert file.read_bytes() == encrypted
    vault.toggle.click()
    wait_for_vault(ctx, qtbot)
    assert ctx.vault().unlocked and vault.toggle.isChecked()
    assert len(prompts) == 2
    assert all(prompt[1] == 'Existing vault passphrase' for prompt in prompts)
    assert file.read_bytes() == encrypted


@pytest.mark.parametrize('state', ['unlocked', 'locked', 'off'])
def test_delete_vault_file_requires_extra_confirmation(studio, qtbot, monkeypatch, state):
    ctx, window = studio(adm=False)
    vault = page(window, 'Vault')
    ctx.vault().set_enabled(True, PASSPHRASE)
    if state == 'locked':
        vault._lock()
    elif state == 'off':
        ctx.vault().set_enabled(False)
    encrypted = ctx.vault().path.read_bytes()
    assert vault.delete_file.isEnabled()
    questions = []
    responses = iter([QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Yes])

    def confirm(parent, title, text, buttons, default):
        questions.append((text, default))
        return next(responses)

    monkeypatch.setattr(QMessageBox, 'question', confirm)
    vault.delete_file.click()
    assert ctx.vault().path.read_bytes() == encrypted
    assert ctx.vault().enabled == (state != 'off')
    vault.delete_file.click()
    wait_for_vault(ctx, qtbot)
    assert len(questions) == 2 and 'permanently delete' in questions[0][0]
    assert questions[0][1] == QMessageBox.StandardButton.Cancel
    assert not ctx.vault().path.exists()
    assert not ctx.vault().enabled and not ctx.vault().unlocked
    assert not vault.toggle.isChecked() and not vault.delete_file.isEnabled()
    assert json.loads(paths.settings_file().read_text())['vault_enabled'] is False
    # A new vault after deletion must once again confirm a new passphrase.
    prompts = answers(monkeypatch, [(PASSPHRASE, True), (PASSPHRASE, True)])
    vault.toggle.click()
    wait_for_vault(ctx, qtbot)
    assert ctx.vault().unlocked and len(prompts) == 2


def test_header_chip_enables_unlocks_or_opens_vault(studio, qtbot, monkeypatch):
    ctx, window = studio(adm=False)
    vault = page(window, 'Vault')
    prompts = answers(monkeypatch, [
        (PASSPHRASE, True), (PASSPHRASE, True),  # First enable.
        ('', False), ('incorrect synthetic passphrase', True), (PASSPHRASE, True),  # Unlock.
        (PASSPHRASE, True),  # Re-enable retained file.
    ])
    assert window.vault.text() == 'Vault · off' and 'turn on' in window.vault.toolTip()
    qtbot.mouseClick(window.vault, Qt.MouseButton.LeftButton)
    wait_for_vault(ctx, qtbot)
    assert window.stack.currentWidget() is vault and ctx.vault().unlocked
    assert window.vault.text() == 'Vault · unlocked'
    assert 'open the Vault tab' in window.vault.toolTip()
    window.navigation.setCurrentRow(0)
    qtbot.mouseClick(window.vault, Qt.MouseButton.LeftButton)
    assert window.stack.currentWidget() is vault and len(prompts) == 2
    vault._lock()
    assert window.vault.text() == 'Vault · locked' and 'unlock' in window.vault.toolTip()
    assert vault.status.text() == 'On · locked' and vault.toggle.isChecked()
    for _ in range(2):  # Cancelled and incorrect unlock attempts keep the vault locked.
        qtbot.mouseClick(window.vault, Qt.MouseButton.LeftButton)
        wait_for_vault(ctx, qtbot)
        assert ctx.vault().enabled and not ctx.vault().unlocked
        assert window.vault.text() == 'Vault · locked'
    window.navigation.setCurrentRow(0)
    qtbot.mouseClick(window.vault, Qt.MouseButton.LeftButton)
    wait_for_vault(ctx, qtbot)
    assert window.stack.currentWidget() is vault and ctx.vault().unlocked
    vault.toggle.click()
    wait_for_vault(ctx, qtbot)
    qtbot.mouseClick(window.vault, Qt.MouseButton.LeftButton)
    wait_for_vault(ctx, qtbot)
    assert ctx.vault().unlocked and len(prompts) == 6
    assert prompts[-1][1] == 'Existing vault passphrase'


def test_idle_lock_updates_both_page_and_header_without_extending_timeout(studio, qtbot, monkeypatch):
    ctx, window = studio(adm=False)
    vault = page(window, 'Vault')
    ctx.vault().set_enabled(True, PASSPHRASE)
    delegate = ctx.vault().delegate
    last_used = delegate._last_used
    vault._poll()
    window._vault_chip(ctx.vault())
    assert delegate._last_used == last_used
    monkeypatch.setattr('netlabs_sim_studio.vault.time.monotonic', lambda: last_used + 301)
    qtbot.waitUntil(lambda: window.vault.text() == 'Vault · locked', timeout=2500)
    qtbot.waitUntil(lambda: vault.status.text() == 'On · locked', timeout=2500)
    assert ctx.vault().enabled and vault.toggle.isChecked()


@pytest.mark.parametrize('theme', ['dark', 'light'])
@pytest.mark.parametrize('banner', [False, True])
def test_sidebar_spacing_and_profile_fit_at_1440_by_900(studio, qtbot, theme, banner):
    ctx, window = studio('eastcompeace', theme, adm=False)
    if banner:
        ctx.emit('unrestricted-apdu', True)  # Only a banner; no APDU is sent.
    qtbot.waitUntil(lambda: not window.busy_panel.isVisible())
    window.centralWidget().layout().activate()
    navigation = window.navigation
    navigation.doItemsLayout()
    assert navigation.count() == 15 and NavigationDelegate.HEADER_TOP >= 10
    assert navigation.verticalScrollBar().maximum() == 0
    assert navigation.visualItemRect(navigation.item(14)).bottom() < navigation.viewport().height()
    # The edit field must hold the whole detected profile, including combo chrome.
    from PySide6.QtWidgets import QStyle, QStyleOptionComboBox
    option = QStyleOptionComboBox()
    window.profile.initStyleOption(option)
    field = window.profile.style().subControlRect(
        QStyle.ComplexControl.CC_ComboBox, option, QStyle.SubControl.SC_ComboBoxEditField, window.profile)
    assert window.profile.currentText() == 'Auto · eastcompeace'
    assert field.width() >= window.profile.fontMetrics().horizontalAdvance(window.profile.currentText()) + 4
