import pytest
from netlabs_sim_studio.api import AdmFormat, AdmStatus, Change, ChangeSet
from netlabs_sim_studio.gui.app import MainWindow
from netlabs_sim_studio.gui.context import Context
from netlabs_sim_studio.gui.dialogs import AdmDialog, ReviewDialog
from netlabs_sim_studio.gui.tabs import load_tabs
from netlabs_sim_studio.gui.widgets import safe_data
from doubles import FakeService


@pytest.fixture
def ctx(qtbot):
    context = Context(FakeService())
    yield context
    context.shutdown()


def connect(ctx, qtbot):
    ctx.connect_card(0)
    qtbot.waitUntil(lambda: ctx.snapshot() is not None)


def test_window_builds_and_all_tabs_build_without_card(ctx, qtbot):
    window = MainWindow(ctx)
    qtbot.addWidget(window)
    window.show()
    assert window.stack.count() == len(load_tabs()) >= 12
    for n, page in enumerate(window.pages):
        window.navigation.setCurrentRow(n)
        assert page is not None
    assert window.card_labels['IMSI'].text() == 'IMSI  —'


def test_all_tabs_build_with_card_and_reset(ctx, qtbot):
    connect(ctx, qtbot)
    window = MainWindow(ctx)
    qtbot.addWidget(window)
    window.show()
    for n in range(window.stack.count()):
        window.navigation.setCurrentRow(n)
        assert window.stack.currentWidget() is not None
    ctx.drop_card()
    assert all('—' in label.text() for label in window.card_labels.values())
    assert not ctx.pending


@pytest.mark.parametrize('remaining', [None, 3, 2, 0])
def test_adm_requires_confirmation_for_low_unknown(ctx, qtbot, remaining):
    connect(ctx, qtbot)
    ctx.adm = AdmStatus(False, remaining, remaining == 0)
    dialog = AdmDialog(ctx)
    qtbot.addWidget(dialog)
    dialog.radios[AdmFormat.ASCII].setChecked(True)
    dialog.input.setText('12345678')
    assert not dialog.verify.isEnabled()
    dialog.confirm.setChecked(True)
    assert dialog.verify.isEnabled() == (remaining != 0)
    assert '12345678' not in dialog.preview.text()


def test_adm_known_count_no_confirmation(ctx, qtbot):
    connect(ctx, qtbot)
    ctx.adm = AdmStatus(False, 10)
    dialog = AdmDialog(ctx)
    qtbot.addWidget(dialog)
    dialog.radios[AdmFormat.ASCII].setChecked(True)
    dialog.input.setText('12345678')
    assert dialog.verify.isEnabled()


def test_adm_failure_one_attempt_no_retry(ctx, qtbot):
    connect(ctx, qtbot)
    session = ctx.session()
    dialog = AdmDialog(ctx)
    qtbot.addWidget(dialog)
    dialog.radios[AdmFormat.ASCII].setChecked(True)
    dialog.input.setText('87654321')
    dialog.confirm.setChecked(True)
    dialog.verify.click()
    qtbot.waitUntil(lambda: 'failed' in dialog.error.text().lower())
    assert session.verify_calls == 1
    assert '2 ADM attempts remaining' == dialog.remaining.text()
    assert not dialog.confirm.isChecked()
    assert not dialog.verify.isEnabled()


def test_review_masks_every_secret_representation(ctx, qtbot):
    connect(ctx, qtbot)
    secret = 'abcddcba01234567'
    ctx.queue(ChangeSet('Keys', [Change('MF/DF.SYSTEM/EF.KEY', secret, secret, description=secret, old_text=secret, new_text=secret, secret=True)]))
    dialog = ReviewDialog(ctx)
    qtbot.addWidget(dialog)
    dialog.table.setCurrentCell(0, 0)
    dialog.expand.setChecked(True)
    shown = ' '.join(dialog.table.item(0, c).text() for c in range(4)) + dialog.raw.toPlainText()
    assert secret not in shown
    assert '**' in shown


def test_identity_capability_greyed_with_reason(ctx, qtbot):
    connect(ctx, qtbot)
    from netlabs_sim_studio.gui.tabs.identity_tab import create_page
    page = create_page(ctx)
    qtbot.addWidget(page)
    assert not page.fields['iccid'].isEnabled()
    assert page.fields['imsi'].isEnabled()
    assert 'does not support' in page.fields['iccid'].toolTip()
    ctx.drop_card()
    assert not page.fields['imsi'].isEnabled()


def test_review_apply_verified(ctx, qtbot):
    connect(ctx, qtbot)
    ctx.queue(ChangeSet('Identity', [Change('MF/ADF.USIM/EF.IMSI', '0011', description='Synthetic identity')]))
    dialog = ReviewDialog(ctx)
    qtbot.addWidget(dialog)
    dialog.apply_confirmed()
    qtbot.waitUntil(lambda: 'Completed' in dialog.result.text())
    assert not ctx.pending
    assert 'Verified' in dialog.table.item(0, 3).text()
    assert 'fake-snapshot' in dialog.result.text()


def test_safe_data_recursively_masks():
    assert safe_data({'nested': {'ki': 'secret', 'opc': 'secret', 'IMSI': '00101'}}) == {'nested': {'ki': '**', 'opc': '**', 'IMSI': '00101'}}


def test_removal_closes_adm_dialog(ctx, qtbot):
    connect(ctx, qtbot)
    dialog = AdmDialog(ctx)
    qtbot.addWidget(dialog)
    dialog.show()
    ctx.drop_card()
    assert not dialog.isVisible()


def test_adm_new_card_requires_explicit_format(ctx, qtbot):
    connect(ctx, qtbot)
    dialog = AdmDialog(ctx)
    qtbot.addWidget(dialog)
    dialog.input.setText('12345678')
    dialog.confirm.setChecked(True)
    assert dialog.selected_format() is None
    assert not dialog.verify.isEnabled()
    ctx.adm = AdmStatus(False, None, known_good_format=AdmFormat.ASCII_UPPER)
    remembered = AdmDialog(ctx)
    qtbot.addWidget(remembered)
    assert remembered.selected_format() == AdmFormat.ASCII_UPPER


def test_pin_page_connection_hint_uses_card_state(ctx, qtbot):
    from netlabs_sim_studio.gui.tabs.pins_tab import create_page
    page = create_page(ctx)
    qtbot.addWidget(page)
    assert not page.connection_hint.isHidden()
    connect(ctx, qtbot)
    assert page.connection_hint.isHidden()
    assert not page.status.isHidden()
    ctx.drop_card()
    assert not page.connection_hint.isHidden()
