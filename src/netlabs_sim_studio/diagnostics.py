"""Local, redacted diagnostics. Never query a card or open application secrets."""
from __future__ import annotations

from collections import deque
from importlib import metadata
import json
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
import platform
import re
import sys
import traceback

from PySide6.QtCore import QObject, Qt, QUrl, Signal, qInstallMessageHandler, qVersion
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QMessageBox

from netlabs_sim_studio import paths
from netlabs_sim_studio.api import APP_NAME


_HEX = re.compile(r'(?<![\da-f])(?:[\da-f]{2}[\s:-]?){16,}(?![\da-f])', re.I)
_CREDENTIAL = re.compile(
    r'''\b(k|ki|op|opc|adm\d*|pin\d*|puk\d*|kic|kid|kik|ck|ik|password|passphrase)\b'''
    r'''(["']?\s*[:=]\s*)(?:b)?(?:"[^"\n]*"|'[^'\n]*'|[^\s,;}\]\n]+)''', re.I,
)
_SECRET_KEYS = {'k', 'ki', 'op', 'opc', 'adm', 'adm1', 'pin', 'pin1', 'pin2',
                'puk', 'puk1', 'puk2', 'kic', 'kid', 'kik', 'ck', 'ik', 'password', 'passphrase'}


def redact(value: str) -> str:
    """Hide long hex (including byte-separated hex) and labelled credentials."""
    return _HEX.sub('**', _CREDENTIAL.sub(lambda m: m[1] + m[2] + '**', value))


