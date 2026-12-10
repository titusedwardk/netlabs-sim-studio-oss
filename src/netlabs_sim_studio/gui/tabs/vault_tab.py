"""Opt-in secrets management, hosted solely through the shared AppContext."""
from __future__ import annotations

from dataclasses import fields
import math
import time
from typing import Any, Callable

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout,
                               QInputDialog, QLabel, QLineEdit, QMessageBox, QPushButton, QSpinBox,
                               QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget, QComboBox, QHeaderView, QFrame, QStyledItemDelegate)

from netlabs_sim_studio.api import AdmFormat, AppContext, CardSecrets, StudioError
from ..widgets import Page, FormLayout as QFormLayout
from ..vault_switch import VaultSwitch

TITLE = "Vault"
ORDER = 80
_EDIT_FIELDS = ("iccid", "imsi", "ki", "opc", "op", "algorithm", "adm1", "pin1", "puk1", "pin2", "puk2", "note")
_PUBLIC_FIELDS = {"iccid", "imsi", "algorithm", "note"}


class _MonoDelegate(QStyledItemDelegate):
    """Let the active theme supply the mono face for table data."""
    def __init__(self, parent):
        super().__init__(parent)
        self.sample = QLineEdit(parent)
        self.sample.setProperty('hex', True)
        self.sample.hide()

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        self.sample.ensurePolished()
        option.font = self.sample.font()


