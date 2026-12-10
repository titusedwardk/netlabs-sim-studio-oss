"""Global ADM verification, review/apply and snapshot workflows."""
from __future__ import annotations

import importlib
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QRadioButton, QButtonGroup,
    QLineEdit, QCheckBox, QPushButton, QProgressBar, QTableWidget,
    QTableWidgetItem, QHeaderView, QPlainTextEdit, QMessageBox, QComboBox,
    QAbstractItemView, QTabWidget,
)
from netlabs_sim_studio.api import AdmFormat, AdmStatus, AdmFailed, AdmBlocked, ChangeSet
from .widgets import pretty, Callout, FormLayout as QFormLayout
from .theme import ASSETS, app_icon, logo_pixmap, palette, stylesheet


def _layout(dialog):
    dialog.setWindowIcon(app_icon())
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(24, 24, 24, 24)
    layout.setSpacing(12)
    return layout


def _heading(layout, title, subtitle=None):
    label = QLabel(title)
    label.setObjectName('title')
    layout.addWidget(label)
    if subtitle:
        help_text = QLabel(subtitle)
        help_text.setObjectName('subtitle')
        help_text.setWordWrap(True)
        layout.addWidget(help_text)


class AboutDialog(QDialog):
    """Product attribution and complete offline font licences."""
    def __init__(self, mode='system', parent=None):
        super().__init__(parent)
        from netlabs_sim_studio import __version__
        self.setPalette(palette(mode))
        self.setStyleSheet(stylesheet(mode))
        self.setWindowTitle('About netLabs!UG SIM Studio')
        self.resize(600, 620)
        layout = _layout(self)
        logo = QLabel()
        pixmap = logo_pixmap(mode, 260)
        pixmap.setDevicePixelRatio(2)
        logo.setPixmap(pixmap)
        logo.setAccessibleName('netLabs!UG')
        layout.addWidget(logo)
        _heading(layout, 'SIM Studio', f'Version {__version__} · netLabs!UG')
        description = QLabel('USIM / ISIM programming for the netLabs!UG private 5G network.\nPowered by the pySim project and its contributors.')
        description.setWordWrap(True)
        description.setProperty('role', 'help')
        layout.addWidget(description)
        licence_title = QLabel('Bundled fonts · SIL Open Font License 1.1')
        licence_title.setObjectName('section')
        layout.addWidget(licence_title)
        tabs = QTabWidget()
        for name, filename in (('Instrument Sans', 'Instrument-Sans-OFL.txt'), ('IBM Plex Mono', 'IBM-Plex-Mono-OFL.txt')):
            text = QPlainTextEdit()
            text.setReadOnly(True)
            path = ASSETS / 'fonts' / filename
            text.setPlainText(path.read_text() if path.is_file() else 'SIL Open Font License 1.1 · licence file unavailable in this installation.')
            tabs.addTab(text, name)
        layout.addWidget(tabs, 1)
        close = QPushButton('Close')
        close.setProperty('variant', 'primary')
        close.clicked.connect(self.accept)
        layout.addWidget(close, 0, Qt.AlignmentFlag.AlignRight)


