"""Step-through batch UI. Writes always go through the host's review queue."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QFileDialog, QHBoxLayout, QLabel, QMessageBox, QPushButton,
                               QPlainTextEdit, QVBoxLayout, QWidget, QFrame, QTableWidget, QTableWidgetItem, QHeaderView, QStyledItemDelegate)

from netlabs_sim_studio.api import AppContext, ApplyResult, StudioError
from netlabs_sim_studio.batch import BatchRun, read_csv, resolve_secrets
from netlabs_sim_studio.corenet import Subscriber, build_open5gs
from netlabs_sim_studio.corenet.push import preview, push, read_existing
from netlabs_sim_studio.corenet.targets import load_targets
from ..widgets import Page, Chip

TITLE = "Batch"
ORDER = 90


class _MonoDelegate(QStyledItemDelegate):
    def __init__(self, parent):
        super().__init__(parent)
        from PySide6.QtWidgets import QLineEdit
        self.sample = QLineEdit(parent)
        self.sample.setProperty('hex', True)
        self.sample.hide()

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        if index.column() in {0, 1, 3, 4}:
            self.sample.ensurePolished()
            option.font = self.sample.font()


class BatchPage(Page):
    """Keep card identity, plan review, verified result and core push separate steps."""

    def __init__(self, ctx: AppContext) -> None:
        super().__init__(ctx, 'Batch programming', 'Program one ICCID-matched card at a time. Every plan goes through review, apply and read-back verification.', card_required=False)
        self.batch: BatchRun | None = None
        self._last_row = None
        self._push_inflight = False
        self.body.setSpacing(12)
        layout = self.panel('Batch progress')
        self.heading = QLabel("Load a batch CSV to begin")
        self.heading.setObjectName('section')
        layout.addWidget(self.heading)
        stats = QHBoxLayout()
        self.stats = {}
        for name, chip in [('Done', 'ok'), ('Failed', 'danger'), ('Pending', 'info'), ('Skipped', 'neutral')]:
            column = QVBoxLayout()
            value = Chip('0', chip)
            value.setProperty('role', 'stat-value')
            value.setProperty('chip', chip)
            column.addWidget(value)
            label = QLabel(name)
            label.setProperty('role', 'stat-label')
            label.setObjectName('muted')
            column.addWidget(label)
            stats.addLayout(column, 1)
            self.stats[name] = value
        layout.addLayout(stats)
        self.detail = QLabel("Load CSV, insert the matching card, then prepare and review its plan.")
        self.detail.setWordWrap(True)
        self.detail.setMinimumHeight(58)
        self.detail.setProperty('role', 'mono')
        layout.addWidget(self.detail)
        actions = QHBoxLayout()
        actions.setSpacing(12)
        self.buttons = {}
        for label, name, callback in (("Load CSV", "batchLoad", self._load), ("Prepare current card", "batchPrepare", self._prepare),
                                      ("Verify ADM…", "batchAdm", self._adm), ("Skip row", "batchSkip", self._skip),
                                      ("Export results", "batchExport", self._export)):
            button = QPushButton(label)
            button.setObjectName(name)
            button.setProperty('variant', 'secondary')
            button.clicked.connect(callback)
            actions.addWidget(button)
            self.buttons[name] = button
        layout.addLayout(actions)
        csv = self.panel('CSV cards')
        self.table = QTableWidget(0, 6)
        self.table.setObjectName('batchCards')
        self.table.setHorizontalHeaderLabels(['ICCID', 'IMSI', 'SPN', 'PLMN', 'Credentials', 'Status'])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self.table.setItemDelegate(_MonoDelegate(self.table))
        self.table.setAlternatingRowColors(True)
        self.table.setMinimumHeight(140)
        self.table.setMaximumHeight(220)
        csv.addWidget(self.table)
        help_text = QLabel('CSV needs ICCID plus the fields to change: IMSI, MSISDN, SPN, MCC or MNC. Credentials can use vault_ref; an ADM value requires adm_format (hex, ascii or ascii-upper). Credential values stay masked here.')
        help_text.setWordWrap(True)
        help_text.setObjectName('muted')
        help_text.setProperty('role', 'help')
        csv.addWidget(help_text)
        core = QHBoxLayout()
        core.setSpacing(16)
        self.target = QComboBox()
        self.target.setObjectName("batchTarget")
        self.targets = {}
        try:
            self.targets = {name: target for name, target in load_targets().items() if target.kind == "open5gs"}
        except StudioError as exc:
            ctx.notify(str(exc), "error")
        self.target.addItems(list(self.targets))
        core.addWidget(QLabel('Core target'))
        core.addWidget(self.target, 1)
        core.addStretch()
        self.push_button = QPushButton("Push last verified card…")
        self.push_button.setObjectName("batchPush")
        self.push_button.setProperty('variant', 'danger')
        self.push_button.setEnabled(False)
        self.push_button.clicked.connect(self._push)
        core.addWidget(self.push_button)
        deploy = self.panel('Deploy verified cards · optional')
        deploy.addLayout(core)
        self.log = QPlainTextEdit()
        self.log.setObjectName("batchResults")
        self.log.setProperty('hex', True)
        self.log.setReadOnly(True)
        self.log.setMinimumHeight(100)
        self.log.setMaximumHeight(160)
        self.log.setPlaceholderText('Verified, failed and skipped results appear after processing. Export results to keep a CSV record.')
        self.panel('Results').addWidget(self.log)
        for frame in self.findChildren(QFrame, 'panel'):
            frame.layout().setContentsMargins(20, 20, 20, 20)
            frame.layout().setSpacing(12)
        unsubscribe = ctx.subscribe("applied", self._applied)
        self.destroyed.connect(lambda *_, unsubscribe=unsubscribe: unsubscribe())
        for event in ("card", "snapshot"):
            unsubscribe = ctx.subscribe(event, lambda *_: self._refresh())
            self.destroyed.connect(lambda *_, unsubscribe=unsubscribe: unsubscribe())
        self._refresh()

    def _error(self, error: BaseException) -> None:
        self.ctx.notify(str(error), "error")

    def _load(self) -> None:
        if self.batch and self.batch.pending is not None:
            self.ctx.notify("Apply the queued plan before loading another batch.", "warn")
            return
        if self.batch and self.batch.current is not None:
            if QMessageBox.question(self, "Replace batch", "Replace this unfinished batch? Export results first if needed.") != QMessageBox.StandardButton.Yes:
                return
        path, _ = QFileDialog.getOpenFileName(self, "Load batch", "", "Batch CSV (*.csv)")
        if not path:
            return
        try:
            self.batch = BatchRun(read_csv(path))
            self._last_row = None
            self.log.clear()
            self._refresh()
        except (StudioError, OSError) as exc:
            self._error(exc)

    def _refresh(self) -> None:
        self.push_button.setEnabled(self._last_row is not None and not self._push_inflight)
        row = self.batch.current if self.batch else None
        matching = row is not None and self.ctx.snapshot() is not None and self.ctx.snapshot().iccid == row.iccid
        self.buttons['batchPrepare'].setEnabled(bool(matching and self.batch.pending is None))
        self.buttons['batchAdm'].setEnabled(bool(matching))
        self.buttons['batchSkip'].setEnabled(bool(row and self.batch.pending is None))
        self.buttons['batchExport'].setEnabled(self.batch is not None)
        self._render_progress()
        if not self.batch:
            self.heading.setText('Load a batch CSV to begin')
            self.detail.setText('Each inserted ICCID must match. Review and apply each plan in the main window.')
            return
        row = self.batch.current
        if row is None:
            self.heading.setText(f"Batch complete • {len(self.batch.rows)} cards")
            self.detail.setText("Export the result CSV to retain the verified and skipped card list.")
        else:
            self.heading.setText(f"Card {self.batch.index + 1} of {len(self.batch.rows)}")
            snapshot = self.ctx.snapshot()
            inserted = snapshot.iccid if snapshot else "no card read"
            status = "Waiting for review and verified apply" if self.batch.pending else "Ready to prepare" if inserted == row.iccid else "Insert the matching card and read it"
            self.detail.setText(f"Expected ICCID {row.iccid}\nCurrent: {inserted}\n{status}")

    def _render_progress(self) -> None:
        results = {result.iccid: result for result in self.batch.results} if self.batch else {}
        done = sum(result.status == 'verified' for result in results.values())
        failed = sum(result.status.startswith('failed') or result.status == 'unverified' for result in results.values())
        skipped = sum(result.status == 'skipped' for result in results.values())
        pending = len(self.batch.rows) - len(results) if self.batch else 0
        for name, value in [('Done', done), ('Failed', failed), ('Pending', pending), ('Skipped', skipped)]:
            self.stats[name].setText(str(value))
        primary = 'batchLoad' if not self.batch else 'batchExport' if self.batch.current is None else 'batchPrepare' if self.batch.pending is None else None
        for name, button in self.buttons.items():
            button.setProperty('variant', 'primary' if name == primary else 'ghost' if name == 'batchSkip' else 'secondary')
            button.setProperty('primary', name == primary)
            button.style().unpolish(button)
            button.style().polish(button)
        self.table.setRowCount(0)
        if not self.batch:
            return
        for index, row in enumerate(self.batch.rows):
            result = results.get(row.iccid)
            status = result.status if result else 'Awaiting apply' if index == self.batch.index and self.batch.pending else 'Current card' if index == self.batch.index else 'Pending'
            self.table.insertRow(index)
            values = [row.iccid, row.imsi or '', row.spn or '', f'{row.mcc} / {row.mnc}' if row.mcc else '', '**' if row.ki or row.opc or row.adm1 else 'Vault' if row.vault_ref else '', status]
            for col, value in enumerate(values):
                self.table.setItem(index, col, QTableWidgetItem(value if col != 5 else ''))
            chip = Chip(status)
            chip.setTextFormat(Qt.TextFormat.PlainText)
            chip.setProperty('chip', 'ok' if status == 'verified' else 'danger' if status.startswith('failed') or status == 'unverified' else 'info' if index == self.batch.index else 'neutral')
            chip.setToolTip(status)
            cell = QWidget()
            cell_layout = QHBoxLayout(cell)
            cell_layout.setContentsMargins(4, 2, 4, 2)
            cell_layout.addWidget(chip)
            cell_layout.addStretch()
            self.table.setCellWidget(index, 5, cell)
        self.table.resizeRowsToContents()
        if self.batch.current:
            self.table.scrollToItem(self.table.item(self.batch.index, 0))

    def _prepare(self) -> None:
        snapshot = self.ctx.snapshot()
        session = self.ctx.session()
        if not self.batch or snapshot is None or session is None or session.info.iccid != snapshot.iccid:
            self.ctx.notify("Load a batch, insert the matching card, and read it first.", "warn")
            return
        try:
            plan = self.batch.prepare(snapshot, self.ctx.vault())
            try:
                self.ctx.queue(plan)
            except BaseException:
                self.batch.pending = None
                raise
            self.ctx.notify("Batch plan queued. Review and apply it in the main window.")
            self._refresh()
        except (StudioError, ImportError) as exc:
            self._error(exc)

    def _adm(self) -> None:
        session = self.ctx.session()
        row = self.batch.current if self.batch else None
        if session is None or row is None or session.info.iccid != row.iccid:
            self.ctx.notify("Insert the current batch card before verifying ADM.", "warn")
            return
        try:
            secrets = resolve_secrets(row, self.ctx.vault())
        except StudioError as exc:
            self._error(exc)
            return
        if not secrets.adm1 or not secrets.adm_format:
            self.ctx.request_adm()
            return
        # A CSV or vault value is used only after a user click, a retry query,
        # and this explicit confirmation. Never attempt it on insertion.
        def status_ready(status):
            if status.blocked or status.remaining == 0:
                self.ctx.notify("ADM is blocked on this card.", "error")
                return
            if status.verified:
                self.ctx.notify("ADM is already verified for this card.")
                return
            remaining = "unknown" if status.remaining is None else str(status.remaining)
            message = (f"Verify ADM once for ICCID {row.iccid}?\nFormat: {secrets.adm_format.value}\n"
                       f"Remaining attempts: {remaining}\nNo automatic retry will be made.")
            if QMessageBox.warning(self, "Confirm batch ADM", message,
                                   QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                                   QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Yes:
                return
            if self.ctx.session() is not session or session.info.iccid != row.iccid:
                self.ctx.notify("The card changed before ADM verification.", "error")
                return
            self.ctx.run(lambda: session.verify_adm(secrets.adm1, secrets.adm_format, confirmed=True),
                         on_done=lambda _: self.ctx.notify("ADM verified."), on_error=self._error,
                         busy_text="Verifying ADM once…")
        self.ctx.run(session.adm_status, on_done=status_ready, on_error=self._error, busy_text="Checking ADM attempts…")

    def _applied(self, result: ApplyResult) -> None:
        if not self.batch:
            return
        row = self.batch.current
        session = self.ctx.session()
        iccid = session.info.iccid if session else None
        if self.batch.applied(result, iccid):
            self._last_row = row
            self.log.appendPlainText(f"{row.iccid}: verified")
        elif self.batch.pending is not None and not result.ok:
            self.ctx.notify("The card was not fully verified. The batch has not advanced; inspect the failed plan.", "warn")
        self._refresh()

    def _skip(self) -> None:
        if self.batch:
            try:
                self.batch.skip()
                self._refresh()
            except StudioError as exc:
                self._error(exc)

    def _export(self) -> None:
        if not self.batch:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export batch results", "batch-results.csv", "CSV (*.csv)")
        if path:
            try:
                self.batch.export_results(path)
                self.ctx.notify("Result CSV exported without secrets.")
            except OSError as exc:
                self._error(exc)

    def _push(self) -> None:
        row = self._last_row
        target = self.targets.get(self.target.currentText())
        if row is None or target is None or not self.batch or self._push_inflight:
            return
        result_row = next(item for item in self.batch.results if item.iccid == row.iccid)
        try:
            secrets = resolve_secrets(row, self.ctx.vault())
            imsi = result_row.imsi or (secrets.imsi if not row.mcc else None)
            if not imsi or not secrets.ki or not secrets.opc:
                raise StudioError("A core push needs IMSI, K and OPc in the CSV or vault reference.")
            if secrets.algorithm and secrets.algorithm.casefold() != "milenage":
                raise StudioError("This core provisioning template expects Milenage. Review the card algorithm before pushing.")
            subscriber = Subscriber(imsi, secrets.ki, secrets.opc, msisdn=row.msisdn or "",
                                    mcc=row.mcc or "001", mnc=row.mnc or "01")
        except StudioError as exc:
            self._error(exc)
            return
        self._push_inflight = True
        self._refresh()
        def done(outcome):
            self._push_inflight = False
            result_row.core_status = outcome.outcome
            self.log.appendPlainText(f"{row.iccid}: core {outcome.outcome}")
            if self._last_row is row:
                self._last_row = None
            self._refresh()
        def error(exc):
            self._push_inflight = False
            result_row.core_status = "failed; inspect before retry"
            self._error(exc)
            self._refresh()
        document = build_open5gs(subscriber)
        def preview_ready(current):
            changes = preview(target, document, existing=current, existing_known=True).differences
            changes_text = "\n".join(f"{item.path}: {item.old} → {item.new}" for item in changes) or "No managed fields change."
            message = (f"Push verified card {row.iccid}, IMSI {subscriber.imsi}, to {target.name}?\n\n"
                       f"{changes_text}\n\nThis writes to the live core.")
            if QMessageBox.warning(self, "Confirm batch core push", message,
                                   QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                                   QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Yes:
                self._push_inflight = False
                self._refresh()
                return
            self.ctx.run(lambda: push(target, document, confirmed=True, expected_existing=current),
                         on_done=done, on_error=error, busy_text=f"Pushing verified card to {target.name}…")
        self.ctx.run(lambda: read_existing(target, document), on_done=preview_ready, on_error=error,
                     busy_text=f"Previewing {target.name}…")


def create_page(ctx: AppContext) -> QWidget:
    """Create the batch tab without reading a card or starting a batch."""
    return BatchPage(ctx)
