"""PIN operations require an explicit action and never retry automatically."""
from __future__ import annotations

from netlabs_sim_studio.api import AppContext
from PySide6.QtWidgets import QWidget, QComboBox, QLabel, QMessageBox, QHBoxLayout, QVBoxLayout, QFrame
from netlabs_sim_studio.api import Capability, PinRef
from ..widgets import Page, field, Chip, FormLayout as QFormLayout

TITLE, ORDER = 'PINs', 100


class PinsPage(Page):
    def __init__(self, ctx):
        super().__init__(ctx, 'PIN management', 'Wrong PIN and PUK values consume limited attempts. Use only known values; an exhausted PUK permanently blocks its PIN.')
        self.body.setSpacing(12)
        warning = self.panel('Limited attempts')
        warning.parentWidget().setProperty('tone', 'warn')
        help_text = QLabel('Each action sends one operation, after confirmation. Refresh status to check attempts before using a PIN or PUK.')
        help_text.setWordWrap(True)
        help_text.setProperty('role', 'help')
        warning.addWidget(help_text)
        self.ref = QComboBox(self)
        self.ref.hide()
        self.cards = {}
        columns = QHBoxLayout()
        columns.setSpacing(12)
        self.body.addLayout(columns)
        for ref in PinRef:
            self.ref.addItem(ref.value.upper(), ref)
            panel = self.panel(ref.value.upper())
            columns.addWidget(panel.parentWidget(), 1)
            status = Chip('Read status before choosing an action.')
            status.setWordWrap(True)
            status.setProperty('chip', 'neutral')
            panel.addWidget(status)
            stats = QHBoxLayout()
            tries = []
            for label in ('PIN tries left', 'PUK tries left'):
                stat = QVBoxLayout()
                number = QLabel('—')
                number.setProperty('role', 'stat-value')
                stat.addWidget(number)
                caption = QLabel(label)
                caption.setProperty('role', 'stat-label')
                caption.setObjectName('muted')
                stat.addWidget(caption)
                stats.addLayout(stat, 1)
                tries.append(number)
            panel.addLayout(stats)
            editor = QWidget()
            form = QFormLayout(editor)
            form.setContentsMargins(0, 0, 0, 0)
            form.setSpacing(12)
            old = field(form, 'PIN / PUK', secret=True)
            new = field(form, 'New PIN', secret=True)
            old.setAccessibleName(ref.value.upper() + ' current PIN or PUK')
            new.setAccessibleName(ref.value.upper() + ' new PIN')
            panel.addWidget(editor)
            self.gate(editor, Capability.PIN_MANAGEMENT, panel)
            actions = QVBoxLayout()
            verify = self.action(actions, 'Verify PIN', lambda checked=False, ref=ref: self._act('verify', ref), primary=True)
            verify.setProperty('variant', 'primary')
            self.gate(verify, Capability.PIN_MANAGEMENT, panel)
            for operations in [[('Refresh status', 'status'), ('Change PIN', 'change')], [('Enable PIN', 'enable'), ('Disable PIN', 'disable')], [('Unblock with PUK', 'unblock')]]:
                row = QHBoxLayout()
                for label, operation in operations:
                    button = self.action(row, label, lambda checked=False, operation=operation, ref=ref: self._act(operation, ref))
                    button.setProperty('variant', 'danger' if operation in {'disable', 'unblock'} else 'ghost' if operation == 'status' else 'secondary')
                    self.gate(button, Capability.PIN_MANAGEMENT, panel)
                actions.addLayout(row)
            panel.addLayout(actions)
            self.cards[ref] = dict(status=status, old=old, new=new, tries=tries)
        self.ref.currentIndexChanged.connect(self._select_ref)
        self._select_ref()
        for frame in self.findChildren(QFrame, 'panel'):
            frame.layout().setContentsMargins(20, 20, 20, 20)
            frame.layout().setSpacing(12)
        ctx.subscribe('card', lambda _: self._clear())

    def _select_ref(self, *_):
        card = self.cards[PinRef(self.ref.currentData())]
        self.old, self.new, self.status = card['old'], card['new'], card['status']

    def _clear(self):
        for card in self.cards.values():
            card['old'].clear()
            card['new'].clear()
            card['status'].setText('Read status before choosing an action.')
            card['status'].setProperty('chip', 'neutral')
            card['status'].style().unpolish(card['status'])
            card['status'].style().polish(card['status'])
            for number in card['tries']:
                number.setText('—')

    def _act(self, operation, reference=None):
        if reference is not None:
            self.ref.setCurrentIndex(self.ref.findData(reference))
        session = self.ctx.session()
        if session is None:
            return
        # Qt stores str-backed enums as strings in QVariant.
        ref, old, new = PinRef(self.ref.currentData()), self.old.text(), self.new.text()
        if operation != 'status':
            if not old.isascii() or not old.isdigit() or not (len(old) == 8 if operation == 'unblock' else 4 <= len(old) <= 8):
                self.ctx.notify('Use a 4–8 digit PIN, or an 8-digit PUK for unblock.', 'warn')
                return
            if operation in {'change', 'unblock'} and not (new.isascii() and new.isdigit() and 4 <= len(new) <= 8):
                self.ctx.notify('The new PIN must contain 4–8 digits.', 'warn')
                return
            if QMessageBox.question(self, 'Confirm PIN operation', 'Send one PIN/PUK operation? A wrong value consumes an attempt.', QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Yes:
                return
        def call():
            if operation == 'status':
                return session.pin_status(ref)
            if operation == 'verify':
                return session.verify_pin(ref, old)
            if operation == 'change':
                return session.change_pin(ref, old, new)
            if operation == 'unblock':
                return session.unblock_pin(ref, old, new)
            return session.set_pin_enabled(ref, old, operation == 'enable')
        card = self.cards[ref]
        def done(status):
            if self.ctx.session() is session:
                card['status'].setText(f'{ref.value.upper()} · {"enabled" if status.enabled else "disabled" if status.enabled is not None else "enable state unknown"} · {"verified" if status.verified else "not verified"}')
                card['status'].setProperty('chip', 'ok' if status.verified else 'neutral')
                card['status'].style().unpolish(card['status'])
                card['status'].style().polish(card['status'])
                for number, value in zip(card['tries'], (status.remaining, status.puk_remaining), strict=False):
                    number.setText(str(value) if value is not None else 'Unknown')
        self.old.clear()
        self.new.clear()
        self.ctx.run(call, done, lambda _: card['status'].setText('Operation failed. Refresh status to check remaining attempts. No retry was sent.'), 'Performing PIN operation once…')


def create_page(ctx: AppContext) -> QWidget:
    """Create PIN management page."""
    return PinsPage(ctx)