class VaultPage(Page):
    """Masked ICCID list with passphrase re-authentication before revealing fields."""

    def __init__(self, ctx: AppContext) -> None:
        super().__init__(ctx, 'Credential vault', 'Keep card keys encrypted on this computer. Turning the vault off retains its encrypted file.', card_required=False)
        self._state: tuple[bool, bool] | None = None
        self.body.setSpacing(12)
        layout = self.panel('Encryption & access')
        self.hero = layout.parentWidget()
        self.toggle = VaultSwitch(lambda: getattr(ctx, 'settings', lambda: {})().get('theme', 'system'))
        self.toggle.setObjectName("vaultEnabled")
        self.toggle.toggled.connect(self._toggle)
        power = QHBoxLayout()
        power.setSpacing(16)
        power.addWidget(self.toggle)
        state = QVBoxLayout()
        self.status = QLabel()
        self.status.setObjectName("vaultStatus")
        state.addWidget(self.status)
        self.countdown = QLabel()
        self.countdown.setProperty('role', 'help')
        self.countdown.setObjectName('muted')
        state.addWidget(self.countdown)
        hint = self.access_hint = QLabel()
        hint.setProperty('role', 'help')
        hint.setObjectName('muted')
        hint.setWordWrap(True)
        state.addWidget(hint)
        power.addLayout(state, 1)
        layout.addLayout(power)
        controls = QHBoxLayout()
        controls.setSpacing(12)
        self.buttons = {}
        backups = QHBoxLayout()
        backups.setSpacing(12)
        for label, name, callback in (("Unlock", "unlockVault", self._unlock), ("Lock", "lockVault", self._lock),
                                      ("Change passphrase", "changePassphrase", self._change_passphrase),
                                      ("Export encrypted backup", "exportVault", self._export),
                                      ("Import encrypted backup", "importVault", self._import_backup)):
            button = QPushButton(label)
            button.setObjectName(name)
            button.setProperty('variant', 'primary' if name == 'unlockVault' else 'secondary')
            button.clicked.connect(callback)
            (controls if name in {'unlockVault', 'lockVault', 'changePassphrase'} else backups).addWidget(button)
            self.buttons[name] = button
        layout.addLayout(controls)
        controls.addStretch()
        preferences = self.panel('Auto-lock & encrypted backups')
        preferences.addLayout(backups)
        idle = QHBoxLayout()
        idle.addWidget(QLabel("Auto-lock after idle minutes (0 = never)"))
        self.minutes = QSpinBox()
        self.minutes.setObjectName("vaultAutoLock")
        self.minutes.setRange(0, 1440)
        self.minutes.setValue(getattr(ctx.vault(), "auto_lock_minutes", 5))
        self.minutes.valueChanged.connect(self._set_timeout)
        self.minutes.setEnabled(hasattr(ctx.vault(), "set_auto_lock_minutes"))
        idle.addWidget(self.minutes)
        idle.addStretch()
        preferences.addLayout(idle)
        deletion = QHBoxLayout()
        self.delete_file = QPushButton('Turn off and delete vault file…')
        self.delete_file.setObjectName('deleteVaultFile')
        self.delete_file.setProperty('variant', 'danger')
        self.delete_file.clicked.connect(self._delete_file)
        deletion.addWidget(self.delete_file)
        deletion.addStretch()

        self.table = QTableWidget(0, 5)
        self.table.setObjectName("vaultEntries")
        self.table.setHorizontalHeaderLabels(["ICCID", "IMSI", "K", "OPc", "ADM1"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().hide()
        self.table.setItemDelegate(_MonoDelegate(self.table))
        self.table.setAlternatingRowColors(True)
        self.table.setMinimumHeight(190)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.cellDoubleClicked.connect(lambda *_: self._show())
        entries = self.panel('Card credentials')
        self.empty = QLabel()
        self.empty.setWordWrap(True)
        self.empty.setObjectName('muted')
        entries.addWidget(self.empty)
        entries.addWidget(self.table)
        actions = QHBoxLayout()
        for label, name, callback in (("Show selected…", "showEntry", self._show), ("Add entry", "addEntry", self._add),
                                      ("Edit selected…", "editEntry", self._edit), ("Delete selected", "deleteEntry", self._delete),
                                      ("Import vendor file", "importVendor", self._import_vendor)):
            button = QPushButton(label)
            button.setObjectName(name)
            if name == 'addEntry':
                button.setProperty('primary', True)
            button.setProperty('variant', 'primary' if name == 'addEntry' else 'danger' if name == 'deleteEntry' else 'secondary')
            button.clicked.connect(callback)
            if name == 'deleteEntry':
                actions.addSpacing(16)
            actions.addWidget(button)
            self.buttons[name] = button
        entries.addLayout(actions)
        danger = self.panel('Delete encrypted store')
        danger.addLayout(deletion)
        for frame in self.findChildren(QFrame, 'panel'):
            frame.layout().setContentsMargins(20, 20, 20, 20)
            frame.layout().setSpacing(12)
        self.body.insertWidget(1, entries.parentWidget())
        self.table.itemSelectionChanged.connect(self._selection_changed)
        unsubscribe = ctx.subscribe("vault", lambda *_: self.refresh())
        self.destroyed.connect(lambda *_: unsubscribe())
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self._poll)
        self.timer.start()
        self.refresh()

    def _error(self, error: BaseException) -> None:
        self.ctx.notify(str(error), "error")
        self.refresh()

    def _run(self, fn: Callable[[], Any], done: Callable[[Any], None] | None = None) -> None:
        self.ctx.run(fn, on_done=lambda value: (self.refresh(), done(value) if done else None),
                     on_error=self._error, busy_text="Updating encrypted vault…")

    def _passphrase(self, title: str, *, new: bool = False) -> str | None:
        prompt = ('New passphrase\nStrength hint: use at least 4 unrelated words or 16+ characters.\n'
                  'Make it unique; avoid names and reused passwords.' if new else 'Existing vault passphrase')
        value, ok = QInputDialog.getText(self, title, prompt, QLineEdit.EchoMode.Password)
        if not ok:
            return None
        if not value:
            self.ctx.notify("Enter a non-empty passphrase.", "warn")
            return None
        if new:
            repeat, ok = QInputDialog.getText(self, title, "Repeat passphrase", QLineEdit.EchoMode.Password)
            if not ok or value != repeat:
                self.ctx.notify("The passphrases did not match.", "warn")
                return None
        return value

    def activate(self) -> None:
        """Handle the header shortcut with the same enable/unlock flow as this page."""
        vault = self.ctx.vault()
        if not vault.enabled:
            self._toggle(True)
        elif not vault.unlocked:
            self._unlock()

    def _toggle(self, on: bool) -> None:
        vault = self.ctx.vault()
        if on:
            # A retained file needs the old passphrase; EncryptedVault detects it.
            exists = getattr(vault, "path", None)
            value = self._passphrase("Turn on vault", new=exists is None or not exists.exists())
            if value is None:
                self.refresh()
                return
            self._run(lambda: vault.set_enabled(True, value))
        else:
            self._run(lambda: vault.set_enabled(False))

    def _delete_file(self) -> None:
        answer = QMessageBox.question(
            self, 'Delete encrypted vault file?',
            'Turn off the vault and permanently delete its encrypted file?\n'
            'All saved card credentials on this computer will be lost. This cannot be undone.',
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self._run(lambda: self.ctx.vault().set_enabled(False, wipe=True))

    def _lock(self) -> None:
        self.ctx.vault().lock()
        self.refresh()

    def _unlock(self) -> None:
        value = self._passphrase("Unlock vault")
        if value is not None:
            self._run(lambda: self.ctx.vault().unlock(value))

    def _poll(self) -> None:
        vault = self.ctx.vault()
        state = (vault.enabled, vault.unlocked)
        if state != self._state:
            self.refresh()  # Do not list entries on every tick: it would prevent idle lock.
        self._update_countdown()

    def _update_countdown(self) -> None:
        """Read the idle timestamp only; polling must never touch vault entries."""
        vault = self.ctx.vault()
        if not vault.unlocked:
            self.countdown.setText('Unlock with your passphrase to access card credentials.' if vault.enabled else 'Encrypted credentials stay on this computer.')
            return
        minutes = getattr(vault, 'auto_lock_minutes', 5)
        backend = getattr(vault, 'delegate', None) or vault
        last_used = getattr(backend, '_last_used', None)
        if not minutes:
            self.countdown.setText('Auto-lock is off')
        elif last_used is not None:
            remaining = max(0, math.ceil(last_used + minutes * 60 - time.monotonic()))
            self.countdown.setText(f'Auto-lock in {remaining // 60:02d}:{remaining % 60:02d}')
        else:
            self.countdown.setText(f'Auto-lock after {minutes} idle minutes')

    def refresh(self) -> None:
        """Render only identifiers and fixed masks, clearing rows when locked."""
        vault = self.ctx.vault()
        self._state = (vault.enabled, vault.unlocked)
        self.toggle.sync(vault.enabled)
        self.toggle.setToolTip('Turn off and lock the vault; keep its encrypted file.' if vault.enabled else
                               'Turn on the vault with your passphrase. First use creates an encrypted file.')
        self.toggle.setAccessibleDescription(self.toggle.toolTip())
        minutes = getattr(vault, 'auto_lock_minutes', 5)
        timeout = f'auto-locks in {minutes} min' if minutes else 'auto-lock off'
        self.status.setText(f'On · unlocked ({timeout})' if self._state[1] else
                            'On · locked' if vault.enabled else 'Off')
        self.access_hint.setText('Turn off any time to lock the vault and keep its encrypted file.' if vault.enabled else
                                'Only the switch is active in this access card. Turn it on to enable the vault controls.')
        # The hero uses normal section/value type; a chip would shrink the state
        # label and compete with the switch. The countdown carries idle details.
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)
        self._update_countdown()
        path = getattr(vault, 'path', None)
        self.delete_file.setEnabled(path is not None and path.exists())
        self.table.setRowCount(0)
        self.empty.setText('Enable the vault above to create an encrypted store or reopen a retained file.' if not vault.enabled else
                           'Unlock the vault to see saved cards.' if not vault.unlocked else
                           'No saved cards yet. Add an entry, import a vendor file, or use Save to vault in Authentication.')
        for name in ('lockVault', 'changePassphrase', 'exportVault', 'addEntry', 'importVendor'):
            self.buttons[name].setEnabled(vault.unlocked)
        self.buttons['unlockVault'].setEnabled(vault.enabled and not vault.unlocked)
        self._selection_changed()
        if not self._state[1]:
            self.empty.show()
            self.table.hide()
            return
        try:
            for iccid in vault.list():
                entry = vault.get(iccid)
                if entry is None:
                    continue
                row = self.table.rowCount()
                self.table.insertRow(row)
                for col, value in enumerate((iccid, entry.imsi or "", "**" if entry.ki else "", "**" if entry.opc else "", "**" if entry.adm1 else "")):
                    self.table.setItem(row, col, QTableWidgetItem(value))
        except StudioError as exc:
            self.table.setRowCount(0)
            self.ctx.notify(str(exc), "warn")
        self.empty.setVisible(self.table.rowCount() == 0)
        self.table.setVisible(self.table.rowCount() > 0)

    def _selection_changed(self) -> None:
        selected = self.table.currentRow() >= 0 and self.ctx.vault().unlocked
        for name in ('showEntry', 'editEntry', 'deleteEntry'):
            self.buttons[name].setEnabled(selected)

    def _selected(self) -> str | None:
        row = self.table.currentRow()
        if row < 0:
            self.ctx.notify("Select an ICCID first.", "warn")
            return None
        return self.table.item(row, 0).text()

    def _reauth(self, callback: Callable[[], None]) -> None:
        value = self._passphrase("Confirm vault passphrase")
        if value is not None:
            self._run(lambda: self.ctx.vault().unlock(value), lambda _: callback())

    def _show(self) -> None:
        iccid = self._selected()
        if iccid:
            self._reauth(lambda: self._reveal(iccid))

    def _reveal(self, iccid: str) -> None:
        entry = self.ctx.vault().get(iccid)
        if entry is None:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(f"Card {iccid}")
        layout = QFormLayout(dialog)
        for item in fields(entry):
            if item.name == "iccid":
                continue
            value = getattr(entry, item.name)
            edit = QLineEdit(str(value or ""))
            edit.setReadOnly(True)
            edit.setProperty('hex', item.name not in {'note', 'algorithm'})
            layout.addRow(item.name.upper(), edit)
        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(dialog.reject)
        layout.addRow(close)
        # Reveals expire even if the modal is left unattended.
        QTimer.singleShot(30_000, dialog.reject)
        dialog.exec()
        for edit in dialog.findChildren(QLineEdit):
            edit.clear()
        dialog.deleteLater()

    def _entry_dialog(self, entry: CardSecrets | None = None) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle("Edit card entry" if entry else "Add card entry")
        layout = QFormLayout(dialog)
        edits = {}
        for name in _EDIT_FIELDS:
            edit = QLineEdit(str(getattr(entry, name) or "") if entry else "")
            if name not in _PUBLIC_FIELDS:
                edit.setEchoMode(QLineEdit.EchoMode.Password)
            edit.setProperty('hex', name not in {'note', 'algorithm'})
            edit.setReadOnly(entry is not None and name == "iccid")
            edits[name] = edit
            layout.addRow(name.upper(), edit)
        fmt = QComboBox()
        fmt.addItems(["", *[value.value for value in AdmFormat]])
        fmt.setCurrentText(entry.adm_format.value if entry and entry.adm_format else "")
        layout.addRow("ADM format", fmt)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addRow(buttons)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            from netlabs_sim_studio.vendor.csv_import import secrets_from_row
            values = {name: edit.text() for name, edit in edits.items()}
            values["adm_format"] = fmt.currentText()
            try:
                updated = secrets_from_row(values, 1)
                if entry:
                    updated.extra = entry.extra.copy()
                if entry is None and self.ctx.vault().get(updated.iccid) is not None:
                    raise StudioError("That ICCID already exists. Select Edit to change it.")
                self._run(lambda: self.ctx.vault().put(updated))
            except StudioError as exc:
                self._error(exc)
        for edit in edits.values():
            edit.clear()
        dialog.deleteLater()

    def _add(self) -> None:
        if not self.ctx.vault().unlocked:
            self.ctx.notify("Enable and unlock the vault first.", "warn")
            return
        self._entry_dialog()

    def _edit(self) -> None:
        iccid = self._selected()
        if iccid:
            self._reauth(lambda: self._entry_dialog(self.ctx.vault().get(iccid)))

    def _delete(self) -> None:
        iccid = self._selected()
        if iccid and QMessageBox.question(self, "Delete vault entry", f"Delete the encrypted entry for {iccid}?") == QMessageBox.StandardButton.Yes:
            self._run(lambda: self.ctx.vault().delete(iccid))

    def _change_passphrase(self) -> None:
        method = getattr(self.ctx.vault(), "change_passphrase", None)
        if method is None:
            self.ctx.notify("This vault does not support passphrase changes.", "warn")
            return
        old = self._passphrase("Current vault passphrase")
        if old is None:
            return
        new = self._passphrase("New vault passphrase", new=True)
        if new is not None:
            self._run(lambda: method(old, new))

    def _set_timeout(self, minutes: int) -> None:
        method = getattr(self.ctx.vault(), "set_auto_lock_minutes", None)
        if method:
            self._run(lambda: method(minutes))

    def _export(self) -> None:
        method = getattr(self.ctx.vault(), "export_encrypted", None)
        if method is None:
            self.ctx.notify("This vault does not support encrypted backups.", "warn")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export encrypted vault", "vault-backup.bin", "Encrypted vault (*.bin)")
        if path:
            self._run(lambda: method(path))

    def _import_backup(self) -> None:
        method = getattr(self.ctx.vault(), "import_encrypted", None)
        if method is None:
            self.ctx.notify("This vault does not support encrypted backups.", "warn")
            return
        path, _ = QFileDialog.getOpenFileName(self, "Import encrypted vault", "", "Encrypted vault (*.bin)")
        if not path or QMessageBox.question(self, "Replace vault", "Replace the current encrypted vault with this backup?") != QMessageBox.StandardButton.Yes:
            return
        value = self._passphrase("Backup passphrase")
        if value is not None:
            self._run(lambda: method(path, value, overwrite=True))

    def _import_vendor(self) -> None:
        if not self.ctx.vault().unlocked:
            self.ctx.notify("Enable and unlock the vault before importing.", "warn")
            return
        path, _ = QFileDialog.getOpenFileName(self, "Import vendor file", "", "Vendor files (*.csv *.txt *.out);;All files (*)")
        if not path:
            return
        kind, ok = QInputDialog.getItem(self, "Vendor layout", "Format", ["Generic CSV", "Eastcompeace encrypted output"], 0, False)
        if not ok:
            return
        def work() -> int:
            from netlabs_sim_studio.vendor import parse_csv
            from netlabs_sim_studio.vendor.eastcompeace import parse_output_file
            entries = (parse_csv if kind == "Generic CSV" else parse_output_file)(path)
            vault = self.ctx.vault()
            method = getattr(vault, "put_many", None)
            if method is not None:
                return method(entries)
            duplicates = set(vault.list()).intersection(entry.iccid for entry in entries)
            if duplicates:
                raise StudioError("The import contains existing ICCIDs. Edit or delete those entries before importing.")
            for entry in entries:
                vault.put(entry)
            return len(entries)
        self._run(work, lambda count: self.ctx.notify(f"Imported {count} card entries."))


def create_page(ctx: AppContext) -> QWidget:
    """Create the vault tab without using GUI host internals."""
    return VaultPage(ctx)
