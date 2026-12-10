"""IMS identities and domain editor."""
from __future__ import annotations

from netlabs_sim_studio.api import AppContext
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QListWidget, QListWidgetItem, QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel, QFrame
from netlabs_sim_studio.api import Capability
from ..widgets import Page, field, FormLayout as QFormLayout
from ..presentation import file_summary

TITLE, ORDER = 'ISIM', 80


class ImpuList(QListWidget):
    """Editable identities, retaining the existing text interface for planners."""

    def setPlainText(self, text):
        self.clear()
        for line in text.splitlines():
            if line.strip():
                self.add_identity(line.strip())

    def toPlainText(self):
        return '\n'.join(self.item(i).text() for i in range(self.count()))

    def setPlaceholderText(self, text):
        self.setToolTip(text)
        self.setAccessibleDescription(text)

    def add_identity(self, text=''):
        item = QListWidgetItem(text)
        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)
        self.addItem(item)
        return item


class IsimPage(Page):
    def __init__(self, ctx):
        super().__init__(ctx, 'IMS identities', 'ISIM stores the identities for services such as voice over LTE / 5G. Leave fields blank to keep their current values.')
        self.body.setSpacing(12)
        panel = self.panel('ISIM files')
        self.editor = QWidget()
        inner = QVBoxLayout(self.editor)
        inner.setContentsMargins(0, 0, 0, 0)
        inner.setSpacing(16)
        columns = QHBoxLayout()
        columns.setSpacing(24)
        form = QFormLayout()
        form.setSpacing(12)
        columns.addLayout(form, 3)
        self.impi = field(form, 'IMPI', tip='Private IMS identity, typically subscriber@IMS-domain.')
        self.domain = field(form, 'IMS domain', tip='IMS home domain from the private network core.')
        self.pcscf = field(form, 'P-CSCF', tip='Proxy Call Session Control Function address. Leave blank to keep unchanged.')
        for edit in (self.impi, self.domain, self.pcscf):
            edit.setMaximumWidth(560)
        public = QVBoxLayout()
        public.setSpacing(8)
        label = QLabel('Public identities · IMPU')
        label.setObjectName('section')
        public.addWidget(label)
        self.impus = ImpuList()
        self.impus.setAccessibleName('Public IMS identities')
        self.impus.setFixedHeight(112)
        public.addWidget(self.impus)
        self.impu_current = QLabel()
        self.impu_current.setObjectName('muted')
        self.impu_current.setProperty('role', 'help')
        self.impu_current.setWordWrap(True)
        public.addWidget(self.impu_current)
        actions = QHBoxLayout()
        add = QPushButton('Add identity')
        remove = QPushButton('Remove selected')
        for button in (add, remove):
            button.setProperty('variant', 'ghost')
            actions.addWidget(button)
        add.clicked.connect(self._add_impu)
        remove.clicked.connect(lambda: self.impus.takeItem(self.impus.currentRow()))
        actions.addStretch()
        public.addLayout(actions)
        columns.addLayout(public, 2)
        inner.addLayout(columns)
        queue = QHBoxLayout()
        queue.addStretch()
        self.action(queue, 'Queue ISIM changes', self._queue, primary=True).setProperty('variant', 'primary')
        inner.addLayout(queue)
        panel.addWidget(self.editor)
        self.gate(self.editor, Capability.ISIM, panel)
        preset = self.panel('netLabs!UG IMS preset')
        preset.parentWidget().setProperty('tone', 'brand')
        hint = QLabel('Use the private test network IMS domain for PLMN 001 / 01. Your identities and P-CSCF stay as entered.')
        hint.setWordWrap(True)
        hint.setProperty('role', 'help')
        preset.addWidget(hint)
        row = QHBoxLayout()
        domain = QLabel('ims.mnc001.mcc001.3gppnetwork.org')
        domain.setProperty('role', 'mono')
        domain.setWordWrap(True)
        row.addWidget(domain, 1)
        button = self.action(row, 'Use test IMS domain', lambda: self.domain.setText('ims.mnc001.mcc001.3gppnetwork.org'))
        button.setProperty('variant', 'secondary')
        preset.addLayout(row)
        self.gate(button, Capability.ISIM, preset)
        for frame in self.findChildren(QFrame, 'panel'):
            frame.layout().setContentsMargins(20, 20, 20, 20)
            frame.layout().setSpacing(12)
        ctx.subscribe('card', lambda info: self._clear() if info is None else None)
        ctx.subscribe('snapshot', self._refresh)
        self._refresh(ctx.snapshot())

    def _add_impu(self):
        item = self.impus.add_identity()
        self.impus.setCurrentItem(item)
        self.impus.editItem(item)

    def _clear(self):
        for edit in (self.impi, self.domain, self.pcscf):
            edit.clear()
        self.impus.clear()
        self._refresh(None)

    def _refresh(self, snapshot):
        for edit, name in ((self.impi, 'IMPI'), (self.domain, 'DOMAIN'), (self.impus, 'IMPU'), (self.pcscf, 'PCSCF')):
            suffixes = ('/EF.PCSCF', '/EF.P-CSCF') if name == 'PCSCF' else ('/EF.' + name,)
            value = next((v for p, v in snapshot.files.items() if p.endswith(suffixes)), None) if snapshot else None
            try:
                current = file_summary(value) if value and not value.error else 'Not available on this card'
            except (ValueError, TypeError, KeyError):
                current = 'Read the card to inspect this file'
            edit.setPlaceholderText('Current: ' + current if snapshot else 'Leave blank to keep the current value')
            if name == 'IMPU':
                self.impu_current.setText('Current: ' + current if snapshot else 'Add identities to replace the list. Leave empty to keep it unchanged.')

    def _queue(self):
        kwargs = {key: edit.text().strip() for key, edit in [('impi', self.impi), ('domain', self.domain), ('pcscf', self.pcscf)] if edit.text().strip()}
        if self.impus.toPlainText().strip():
            kwargs['impus'] = [line.strip() for line in self.impus.toPlainText().splitlines() if line.strip()]
        self.plan('isim', 'plan_isim', **kwargs)


def create_page(ctx: AppContext) -> QWidget:
    """Create ISIM editor."""
    return IsimPage(ctx)
