"""Page redesign regressions using only in-memory cards and temporary app data."""
from dataclasses import replace

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QLineEdit, QPushButton, QTreeWidgetItem, QWidget

from netlabs_sim_studio.api import CardSecrets, FileValue, PinRef, PinStatus
from netlabs_sim_studio.batch import BatchResult, BatchRow, BatchRun
from netlabs_sim_studio.engine.fake import FakeCardService
from netlabs_sim_studio.gui.context import Context
from netlabs_sim_studio.gui.tabs import batch_tab, core_tab, expert_tab, fiveg_tab, isim_tab, pins_tab, settings_tab, vault_tab


@pytest.fixture
def connected(qtbot):
    ctx = Context(FakeCardService())
    ctx.connect_card(1)
    qtbot.waitUntil(lambda: ctx.snapshot() is not None and not ctx._jobs)
    yield ctx
    ctx.shutdown()


def button(page, text):
    return next(b for b in page.findChildren(QPushButton) if b.text() == text)


def test_impu_add_edit_remove_and_queue(connected, qtbot):
    page = isim_tab.create_page(connected)
    qtbot.addWidget(page)
    page.impus.setPlainText('sip:first@ims.example.org\n\nsip:second@ims.example.org')
    page.impus.setCurrentRow(0)
    button(page, 'Remove selected').click()
    button(page, 'Add identity').click()
    page.impus.currentItem().setText(' sip:third@ims.example.org ')
    calls = []
    page.plan = lambda *args, **kwargs: calls.append(kwargs)
    page._queue()
    assert calls == [{'impus': ['sip:second@ims.example.org', 'sip:third@ims.example.org']}]
    page.impus.clear()
    page._queue()
    assert calls[-1] == {}  # Empty still means unchanged, never clear the card file.


def test_pin_cards_dispatch_to_their_own_reference_and_clear(connected, qtbot, monkeypatch):
    page = pins_tab.create_page(connected)
    qtbot.addWidget(page)
    seen = []
    monkeypatch.setattr(connected.session(), 'pin_status', lambda ref: (seen.append(ref) or PinStatus(ref, True, False, 3, 10)))
    page.cards[PinRef.PIN1]['old'].setText('1234')
    page.cards[PinRef.PIN2]['old'].setText('5678')
    # Each card's actual button must use that card's reference, not the last selection.
    for ref in (PinRef.PIN2, PinRef.UPIN):
        card = page.cards[ref]
        button(card['status'].parentWidget(), 'Refresh status').click()
        qtbot.waitUntil(lambda: not connected._jobs)
        assert seen[-1] == ref
        assert [label.text() for label in card['tries']] == ['3', '10']
    assert page.cards[PinRef.PIN1]['old'].text() == '1234'
    connected.drop_card()
    assert all(not card['old'].text() and not card['new'].text() for card in page.cards.values())
    assert all(number.text() == '—' for card in page.cards.values() for number in card['tries'])


def test_suci_empty_state_and_explicit_reveal(connected, qtbot):
    page = fiveg_tab.create_page(connected)
    qtbot.addWidget(page)
    page.private.setText('22' * 32)  # Synthetic only; never generated or exported here.
    assert page.private.echoMode() == QLineEdit.EchoMode.Password
    page.show_private.setChecked(True)
    assert page.private.echoMode() == QLineEdit.EchoMode.Normal
    page._card(replace(connected.session().info, has_df_5gs=False))
    assert page.controls.isHidden() and not page.empty_card.isHidden()
    assert 'null-scheme SUCI' in page.empty.text() and 'sysmoISIM-SJA5' in page.empty.text()
    connected.drop_card()
    assert not page.private.text() and not page.show_private.isChecked()


def test_expert_tabs_mask_secret_files_and_clear_on_disconnect(connected, qtbot, monkeypatch):
    page = expert_tab.create_page(connected)
    qtbot.addWidget(page)
    qtbot.waitUntil(lambda: not connected._jobs)
    path = 'MF/EF.SYNTHETIC'
    item = QTreeWidgetItem(['EF.SYNTHETIC'])
    item.setData(0, Qt.ItemDataRole.UserRole, path)
    page.tree.addTopLevelItem(item)
    monkeypatch.setattr(connected.session(), 'read_file', lambda _: FileValue(path, raw='aabb', decoded={'value': 'public'}, access={'read': 'ALW'}))
    page.tree.setCurrentItem(item)
    qtbot.waitUntil(lambda: page.raw.toPlainText() == 'aabb')
    assert 'ALW' in page.access.toPlainText()
    button(page, 'Raw hex').click()
    assert page.file_tabs.currentWidget() is page.raw
    button(page, 'Access').click()
    assert page.file_tabs.currentWidget() is page.access
    monkeypatch.setattr(connected.session(), 'read_file', lambda _: FileValue(path, raw='synthetic-secret', decoded={'value': 'synthetic-secret'}, secret=True))
    page._select()
    qtbot.waitUntil(lambda: page.raw.toPlainText() == '**')
    assert 'synthetic-secret' not in page.file.toPlainText()
    page._set_unrestricted(True)
    assert page.mode_banner.property('tone') == 'danger'
    assert 'unlocked' in page.mode_title.text()
    connected.drop_card()
    assert all(not editor.toPlainText() for editor in (page.raw, page.file, page.access))
    assert not page.unrestricted and 'locked' in page.mode_title.text()