class AdmDialog(QDialog):
    """One explicit VERIFY attempt per click, with low/unknown retry acknowledgement."""
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self._active = True
        self.session = ctx.session()
        self.inflight = False
        self.setWindowTitle('Verify administrator key · ADM1')
        self.resize(640, 540)
        layout = _layout(self)
        _heading(layout, 'Verify administrator key', 'Unlock protected card files with ADM1.')
        layout.addWidget(Callout('A wrong ADM consumes a limited attempt and can permanently block the card. Verify only a known key.', 'danger'))
        encoding = QLabel('WIRE ENCODING')
        encoding.setProperty('role', 'eyebrow')
        layout.addWidget(encoding)
        self.formats = QButtonGroup(self)
        self.radios = {}
        explanations = {
            AdmFormat.HEX: 'Hex — 16 hexadecimal digits encode exactly 8 bytes.',
            AdmFormat.ASCII: 'ASCII — send the characters as typed; pad to 8 bytes.',
            AdmFormat.ASCII_UPPER: 'ASCII upper-case — Eastcompeace cards need upper-case.',
        }
        for fmt, explanation in explanations.items():
            radio = QRadioButton(explanation)
            self.formats.addButton(radio)
            self.radios[fmt] = radio
            layout.addWidget(radio)
            radio.toggled.connect(self._preview)
        self.input = QLineEdit()
        self.input.setAccessibleName('ADM1')
        self.input.setEchoMode(QLineEdit.EchoMode.Password)
        self.input.setMaxLength(16)
        self.input.setProperty('hex', True)
        layout.addWidget(self.input)
        show = QCheckBox('Show ADM value')
        show.toggled.connect(lambda checked: self.input.setEchoMode(QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password))
        layout.addWidget(show)
        self.preview = QLabel('00 20 00 0A 08 ** ** ** ** ** ** ** **')
        self.preview.setProperty('hex', True)
        self.preview.setObjectName('muted')
        self.preview.setWordWrap(True)
        layout.addWidget(self.preview)
        self.remaining = QLabel()
        self.remaining.setObjectName('danger')
        layout.addWidget(self.remaining)
        self.gauge = QProgressBar()
        self.gauge.setRange(0, 10)
        layout.addWidget(self.gauge)
        self.confirm = QCheckBox('I understand: a wrong ADM can permanently block this card.')
        layout.addWidget(self.confirm)
        self.error = QLabel()
        self.error.setWordWrap(True)
        self.error.setObjectName('danger')
        layout.addWidget(self.error)
        self.fill = QPushButton('Fill from vault')
        self.fill.setEnabled(ctx.vault().unlocked and self.session is not None)
        self.fill.clicked.connect(self._fill)
        self.verify = QPushButton('Verify ADM once')
        self.verify.setObjectName('primary')
        self.verify.setProperty('variant', 'primary')
        self.verify.clicked.connect(self._verify)
        close = QPushButton('Close')
        close.setProperty('variant', 'ghost')
        close.clicked.connect(self.reject)
        layout.addStretch()
        actions = QHBoxLayout()
        actions.setSpacing(12)
        actions.addWidget(self.fill)
        actions.addStretch()
        actions.addWidget(close)
        actions.addWidget(self.verify)
        layout.addLayout(actions)
        self.input.textChanged.connect(self._preview)
        self.confirm.toggled.connect(self._update)
        self.status = getattr(ctx, 'adm', AdmStatus(False, None))
        if self.status.known_good_format:
            self.radios[self.status.known_good_format].setChecked(True)
        self._set_status(self.status)
        self._unsubscribe = ctx.subscribe('card', self._card)
        self.finished.connect(lambda _: self._cleanup())

    def _cleanup(self):
        self._active = False
        self._unsubscribe()
        self.input.clear()

    def _card(self, info):
        if self.ctx.session() is not self.session:
            self.reject()

    def selected_format(self) -> AdmFormat | None:
        """Return the explicitly selected wire encoding."""
        return next((fmt for fmt, radio in self.radios.items() if radio.isChecked()), None)

    def _valid(self):
        value = self.input.text()
        if self.selected_format() is None:
            return False
        try:
            if self.selected_format() == AdmFormat.HEX:
                return len(value) == 16 and len(bytes.fromhex(value)) == 8
            return 1 <= len(value.encode('ascii')) <= 8
        except ValueError:
            return False

    def _preview(self, *_):
        # Fixed masked APDU: never hand a typed secret to a preview task or log.
        if hasattr(self, 'input'):
            fmt = self.selected_format()
            self.preview.setText('00 20 00 0A 08 ** ** ** ** ** ** ** **' + (' · ready' if self._valid() else (' · choose a format' if fmt is None else ' · enter a valid ' + fmt.value + ' key')))
            self._update()

    def _set_status(self, status):
        self.status = status
        self.remaining.setText("Card doesn't report tries" if status.remaining is None else f'{status.remaining} ADM attempts remaining')
        self.gauge.setVisible(status.remaining is not None)
        self.gauge.setValue(status.remaining or 0)
        self.confirm.setVisible(status.remaining is None or status.remaining <= 3)
        self._update()

    def _update(self):
        if not hasattr(self, 'status'):
            return
        risky = self.status.remaining is None or self.status.remaining <= 3
        self.verify.setEnabled(bool(self.session) and not self.inflight and not self.status.blocked and self._valid() and (not risky or self.confirm.isChecked()))

    def _fill(self):
        try:
            secrets = self.ctx.vault().get(self.session.info.iccid or '')
            if secrets and secrets.adm1:
                if secrets.adm_format:
                    self.radios[secrets.adm_format].setChecked(True)
                self.input.setText(secrets.adm1)
            else:
                self.error.setText('No ADM is saved for this ICCID.')
        except Exception:
            self.error.setText('Unlock the vault before filling ADM.')

    def _verify(self):
        if not self.verify.isEnabled() or self.ctx.session() is not self.session:
            return
        adm, fmt, confirmed = self.input.text(), self.selected_format(), self.confirm.isChecked()
        if fmt is None:
            return
        self.inflight = True
        self.verify.setEnabled(False)
        self.error.clear()
        def done(status):
            self.inflight = False
            if self.ctx.session() is not self.session:
                return
            self.ctx.adm = status
            self.ctx.emit('adm', status)
            if self._active:
                self.input.clear()
                self._set_status(status)
                if status.verified:
                    self.accept()
        def failed(exc):
            self.inflight = False
            if self.ctx.session() is not self.session:
                return
            status = None
            if isinstance(exc, AdmFailed):
                status = AdmStatus(False, exc.remaining, exc.remaining == 0)
            elif isinstance(exc, AdmBlocked):
                status = AdmStatus(False, 0, True)
            if status:
                self.ctx.adm = status
                self.ctx.emit('adm', status)
            if self._active:
                self.input.clear()
                self.confirm.setChecked(False)
                if status:
                    self._set_status(status)
                    self.error.setText('ADM verification failed. Check the key and format before another attempt.')
                else:
                    self.error.setText('ADM verification was refused. Check the card state before another attempt.')
                    self._update()
        self.ctx.run(lambda: self.session.verify_adm(adm, fmt, confirmed=confirmed), done, failed, 'Verifying ADM once…')


