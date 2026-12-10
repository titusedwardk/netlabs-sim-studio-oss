"""Subscriber preview and explicit live-core provisioning."""
from __future__ import annotations

import json
from dataclasses import asdict
from typing import Any

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QHBoxLayout, QLabel,
                               QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QSpinBox, QVBoxLayout, QWidget, QFrame, QScrollArea)

from netlabs_sim_studio.api import AppContext, Snapshot, StudioError
from netlabs_sim_studio.corenet import Subscriber, build_oai_uicc, build_open5gs, build_pyhss
from netlabs_sim_studio.corenet.push import preview, push, read_existing
from netlabs_sim_studio.corenet.targets import Target, load_targets
from ..presentation import decode_public_file
from ..widgets import Page, Chip, FormLayout as QFormLayout

TITLE = "Core network"
ORDER = 85


def _decoded(snapshot: Snapshot, suffix: str, key: str) -> str:
    for path, value in snapshot.files.items():
        if path.endswith(suffix):
            if value.error or value.secret:
                continue
            try:
                decoded = decode_public_file(value)
            except (ValueError, KeyError, TypeError):
                continue
            if isinstance(decoded, int):
                return str(decoded)
            if isinstance(decoded, str):
                return decoded
            if isinstance(decoded, dict):
                result = decoded.get(key, "")
                return str(result) if isinstance(result, (str, int)) else ""
            if isinstance(decoded, list):
                for item in decoded:
                    if isinstance(item, dict) and (item.get(key) or item.get('number')):
                        return str(item.get(key) or item['number'])
    return ""