def _safe(value):
    if isinstance(value, dict):
        if value.get('secret') or value.get('sensitive'):
            return '**'
        return {key: '**' if str(key).lower() in _SECRET_KEYS else _safe(item)
                for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return type(value)(_safe(item) for item in value)
    if getattr(value, 'secret', False) or getattr(value, 'sensitive', False):
        return '**'
    return redact(value) if isinstance(value, str) else value


def exception_details(exc_type, exc, tb) -> str:
    """Keep frame locations, without source lines or locals which may hold keys."""
    frames = ['Traceback (most recent call last):'] if tb else []
    frames.extend(f'  File "{frame.filename}", line {frame.lineno}, in {frame.name}'
                  for frame in traceback.extract_tb(tb))
    message = '**' if getattr(exc, 'secret', False) or getattr(exc, 'sensitive', False) else str(exc)
    frames.append(f'{exc_type.__name__}: {message}')
    return redact('\n'.join(frames))


class RedactionFilter(logging.Filter):
    """Redact before disk I/O; use ``extra={'secret': True}`` for any secret record."""
    def filter(self, record: logging.LogRecord) -> bool:
        if getattr(record, 'secret', False) or getattr(record, 'sensitive', False):
            record.msg, record.args = '**', ()
            record.exc_info, record.exc_text, record.stack_info = None, None, None
        else:
            record.msg, record.args = _safe(record.msg), _safe(record.args)
            if record.exc_info:
                record.exc_text = exception_details(*record.exc_info)
                record.exc_info = None
            if record.exc_text:
                record.exc_text = redact(record.exc_text)
            # logging.stack_info includes source lines; frame locations above suffice.
            if record.stack_info:
                record.stack_info = '<stack omitted>'
            try:
                message = record.getMessage()
            except (TypeError, ValueError):
                # Sanitising a numeric/mapping placeholder can change its type.
                message = f'{record.msg} {record.args}'
            record.msg, record.args = redact(message), ()
        return True


class _Formatter(logging.Formatter):
    def format(self, record):
        return redact(super().format(record))


def configure_logging() -> RotatingFileHandler:
    """Attach one 1 MiB log with three backups in the current data directory."""
    logfile = paths.sub('logs') / 'studio.log'
    root = logging.getLogger()
    for handler in list(root.handlers):
        if getattr(handler, '_studio_diagnostics', False):
            if Path(handler.baseFilename) == logfile:
                return handler
            root.removeHandler(handler)
            handler.close()
    handler = RotatingFileHandler(logfile, maxBytes=1024 * 1024, backupCount=3, encoding='utf-8')
    handler._studio_diagnostics = True
    handler.addFilter(RedactionFilter())
    handler.setFormatter(_Formatter('%(asctime)s %(levelname)s %(name)s: %(message)s'))
    root.addHandler(handler)
    logging.getLogger('netlabs_sim_studio').setLevel(logging.INFO)
    return handler


def export_diagnostics(destination: str | Path, readers=()) -> Path:
    """Export versions, OS, cached reader names and a bounded, redacted log tail."""
    versions = {'Python': platform.python_version(), 'Qt': qVersion()}
    for package in ('netlabs-sim-studio', 'PySide6', 'pySim', 'pyscard', 'cryptography', 'pycryptodomex'):
        try:
            versions[package] = metadata.version(package)
        except metadata.PackageNotFoundError:
            versions[package] = 'not installed as a distribution'
    from netlabs_sim_studio import __version__
    versions['netlabs-sim-studio'] = __version__
    log = paths.sub('logs') / 'studio.log'
    try:
        # Binary lines are bounded by the rotating file size; no other data files are read.
        with log.open(encoding='utf-8', errors='replace') as stream:
            tail = redact(''.join(deque(stream, maxlen=200)))[-64 * 1024:]
    except FileNotFoundError:
        tail = 'No log has been created yet.'
    report = {'application': APP_NAME, 'versions': versions, 'os': platform.platform(),
              'readers': [reader.name for reader in readers], 'log_tail': tail}
    target = Path(destination)
    target.write_text(json.dumps(_safe(report), indent=2, ensure_ascii=False), encoding='utf-8')
    return target


class Diagnostics(QObject):
    """Forward Python/Qt failures to disk and a non-blocking dialog on the GUI thread."""
    crashed = Signal(str)

    def __init__(self, app: QApplication):
        super().__init__(app)
        self.handler = configure_logging()
        self.log_folder = Path(self.handler.baseFilename).parent
        self.dialog = None
        self.crashed.connect(self._show_crash, Qt.ConnectionType.QueuedConnection)
        self._previous_hook = sys.excepthook
        self._hook = self._exception
        sys.excepthook = self._hook
        self._previous_qt = qInstallMessageHandler(self._qt_message)
        self._closed = False

    def _exception(self, exc_type, exc, tb):
        details = exception_details(exc_type, exc, tb)
        logging.getLogger(__name__).error('%s', details)
        self.crashed.emit(details)

    def _qt_message(self, kind, context, message):
        level = {'QtDebugMsg': logging.DEBUG, 'QtInfoMsg': logging.INFO,
                 'QtWarningMsg': logging.WARNING, 'QtCriticalMsg': logging.ERROR,
                 'QtFatalMsg': logging.CRITICAL}.get(kind.name, logging.WARNING)
        details = redact(f'Qt {kind.name}: {message}')
        logging.getLogger(__name__).log(level, '%s', details)
        if level >= logging.ERROR:
            self.crashed.emit(details)

    def _show_crash(self, details):
        if self._closed:
            return
        # A burst of failures must not create an unlimited stack of dialogs.
        if self.dialog is not None:
            self.dialog.setDetailedText(details)
            self.dialog.raise_()
            return
        box = QMessageBox(QMessageBox.Icon.Critical, 'SIM Studio error',
                          'An unexpected error occurred. Details were saved to the diagnostic log.',
                          QMessageBox.StandardButton.Close, QApplication.activeWindow())
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setDetailedText(details)
        copy = box.addButton('Copy details', QMessageBox.ButtonRole.ActionRole)
        folder = box.addButton('Open log folder', QMessageBox.ButtonRole.ActionRole)
        # Use the current details, including updates from subsequent errors.
        copy.clicked.connect(lambda: QApplication.clipboard().setText(box.detailedText()))
        folder.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.log_folder))))
        box.finished.connect(self._dismissed)
        self.dialog = box
        box.open()

    def _dismissed(self, *_):
        if self.dialog is not None:
            self.dialog.deleteLater()
            self.dialog = None

    def close(self):
        """Restore process hooks when the app stops (also useful for embedded callers)."""
        if self._closed:
            return
        self._closed = True
        if sys.excepthook == self._hook:
            sys.excepthook = self._previous_hook
        qInstallMessageHandler(self._previous_qt)
        if self.dialog is not None:
            self.dialog.close()
        logging.getLogger().removeHandler(self.handler)
        self.handler.close()