def test_vault_countdown_does_not_extend_idle_deadline(connected, qtbot, monkeypatch):
    connected.vault().set_enabled(True, 'synthetic four unrelated words')
    connected.vault().put(CardSecrets(connected.snapshot().iccid, ki='11' * 16, opc='22' * 16))
    page = vault_tab.create_page(connected)
    qtbot.addWidget(page)
    delegate = connected.vault().delegate
    timestamp = delegate._last_used
    monkeypatch.setattr(vault_tab.time, 'monotonic', lambda: timestamp + 61)
    monkeypatch.setattr(delegate, 'list', lambda: pytest.fail('Countdown must not list credentials'))
    monkeypatch.setattr(delegate, 'get', lambda *_: pytest.fail('Countdown must not read credentials'))
    page._poll()
    assert delegate._last_used == timestamp
    assert page.countdown.text() == 'Auto-lock in 03:59'
    assert page.table.item(0, 2).text() == page.table.item(0, 3).text() == '**'
    assert page.buttons['deleteEntry'].property('variant') == 'danger'


def test_core_diff_is_masked_and_invalidated_with_preview(connected, qtbot, monkeypatch):
    page = core_tab.create_page(connected)
    qtbot.addWidget(page)
    page.edits['k'].setText('11' * 16)
    page.edits['opc'].setText('22' * 16)
    monkeypatch.setattr(core_tab, 'read_existing', lambda *_: pytest.fail('Offline preview must not contact core'))
    page._preview()
    qtbot.waitUntil(lambda: not connected._jobs)
    assert page.diff_layout.count() > 0
    shown = page.output.toPlainText() + ' '.join(label.text() for label in page.diff_rows.findChildren(QLabel))
    assert '11' * 16 not in shown and '22' * 16 not in shown
    assert not page.push_button.isEnabled()
    page.edits['msisdn'].setText('100002')
    assert not page.output.toPlainText() and page.diff_layout.count() == 0
    assert page.diff_scroll.isHidden() and not page.push_button.isEnabled()


def test_batch_table_masks_credentials_and_primary_tracks_step(connected, qtbot):
    page = batch_tab.create_page(connected)
    qtbot.addWidget(page)
    assert page.buttons['batchLoad'].property('variant') == 'primary'
    iccid = connected.snapshot().iccid
    page.batch = BatchRun([BatchRow(iccid, ki='11' * 16, opc='22' * 16, adm1='SYNTHADM'), BatchRow('8988211000000000099')])
    page._refresh()
    shown = ' '.join(page.table.item(r, c).text() for r in range(2) for c in range(6))
    assert '11' * 16 not in shown and '22' * 16 not in shown and 'SYNTHADM' not in shown
    assert page.table.item(0, 4).text() == '**'
    assert page.heading.text() == 'Card 1 of 2'
    assert page.buttons['batchPrepare'].property('variant') == 'primary'
    assert page.stats['Pending'].text() == '2'
    page.batch.results = [BatchResult(iccid, '', 'verified'), BatchResult('8988211000000000099', '', 'skipped')]
    page.batch.index = 2
    page._refresh()
    assert page.stats['Done'].text() == '1' and page.stats['Skipped'].text() == '1'
    assert page.stats['Pending'].text() == '0'
    assert page.buttons['batchExport'].property('variant') == 'primary'
    assert sum(b.property('variant') == 'primary' for b in page.buttons.values()) == 1


def test_settings_uses_host_about_when_available(connected, qtbot):
    host = QWidget()
    qtbot.addWidget(host)
    calls = []
    host.show_about = lambda: calls.append('about')
    page = settings_tab.create_page(connected)
    page.setParent(host)
    qtbot.waitUntil(lambda: page.about_button is not None)
    page.about_button.click()
    assert calls == ['about']