class CorePage(Page):
    """Use AppContext for card/vault reads and asynchronous network operations."""

    def __init__(self, ctx: AppContext) -> None:
        super().__init__(ctx, 'Core network', 'Build a subscriber from this card and preview it offline. A live preview and target confirmation are required before pushing.', card_required=False)
        self._preview_for: tuple[Target, Subscriber] | None = None
        self._existing: dict[str, Any] | None = None
        self._vault_fields: set[str] = set()
        self.body.setSpacing(12)
        columns = QHBoxLayout()
        columns.setSpacing(12)
        self.body.addLayout(columns)
        subscriber_panel = self.panel('Subscriber')
        target_panel = self.panel('Target & options')
        columns.addWidget(subscriber_panel.parentWidget(), 1)
        columns.addWidget(target_panel.parentWidget(), 1)
        form = QFormLayout()
        network_form = QFormLayout()
        for layout in (form, network_form):
            layout.setFormAlignment(Qt.AlignmentFlag.AlignTop)
            layout.setSpacing(12)
        subscriber_panel.addLayout(form)
        target_panel.addLayout(network_form)
        self.edits: dict[str, QLineEdit] = {}
        for name, label, default in (("imsi", "IMSI", ""), ("msisdn", "MSISDN", ""), ("k", "K", ""),
                                      ("opc", "OPc", ""), ("dnn", "Data DNN", "internet"),
                                      ("sd", "Slice SD (hex)", "000001"), ("mcc", "IMS MCC", "001"), ("mnc", "IMS MNC", "01")):
            edit = QLineEdit(default)
            edit.setObjectName(f"core_{name}")
            edit.setAccessibleName(label)
            edit.setMaximumWidth(560)
            edit.setProperty('hex', name in {'imsi', 'msisdn', 'k', 'opc', 'sd'})
            if name in {"k", "opc"}:
                edit.setEchoMode(QLineEdit.EchoMode.Password)
                edit.textEdited.connect(lambda _text, name=name: self._manual_keys(name))
            self.edits[name] = edit
            if name not in {'sd', 'mcc', 'mnc'}:
                (form if name in {'imsi', 'msisdn', 'k', 'opc'} else network_form).addRow(label, edit)
        self.sst = QSpinBox()
        self.sst.setObjectName("core_sst")
        self.sst.setRange(1, 255)
        self.sst.setValue(1)
        self.sst.setMaximumWidth(100)
        plmn = QHBoxLayout()
        plmn.addWidget(self.edits['mcc'], 1)
        plmn.addWidget(QLabel('/'))
        plmn.addWidget(self.edits['mnc'], 1)
        network_form.addRow('IMS MCC / MNC', plmn)
        slice_row = QHBoxLayout()
        slice_row.addWidget(self.sst)
        slice_row.addWidget(QLabel('SD'))
        slice_row.addWidget(self.edits['sd'], 1)
        network_form.addRow('Slice SST / SD', slice_row)
        self.ims = QCheckBox("Include IMS session")
        self.ims.setChecked(True)
        self.pyhss = QCheckBox("Provision IMS in PyHSS")
        self.pyhss.setObjectName("core_pyhss")
        self.pyhss.toggled.connect(self._targets_changed)
        self.target = QComboBox()
        self.target.setObjectName("core_target")
        network_form.insertRow(0, 'Core target', self.target)
        target_panel.addWidget(self.ims)
        target_panel.addWidget(self.pyhss)
        self.dry_run = QCheckBox("Offline dry run · no network connection")
        self.dry_run.setChecked(True)
        self.dry_run.setToolTip("Shows the masked command and proposed subscriber. Turn off to read the live subscriber before pushing.")
        self.dry_run.toggled.connect(self._preview_mode)
        subscriber_panel.addWidget(self.dry_run)
        hint = QLabel('K and OPc stay masked. An unlocked vault can fill credentials for this card.')
        hint.setWordWrap(True)
        hint.setObjectName('muted')
        hint.setProperty('role', 'help')
        subscriber_panel.addWidget(hint)
        self.targets: dict[str, Target] = {}
        self.output = QPlainTextEdit()
        self.output.setObjectName("corePreview")
        self.output.setProperty('hex', True)
        self.output.setReadOnly(True)
        self.output.setPlaceholderText("Preview to inspect the command and masked changes before pushing.")
        self.output.setMinimumHeight(160)
        self.output.setMaximumHeight(240)
        preview_panel = self.panel('Preview · credentials masked')
        preview_panel.addWidget(self.output)
        self.diff_scroll = QScrollArea()
        self.diff_scroll.setWidgetResizable(True)
        self.diff_scroll.setMaximumHeight(160)
        self.diff_scroll.setMinimumHeight(80)
        self.diff_rows = QWidget()
        self.diff_rows.setObjectName('page')
        self.diff_layout = QVBoxLayout(self.diff_rows)
        self.diff_layout.setContentsMargins(0, 0, 0, 0)
        self.diff_layout.setSpacing(8)
        self.diff_scroll.setWidget(self.diff_rows)
        self.diff_scroll.hide()
        preview_panel.addWidget(self.diff_scroll)
        secondary_actions = QHBoxLayout()
        secondary_actions.setSpacing(12)
        subscriber_panel.addLayout(secondary_actions)
        controls = QHBoxLayout()
        controls.setSpacing(16)
        for label, name, callback in (("Fill from card", "coreFill", self._prefill),
                                      ("Preview", "corePreviewButton", self._preview), ("Push…", "corePush", self._push),
                                      ("Copy OAI uicc block", "coreCopyOai", self._copy_oai)):
            button = QPushButton(label)
            button.setObjectName(name)
            button.setProperty('variant', 'primary' if name == 'corePreviewButton' else 'danger' if name == 'corePush' else 'secondary')
            if name == 'corePreviewButton':
                button.setProperty('primary', True)
                controls.addStretch()
            if name == 'corePush':
                self.push_button = button
                button.setEnabled(False)
            button.clicked.connect(callback)
            if name in {'coreFill', 'coreCopyOai'}:
                secondary_actions.addWidget(button)
            else:
                controls.addWidget(button)
        target_panel.addLayout(controls)
        warning = self.panel('Live core changes')
        warning.parentWidget().setProperty('tone', 'warn')
        label = QLabel('Push writes to the selected live core. Review a live preview and confirm the target before continuing. Existing subscribers are updated; live SQN is preserved.')
        label.setProperty('role', 'help')
        label.setWordWrap(True)
        warning.addWidget(label)
        self.body.insertWidget(1, warning.parentWidget())
        for frame in self.findChildren(QFrame, 'panel'):
            frame.layout().setContentsMargins(20, 20, 20, 20)
            frame.layout().setSpacing(12)
        for edit in self.edits.values():
            edit.textChanged.connect(self._invalidate_preview)
        self.target.currentIndexChanged.connect(self._invalidate_preview)
        self.sst.valueChanged.connect(self._invalidate_preview)
        self.ims.toggled.connect(self._invalidate_preview)
        try:
            self.targets = load_targets()
        except StudioError as exc:
            ctx.notify(str(exc), "error")
        self._targets_changed()
        for event in ("snapshot", "card", "vault"):
            unsubscribe = ctx.subscribe(event, lambda *_: self._prefill())
            self.destroyed.connect(lambda *_, unsubscribe=unsubscribe: unsubscribe())
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self._vault_poll)
        self.timer.start()
        self._prefill()

    def _preview_mode(self, offline: bool) -> None:
        self._invalidate_preview()

    def _invalidate_preview(self, *_: Any) -> None:
        self._preview_for = None
        self._existing = None
        self.push_button.setEnabled(False)
        self.output.clear()
        while self.diff_layout.count():
            item = self.diff_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.diff_scroll.hide()

    def _manual_keys(self, name: str) -> None:
        self._vault_fields.discard(name)

    def _vault_poll(self) -> None:
        if self._vault_fields and not self.ctx.vault().unlocked:
            for name in self._vault_fields:
                self.edits[name].clear()
            self._vault_fields.clear()
            self._preview_for = None
            self._existing = None

    def _targets_changed(self, *_: Any) -> None:
        self.target.clear()
        kind = "pyhss" if self.pyhss.isChecked() else "open5gs"
        self.ims.setEnabled(kind == "open5gs")
        self.edits["dnn"].setEnabled(kind == "open5gs")
        if kind == "pyhss":
            self.edits["dnn"].setText("internet")
        for name, target in self.targets.items():
            if target.kind == kind:
                self.target.addItem(name)
        self._preview_for = None
        self._existing = None

    def _prefill(self) -> None:
        self._invalidate_preview()
        snapshot = self.ctx.snapshot()
        for name in ("imsi", "msisdn", "k", "opc"):
            self.edits[name].clear()
        self._vault_fields.clear()
        if snapshot is None:
            return
        imsi = _decoded(snapshot, "EF.IMSI", "imsi")
        self.edits["imsi"].setText(imsi)
        if len(imsi) >= 5:
            mnc_length = _decoded(snapshot, "EF.AD", "mnc_len") or _decoded(snapshot, "EF.AD", "mnc_length")
            self.edits["mcc"].setText(imsi[:3])
            self.edits["mnc"].setText(imsi[3:6] if mnc_length == "3" else imsi[3:5])
        self.edits["msisdn"].setText(_decoded(snapshot, "EF.MSISDN", "msisdn").lstrip("+"))
        vault = self.ctx.vault()
        if vault.enabled and vault.unlocked:
            try:
                entry = vault.get(snapshot.iccid)
                if entry:
                    self.edits["k"].setText(entry.ki or "")
                    self.edits["opc"].setText(entry.opc or "")
                    self._vault_fields.update({"k", "opc"})
                    if not self.edits["imsi"].text():
                        self.edits["imsi"].setText(entry.imsi or "")
            except StudioError as exc:
                self.ctx.notify(str(exc), "warn")

    def _inputs(self) -> tuple[Target, Subscriber, dict[str, Any]]:
        target = self.targets.get(self.target.currentText())
        if target is None:
            raise StudioError("Select a configured core target first.")
        values = {name: edit.text().strip() for name, edit in self.edits.items()}
        subscriber = Subscriber(**values, sst=self.sst.value(), ims=self.ims.isChecked())
        document = build_pyhss(subscriber) if target.kind == "pyhss" else build_open5gs(subscriber)
        return target, subscriber, document

    def _error(self, error: BaseException) -> None:
        self.ctx.notify(str(error), "error")

    def _preview(self) -> None:
        try:
            target, subscriber, document = self._inputs()
        except StudioError as exc:
            self._error(exc)
            return
        def work():
            current = None if offline else read_existing(target, document)
            return current, preview(target, document, existing=current, existing_known=not offline)
        def done(value):
            try:
                unchanged = self._inputs()[:2] == (target, subscriber)
            except StudioError:
                unchanged = False
            if not unchanged or self.dry_run.isChecked() != offline:
                return
            self._existing, result = value
            self._preview_for = None if offline else (target, subscriber)
            self.push_button.setEnabled(not offline)
            warning = "Verify this target template on first use.\n" if target.verify_on_first_use else ""
            if offline:
                warning = "Offline dry run · existing subscriber unknown · nothing was sent.\n" + warning
            while self.diff_layout.count():
                item = self.diff_layout.takeAt(0)
                if item.widget():
                    item.widget().deleteLater()
            for difference in result.differences:
                line = Chip(f'{difference.path}: {difference.old} → {difference.new}')
                line.setWordWrap(True)
                line.setTextFormat(Qt.TextFormat.PlainText)
                line.setProperty('role', 'mono')
                line.setProperty('chip', 'info' if difference.old is None else 'warn')
                self.diff_layout.addWidget(line)
            self.diff_scroll.setVisible(bool(result.differences))
            differences = json.dumps([asdict(item) for item in result.differences], indent=2)
            self.output.setPlainText(f"{warning}{result.command_text}\n\n{result.stdin}\n\nChanges (live SQN is preserved):\n{differences}")
        offline = self.dry_run.isChecked()
        self.ctx.run(work, on_done=done, on_error=self._error, busy_text="Building offline preview…" if offline else f"Reading {target.name} for preview…")

    def _push(self) -> None:
        try:
            target, subscriber, document = self._inputs()
            if self._preview_for != (target, subscriber):
                raise StudioError("Preview these subscriber settings on this target before pushing.")
        except StudioError as exc:
            self._error(exc)
            return
        message = f"Push IMSI {subscriber.imsi} to target {target.name} ({target.host})?\n\nThis writes to the live core."
        if QMessageBox.warning(self, "Confirm core push", message, QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                               QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Yes:
            return
        self.ctx.run(lambda: push(target, document, confirmed=True, expected_existing=self._existing),
                     on_done=lambda result: self.ctx.notify(f"{target.name}: subscriber {subscriber.imsi} {result.outcome}."),
                     on_error=self._error, busy_text=f"Pushing to {target.name}…")

    def _copy_oai(self) -> None:
        try:
            _, subscriber, _ = self._inputs()
        except StudioError as exc:
            self._error(exc)
            return
        text = build_oai_uicc(subscriber)
        QApplication.clipboard().setText(text)
        QTimer.singleShot(30_000, lambda: QApplication.clipboard().clear() if QApplication.clipboard().text() == text else None)
        self.ctx.notify("OAI uicc block copied with keys. The clipboard will clear after 30 seconds.", "warn")


def create_page(ctx: AppContext) -> QWidget:
    """Create the core tab; construction performs no SSH or card I/O."""
    return CorePage(ctx)