class ReviewDialog(QDialog):
    """Masked review with item removal, final confirmation and verified write results."""
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self._active = True
        self.session = ctx.session()
        self.setWindowTitle('Review & Apply')
        self.resize(1000, 650)
        layout = _layout(self)
        _heading(layout, 'Review pending changes', 'Check each change before writing it to the connected card. Secret values stay masked.')
        self.callout = Callout('', 'info')
        self.banner = self.callout.text
        layout.addWidget(self.callout)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(['File / record', 'Description', 'Old → new', 'Result'])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().hide()
        self.table.itemSelectionChanged.connect(self._raw)
        layout.addWidget(self.table, 1)
        self.expand = QCheckBox('Expand raw hex for selected change')
        self.expand.toggled.connect(self._raw)
        layout.addWidget(self.expand)
        self.raw = QPlainTextEdit()
        self.raw.setReadOnly(True)
        self.raw.setProperty('hex', True)
        self.raw.setMaximumHeight(110)
        self.raw.hide()
        layout.addWidget(self.raw)
        self.result = QLabel()
        self.result.setWordWrap(True)
        layout.addWidget(self.result)
        row = QHBoxLayout()
        row.setSpacing(12)
        self.remove = QPushButton('Remove selected')
        self.remove.setProperty('variant', 'danger')
        self.remove.clicked.connect(self._remove)
        row.addWidget(self.remove)
        row.addStretch()
        self.apply = QPushButton('Apply changes…')
        self.apply.setObjectName('primary')
        self.apply.setProperty('variant', 'primary')
        self.apply.clicked.connect(self._confirm_apply)
        close = QPushButton('Close')
        close.setProperty('variant', 'ghost')
        close.clicked.connect(self.accept)
        row.addWidget(close)
        row.addWidget(self.apply)
        layout.addLayout(row)
        self.refresh()
        self._unsub = ctx.subscribe('card', lambda _: self.reject() if ctx.session() is not self.session else None)
        self.finished.connect(self._finished)

    def _finished(self, _):
        self._active = False
        self._unsub()

    def refresh(self):
        self.changes = list(self.ctx.pending.changes)
        self.banner.setText('\n'.join(self.ctx.pending.warnings) or 'A full pre-write snapshot is saved before the first write. Each change is read back and verified.')
        self.callout.setProperty('tone', 'warn' if self.ctx.pending.warnings else 'info')
        self.callout.style().unpolish(self.callout)
        self.callout.style().polish(self.callout)
        self.banner.style().unpolish(self.banner)
        self.banner.style().polish(self.banner)
        self.table.setRowCount(len(self.changes))
        for row, change in enumerate(self.changes):
            desc = 'Secret material (masked)' if change.secret else change.description
            delta = '** → **' if change.secret else f'{change.old_text or "Unknown"} → {change.new_text}'
            for column, text in enumerate([change.path + (f' · record {change.record}' if change.record else ''), desc, delta, 'Pending']):
                self.table.setItem(row, column, QTableWidgetItem(text))
        self.apply.setEnabled(bool(self.changes) and self.session is not None)

    def _raw(self, *_):
        self.raw.setVisible(self.expand.isChecked())
        row = self.table.currentRow()
        if 0 <= row < len(self.changes):
            change = self.changes[row]
            self.raw.setPlainText('** → **' if change.secret else f'{change.old_raw or "Unknown"}\n→ {change.new_raw}')
        else:
            self.raw.clear()

    def _remove(self):
        row = self.table.currentRow()
        if row >= 0:
            self.ctx.pending.changes.remove(self.changes[row])
            self.ctx.pending_changed.emit(len(self.ctx.pending.changes))
            self.refresh()
            self._raw()

    def _confirm_apply(self):
        if QMessageBox.question(self, 'Confirm card writes', f'Write {len(self.changes)} changes to ICCID {self.session.info.iccid}?\nThe engine will stop at the first failure.', QMessageBox.StandardButton.Apply | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel) == QMessageBox.StandardButton.Apply:
            self.apply_confirmed()

    def apply_confirmed(self):
        """Apply after the final explicit confirmation, preserving failed pending items."""
        if self.ctx.session() is not self.session or not self.changes or self.ctx.applying:
            return
        self.ctx.applying = True
        changes = ChangeSet('Reviewed changes', list(self.changes), list(self.ctx.pending.warnings))
        self.apply.setEnabled(False)
        self.remove.setEnabled(False)
        def done(result):
            self.ctx.applying = False
            if self.ctx.session() is not self.session:
                return
            for row, change in enumerate(self.changes):
                status = 'Verified ✓' if change in result.applied and result.verified else ('Applied; not verified' if change in result.applied else ('Failed' if change == result.failed else 'Not attempted'))
                if self._active:
                    self.table.item(row, 3).setText(status)
            self.ctx.pending.changes = [c for c in self.ctx.pending.changes if c not in result.applied]
            if not self.ctx.pending.changes:
                self.ctx.pending.warnings.clear()
            self.ctx.pending_changed.emit(len(self.ctx.pending.changes))
            error = ('Secret write failed; error details masked.' if result.failed and result.failed.secret else result.error) or ''
            if self._active:
                self.result.setText(f'{"Completed" if result.ok else "Stopped at first failure"}. {len(result.applied)} applied. {error}\nPre-write snapshot: {result.pre_snapshot_path or "Not created"}')
            self.ctx.emit('applied', result)
            self.ctx.read_all()
        def failed(exc):
            self.ctx.applying = False
            if self._active:
                self.result.setText('Apply was refused or interrupted. Refresh the card and check ADM before reviewing again.')
        self.ctx.run(lambda: self.session.apply(changes, confirmed=True), done, failed, 'Applying and verifying changes…')


