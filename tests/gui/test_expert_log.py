"""Readable timestamps and public traffic, with secret masking at both boundaries."""
from datetime import datetime
import re
from PySide6.QtWidgets import QApplication, QFileDialog

from netlabs_sim_studio.api import AdmFormat, ApduLogEntry
from netlabs_sim_studio.engine.fake import FakeCardService, TEST_K, TEST_OPC
from netlabs_sim_studio.engine.profiles.base import USIM
from netlabs_sim_studio.gui.context import Context
from netlabs_sim_studio.gui.tabs.expert_tab import create_page, masked_log


def test_log_format_keeps_public_apdus_and_masks_unredacted_credentials():
    stamp = datetime(2026, 11, 15, 12, 34, 56, 123000).timestamp()
    line = masked_log(ApduLogEntry(stamp, '00a40004023f00', '', '9000', 'Success'))
    assert line == '12:34:56.123  00 A4 00 04 02 3F 00 → 9000 · Success'
    public = masked_log(ApduLogEntry(stamp, '00b0000002', '0001', '9000', 'Success'))
    assert '00 B0 00 00 02 → 00 01' in public
    for ins in ('20', '24', '26', '28', '2c', '88', '82'):
        secret = masked_log(ApduLogEntry(stamp, '00' + ins + '0000083132333435363738', TEST_K,
                                         '9000', 'Success', False))
        assert '31 32' not in secret and '01 23' not in secret and '**' in secret


def test_expert_live_log_and_console_use_classified_engine_entries(qtbot):
    ctx = Context(FakeCardService({0: 'sysmo-sja2'}))
    page = create_page(ctx)
    qtbot.addWidget(page)
    try:
        ctx.connect_card(0)
        qtbot.waitUntil(lambda: ctx.snapshot() is not None and not ctx._jobs)
        page.command.setText('00 A4 00 04 02 3F 00')
        page._send()
        qtbot.waitUntil(lambda: '00 A4 00 04 02 3F 00 → 9000' in page.console.toPlainText())

        def read():
            session = ctx.session()
            session.verify_adm('12345678', AdmFormat.ASCII, confirmed=True)
            public = session.read_file(USIM + 'EF.SPN')
            session.read_file(USIM + 'EF.USIM_AUTH_KEY')
            return public.raw
        public = []
        ctx.run(read, public.append)
        qtbot.waitUntil(lambda: bool(public) and not ctx._jobs)
        spaced_public = ' '.join(public[0][i:i + 2].upper() for i in range(0, len(public[0]), 2))
        qtbot.waitUntil(lambda: spaced_public in page.log.toPlainText() and '**' in page.log.toPlainText())
        text = page.log.toPlainText()
        assert '31 32 33 34 35 36 37 38' not in text
        for key in (TEST_K, TEST_OPC):
            assert key not in text.replace(' ', '').lower()
        assert all(re.match(r'\d{2}:\d{2}:\d{2}\.\d{3}  ', line) for line in text.splitlines())
        assert '**' in text
        ctx.drop_card()
        assert not page.log.toPlainText()
    finally:
        ctx.shutdown()


def test_trace_burst_is_coalesced_and_export_flushes_pending_entries(qtbot, monkeypatch, tmp_path):
    ctx = Context(FakeCardService())
    page = create_page(ctx)
    qtbot.addWidget(page)
    renders = []
    original = page.log.setPlainText
    monkeypatch.setattr(page.log, 'setPlainText', lambda text: (renders.append(text), original(text))[-1])
    try:
        for index in range(100):
            page._entry((None, ApduLogEntry(index, '00B0000002', '0001', '9000', 'Success')))
        assert renders == [] and len(page.entries) == 100
        qtbot.waitUntil(lambda: bool(renders))
        assert len(renders) == 1 and len(page.log.toPlainText().splitlines()) == 100
        page._entry((None, ApduLogEntry(101, '00A40004023F00', '', '9000', 'Success')))
        page._copy_log()
        assert '00 A4 00 04 02 3F 00 → 9000' in QApplication.clipboard().text()
        page._entry((None, ApduLogEntry(102, '00A40004023F00', '', '6a82', 'File not found')))
        target = tmp_path / 'apdu-log.txt'
        monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *a: (str(target), 'Text (*.txt)'))
        page._export()
        assert len(target.read_text().splitlines()) == 102 and '6A82' in target.read_text()
        assert not page.log_timer.isActive()
    finally:
        ctx.shutdown()
