"""Diagnostics use temporary files and cached synthetic reader names only."""
import json
import logging
import sys

import pytest
from PySide6.QtCore import qWarning, qCritical
from PySide6.QtWidgets import QApplication, QFileDialog, QPushButton

from netlabs_sim_studio import diagnostics
from netlabs_sim_studio.api import ReaderInfo
from netlabs_sim_studio.engine.fake import FakeCardService
from netlabs_sim_studio.gui.app import MainWindow
from netlabs_sim_studio.gui.context import Context


KEY = '0123456789abcdeffedcba9876543210'


@pytest.fixture
def monitor(qapp):
    previous = sys.excepthook
    instance = diagnostics.Diagnostics(qapp)
    yield instance
    instance.close()
    assert sys.excepthook == previous


def test_rotating_log_redacts_messages_exceptions_and_secret_flags(monitor):
    log = logging.getLogger('netlabs_sim_studio.test')
    log.info('Public SELECT status 9000; %s', KEY)
    log.info('Bytes %s', ' '.join(KEY[i:i + 2] for i in range(0, len(KEY), 2)))
    log.info('PIN=1234 PUK:87654321 ADM="ABCD1234"')
    log.info('flagged opaque material', extra={'secret': True})
    log.info('Object: %s', {'secret': True, 'value': 'object material'})
    log.info('Mapping: %(value)s', {'secret': True, 'value': 'mapping material'})
    log.info('Structured: %s', {'pin': '5678', 'status': 'public'})
    try:
        raise ValueError('OPc=' + KEY)
    except ValueError:
        log.exception('Failure')
    text = (monitor.log_folder / 'studio.log').read_text()
    for secret in (KEY, '1234', '87654321', 'ABCD1234', 'flagged opaque material', 'object material', 'mapping material', '5678'):
        assert secret not in text
    assert 'Public SELECT status 9000' in text and 'ValueError' in text and 'public' in text
    assert monitor.handler.maxBytes == 1024 * 1024 and monitor.handler.backupCount == 3
    # Force real rotation through the handler, without a multi-megabyte fixture.
    monitor.handler.maxBytes = 250
    for _ in range(20):
        log.info('rotation %s %s', 'x' * 100, KEY)
    assert {p.name for p in monitor.log_folder.iterdir()} == {
        'studio.log', 'studio.log.1', 'studio.log.2', 'studio.log.3'}
    assert all(KEY not in p.read_text() for p in monitor.log_folder.iterdir())


def test_tab_exception_reaches_hook_log_and_copy_dialog(monitor, qtbot, monkeypatch):
    ctx = Context(FakeCardService())
    window = MainWindow(ctx)
    qtbot.addWidget(window)
    page = window.pages[-1]
    button = QPushButton('Raise test exception', page)

    def fail():
        raise RuntimeError('Synthetic tab failure PIN=2468; ' + KEY)

    button.clicked.connect(fail)
    # pytest-qt normally replaces sys.excepthook to fail the test. Exercise the
    # real Qt slot dispatch while the application owns its installed crash hook.
    with qtbot.captureExceptions() as captured:
        monkeypatch.setattr(sys, 'excepthook', monitor._hook)
        button.click()
        qtbot.waitUntil(lambda: monitor.dialog is not None)
    assert captured == []
    details = monitor.dialog.detailedText()
    assert 'RuntimeError' in details and 'Synthetic tab failure' in details
    assert KEY not in details and '2468' not in details
    assert 'raise RuntimeError' not in details  # no source lines or locals
    assert 'Synthetic tab failure' in (monitor.log_folder / 'studio.log').read_text()
    copy = next(b for b in monitor.dialog.buttons() if b.text() == 'Copy details')
    copy.click()
    assert QApplication.clipboard().text() == details
    opened = []
    monkeypatch.setattr(diagnostics.QDesktopServices, 'openUrl', lambda url: opened.append(url.toLocalFile()))
    # Action buttons may close a QMessageBox; reopen via the queued crash signal.
    monitor.crashed.emit(details)
    qtbot.waitUntil(lambda: monitor.dialog is not None)
    next(b for b in monitor.dialog.buttons() if b.text() == 'Open log folder').click()
    assert opened == [str(monitor.log_folder)]
    window.close()


def test_qt_messages_are_redacted(monitor, qtbot):
    qWarning('Synthetic warning OPc=' + KEY)
    qCritical('Synthetic Qt failure PIN=1234')
    qtbot.waitUntil(lambda: monitor.dialog is not None)
    assert 'Synthetic Qt failure' in monitor.dialog.detailedText()
    assert '1234' not in monitor.dialog.detailedText()
    text = (monitor.log_folder / 'studio.log').read_text()
    assert KEY not in text and '1234' not in text and 'Synthetic warning' in text


def test_export_uses_only_versions_cached_readers_and_redacted_log_tail(monitor, tmp_path, monkeypatch, qtbot):
    ctx = Context(FakeCardService())
    window = MainWindow(ctx)
    qtbot.addWidget(window)
    ctx.readers = [ReaderInfo(0, 'Synthetic cached reader', False)]
    monkeypatch.setattr(ctx.service, 'list_readers', lambda: pytest.fail('Export must not query hardware'))
    # Simulate an old, unfiltered log: export applies redaction again.
    with (monitor.log_folder / 'studio.log').open('a') as stream:
        stream.write('old OPC=' + KEY + '\n')
        stream.write('public marker\n' * 210)
        stream.write('PIN=9876 ' + KEY + '\n')
    target = tmp_path / 'report.json'
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *a: (str(target), 'JSON (*.json)'))
    help_menu = window.menuBar().actions()[0].menu()
    assert help_menu.title() == 'Help'
    help_menu.actions()[0].trigger()
    report = json.loads(target.read_text())
    assert report['readers'] == ['Synthetic cached reader']
    assert {'Python', 'Qt', 'netlabs-sim-studio', 'pySim'} <= report['versions'].keys()
    assert report['os'] and 'public marker' in report['log_tail']
    assert len(report['log_tail'].splitlines()) == 200
    assert KEY not in target.read_text() and '9876' not in target.read_text()
    window.close()


def test_logging_setup_is_idempotent(monitor):
    assert diagnostics.configure_logging() is monitor.handler
    assert sum(getattr(h, '_studio_diagnostics', False) for h in logging.getLogger().handlers) == 1


def test_flagged_exception_hides_arbitrary_text(monitor, qtbot):
    error = ValueError('opaque secret')
    error.secret = True
    monitor._exception(type(error), error, None)
    qtbot.waitUntil(lambda: monitor.dialog is not None)
    assert 'opaque secret' not in monitor.dialog.detailedText()
    assert 'opaque secret' not in (monitor.log_folder / 'studio.log').read_text()


def test_theme_updates_skip_unrelated_settings_and_apply_new_theme(qtbot, monkeypatch):
    ctx = Context(FakeCardService())
    ctx.settings()['theme'] = 'light'
    window = MainWindow(ctx)
    qtbot.addWidget(window)
    calls = []
    original = window.setStyleSheet
    monkeypatch.setattr(window, 'setStyleSheet', lambda text: (calls.append(text), original(text))[-1])
    try:
        ctx.settings()['vault_auto_lock_minutes'] = 7
        ctx.save_settings()
        assert calls == []
        ctx.settings()['theme'] = 'dark'
        ctx.save_settings()
        assert len(calls) == 1 and '#14171A' in window.styleSheet()
        window._theme()
        assert len(calls) == 1
    finally:
        window.close()