class SnapshotsDialog(QDialog):
    """Browse ICCID snapshots, diff against another capture, and queue safe restore."""
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self._active = True
        self.session = ctx.session()
        self.setWindowTitle('Snapshots')
        self.resize(850, 550)
        layout = _layout(self)
        _heading(layout, 'Card snapshots', 'Compare saved reads for this ICCID. A restore queues non-secret changes for review.')
        self.first, self.second = QComboBox(), QComboBox()
        form = QFormLayout()
        form.setSpacing(12)
        form.addRow('Saved snapshot', self.first)
        form.addRow('Compare with', self.second)
        layout.addLayout(form)
        self.second.addItem('Current card', None)
        self.output = QPlainTextEdit()
        self.output.setReadOnly(True)
        layout.addWidget(self.output, 1)
        compare = QPushButton('Compare')
        compare.setProperty('variant', 'primary')
        compare.clicked.connect(self._diff)
        self.restore = QPushButton('Queue restore from first snapshot')
        self.restore.clicked.connect(self._restore)
        self.capture = QPushButton('Save current read as snapshot')
        self.capture.clicked.connect(self._capture)
        actions = QHBoxLayout()
        actions.setSpacing(12)
        actions.addWidget(self.capture)
        actions.addWidget(self.restore)
        actions.addStretch()
        actions.addWidget(compare)
        layout.addLayout(actions)
        self.restore.setEnabled(False)
        self.capture.setEnabled(ctx.snapshot() is not None)
        self._unsub = ctx.subscribe('card', lambda _: self.reject() if ctx.session() is not self.session else None)
        self.finished.connect(self._finished)
        if self.session:
            self._load_list()
        else:
            self.output.setPlainText('Connect and read a card to browse its snapshots.')

    def _finished(self, _):
        self._active = False
        self._unsub()

    def _module(self):
        return importlib.import_module('netlabs_sim_studio.engine.snapshot')

    def _load_list(self):
        def done(items):
            if not self._active or self.ctx.session() is not self.session:
                return
            self.first.clear()
            self.second.clear()
            self.second.addItem('Current card', None)
            for path in items:
                self.first.addItem(Path(path).name, str(path))
                self.second.addItem(Path(path).name, str(path))
            self.restore.setEnabled(bool(items))
            if not items:
                self.output.setPlainText('No saved snapshots for this ICCID. Save the current read to begin.')
        self.ctx.run(lambda: self._module().list_snapshots(self.session.info.iccid), done, busy_text='Listing snapshots…')

    def _diff(self):
        first, second, current = self.first.currentData(), self.second.currentData(), self.ctx.snapshot()
        if not first or (not second and current is None):
            return
        session = self.session
        self.ctx.run(lambda: self._module().diff(self._module().load(Path(first)), self._module().load(Path(second)) if second else session.read_all()), lambda diff: self.output.setPlainText(pretty(diff)) if self._active else None, busy_text='Comparing snapshots…')

    def _restore(self):
        path = self.first.currentData()
        if path and self.ctx.session() is self.session:
            self.ctx.run(lambda: self.session.restore_plan(self._module().load(Path(path))), lambda plan: self.ctx.queue(plan) if self.ctx.session() is self.session else None, busy_text='Preparing non-secret restore…')

    def _capture(self):
        snapshot = self.ctx.snapshot()
        if snapshot:
            self.ctx.run(lambda: self._module().save(snapshot), lambda _: self._load_list() if self._active else None, busy_text='Saving snapshot…')
