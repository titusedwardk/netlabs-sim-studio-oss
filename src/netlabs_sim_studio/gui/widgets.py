"""Shared page primitives, capability gates and safe value rendering."""
from __future__ import annotations

import dataclasses
import importlib
import json
import re
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QLabel, QFrame, QFormLayout,
    QLineEdit, QPushButton, QScrollArea, QPlainTextEdit, QSizePolicy, QGridLayout,
)
from netlabs_sim_studio.api import AppContext, Capability, Snapshot

SECRET_NAMES = re.compile(r'(^|[._/ -])(k|key|ki|op_opc|opc|op|adm\d*|pin\d*|puk\d*|kic|kid|kik|ck|ik|kc|private[_ -]?key|priv[_ -]?hex)([._/ -]|$)', re.I)


def safe_data(value: Any) -> Any:
    """Recursively mask secret fields before rendering or exporting data."""
    if dataclasses.is_dataclass(value):
        value = dataclasses.asdict(value)
    if isinstance(value, dict):
        if value.get('secret'):
            return {k: ('**' if k in {'raw', 'records', 'decoded', 'new_raw', 'old_raw', 'old_text', 'new_text', 'description'} else safe_data(v)) for k, v in value.items()}
        return {k: ('**' if SECRET_NAMES.search(str(k)) and '/' not in str(k) else safe_data(v)) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [safe_data(v) for v in value]
    return value


def pretty(value: Any) -> str:
    """Format data as masked, indented JSON."""
    return json.dumps(safe_data(value), indent=2, ensure_ascii=False, default=str)


def decoded(snapshot: Snapshot | None, suffix: str, default: Any = '—') -> Any:
    """Get a non-secret decoded EF by its filename."""
    if snapshot:
        for path, value in snapshot.files.items():
            if path.endswith('/' + suffix) and not value.secret:
                return value.decoded if value.decoded is not None else default
    return default


def text_value(value: Any, *keys: str) -> str:
    if isinstance(value, dict):
        for key in keys:
            if key in value:
                return str(value[key])
        return json.dumps(safe_data(value), ensure_ascii=False)
    return str(value)


class Card(QFrame):
    """Section surface; append widgets/layouts to ``body`` (20 px padding)."""
    def __init__(self, title: str, eyebrow: str | None = None):
        super().__init__()
        self.setObjectName('panel')
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(20, 20, 20, 20)
        self.body.setSpacing(12)
        self.body.setAlignment(Qt.AlignmentFlag.AlignTop)
        if eyebrow:
            label = QLabel(eyebrow.upper())
            label.setProperty('role', 'eyebrow')
            self.body.addWidget(label)
        self.title = QLabel(title)
        self.title.setObjectName('section')
        self.body.addWidget(self.title)


class Chip(QLabel):
    """Compact semantic label: ok, neutral, info, warn, danger or brand."""
    def __init__(self, text: str, kind: str = 'neutral'):
        super().__init__(text)
        self.setProperty('chip', kind)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.wordWrap():
            # A content-sized label may be narrower than its layout cell. Qt's
            # layout calculates wrapping for the cell width, so reserve the
            # height required by the label's actual width (including QSS inset).
            self.setMinimumHeight(max(0, self.heightForWidth(event.size().width())))


class FormLayout(QFormLayout):
    """Label-left forms with the same grid and input alignment on every page."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setContentsMargins(0, 0, 0, 0)
        self.setSpacing(12)
        self.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.setFormAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)


class StatTile(QFrame):
    def __init__(self, value: str, label: str):
        super().__init__()
        self.setObjectName('panel')
        body = QVBoxLayout(self)
        body.setContentsMargins(20, 20, 20, 20)
        body.setSpacing(4)
        self.value = QLabel(str(value))
        self.value.setProperty('role', 'stat-value')
        self.label = QLabel(label)
        self.label.setProperty('role', 'stat-label')
        body.addWidget(self.value)
        body.addWidget(self.label)


class KeyValueGrid(QWidget):
    """Public display values only; accepts a mapping or iterable of pairs."""
    def __init__(self, values=()):
        super().__init__()
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(24)
        self.grid.setVerticalSpacing(8)
        self.grid.setColumnStretch(1, 1)
        for key, value in (values.items() if hasattr(values, 'items') else values):
            self.add_row(key, value)

    def add_row(self, key: str, value: str) -> QLabel:
        row = self.grid.rowCount()
        name, data = QLabel(str(key)), QLabel(str(value))
        name.setProperty('role', 'kv-key')
        data.setProperty('role', 'kv-value')
        data.setWordWrap(True)
        data.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.grid.addWidget(name, row, 0, Qt.AlignmentFlag.AlignTop)
        self.grid.addWidget(data, row, 1)
        return data


class Callout(QFrame):
    def __init__(self, text: str, tone: str = 'info'):
        super().__init__()
        self.setProperty('tone', tone)
        body = QVBoxLayout(self)
        body.setContentsMargins(12, 12, 12, 12)
        self.text = QLabel(text)
        self.text.setWordWrap(True)
        self.text.setProperty('role', 'help')
        body.addWidget(self.text)


class EmptyState(QFrame):
    """Optional QIcon (or shared icon name), explanatory text and action widget."""
    def __init__(self, icon, title: str, text: str, action=None):
        super().__init__()
        self.setObjectName('panel')
        body = QVBoxLayout(self)
        body.setContentsMargins(20, 20, 20, 20)
        body.setSpacing(12)
        if icon is not None:
            from .theme import icon as shared_icon
            mark = QLabel()
            mark.setPixmap((shared_icon(icon) if isinstance(icon, str) else icon).pixmap(32, 32))
            body.addWidget(mark)
        self.title = QLabel(title)
        self.title.setObjectName('section')
        self.text = QLabel(text)
        self.text.setProperty('role', 'help')
        self.text.setWordWrap(True)
        body.addWidget(self.title)
        body.addWidget(self.text)
        if action is not None:
            body.addWidget(action, 0, Qt.AlignmentFlag.AlignLeft)


class Page(QWidget):
    """Scrollable page with a stable title, status message and capability gates."""
    def __init__(self, ctx: AppContext, title: str, subtitle: str, *, card_required: bool = True):
        super().__init__()
        self.ctx = ctx
        self.setObjectName('page')
        self.outer = QVBoxLayout(self)
        self.outer.setContentsMargins(24, 20, 24, 12)
        self.outer.setSpacing(8)
        self.title = QLabel(title)
        self.title.setObjectName('title')
        self.title.setMinimumHeight(36)
        self.outer.addWidget(self.title)
        self.subtitle = QLabel(subtitle)
        self.subtitle.setObjectName('subtitle')
        self.subtitle.setWordWrap(True)
        self.outer.addWidget(self.subtitle)
        self.connection_hint = QLabel('Insert a card into the Identiv reader, then connect on the Card page.')
        self.connection_hint.setObjectName('warning')
        self.connection_hint.setWordWrap(True)
        self.outer.addWidget(self.connection_hint)
        scroll = self.scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        body.setObjectName('page')
        self.body = QVBoxLayout(body)
        self.body.setContentsMargins(0, 12, 0, 12)
        self.body.setSpacing(12)
        self.body.setAlignment(Qt.AlignmentFlag.AlignTop)
        scroll.setWidget(body)
        self.outer.addWidget(scroll, 1)
        self._gates: list[tuple[QWidget, Capability, QLabel]] = []
        self._gate_reasons = {}
        self._subscriptions = [ctx.subscribe('card', self._card_changed)] if card_required else []
        self.connection_hint.setVisible(card_required)
        if card_required:
            self._card_changed(ctx.session().info if ctx.session() else None)

    def _card_changed(self, info):
        self.connection_hint.setVisible(info is None)
        for widget, capability, reason in self._gates:
            states = getattr(self.ctx, 'capability_states', [])
            state = next((s for s in states if s.capability == capability), None)
            available = info is not None and state is not None and state.available
            message = '' if available else (state.reason if state and state.reason else 'Connect a card to check support and access rules.')
            widget.setEnabled(available)
            widget.setToolTip(message)
            reason.setText(message)
            reason.setVisible(not available)

    def panel(self, title: str):
        frame = Card(title)
        self.body.addWidget(frame)
        return frame.body

    def gate(self, widget: QWidget, capability: Capability, layout) -> None:
        """Disable unsupported controls and explain why beside them."""
        key = (layout, capability)
        reason = self._gate_reasons.get(key)
        if reason is None:
            reason = QLabel()
            reason.setObjectName('muted')
            reason.setWordWrap(True)
            layout.addWidget(reason)
            self._gate_reasons[key] = reason
        self._gates.append((widget, capability, reason))
        self._card_changed(self.ctx.session().info if self.ctx.session() else None)

    def action(self, layout, text: str, callback, capability: Capability | None = None, *, primary: bool = False) -> QPushButton:
        button = QPushButton(text)
        button.clicked.connect(callback)
        button.setObjectName('primary' if primary else '')
        button.setProperty('variant', 'primary' if primary else 'secondary')
        layout.addWidget(button)
        if capability:
            self.gate(button, capability, layout)
        return button

    def plan(self, module: str, function: str, **kwargs) -> None:
        """Build a pure plan lazily on the worker, then queue it for review."""
        snapshot = self.ctx.snapshot()
        if snapshot is None:
            self.ctx.notify('Read the card before building a change plan.', 'warn')
            return
        session = self.ctx.session()
        def done(changes):
            if self.ctx.session() is session and self.ctx.snapshot() is snapshot:
                self.ctx.queue(changes)
            else:
                self.ctx.notify('The card changed while preparing this plan. Read it again before editing.', 'warn')
        def failed(exc):
            if module == 'auth':
                self.ctx.notify('Authentication plan could not be built. Check key lengths, algorithm support and advanced parameters.', 'error')
            else:
                self.ctx.notify(str(exc), 'error')
        self.ctx.run(lambda: getattr(importlib.import_module('netlabs_sim_studio.plans.' + module), function)(snapshot, **kwargs), done, failed,
                     busy_text='Preparing changes for review…')


def field(form: QFormLayout, label: str, text: str = '', *, secret=False, tip='', hex=False) -> QLineEdit:
    """Add an accessible field; passwords never use placeholders as values."""
    edit = QLineEdit(text)
    edit.setAccessibleName(label)
    edit.setToolTip(tip)
    edit.setProperty('hex', hex)
    if not hex:
        edit.setMaximumWidth(560)
    if secret:
        edit.setEchoMode(QLineEdit.EchoMode.Password)
    form.addRow(label, edit)
    return edit


def json_editor(layout, value: Any, height: int = 100) -> QPlainTextEdit:
    editor = QPlainTextEdit(json.dumps(value, indent=2))
    editor.setProperty('hex', True)
    editor.setMinimumHeight(height)
    editor.setMaximumHeight(max(height, 140))
    layout.addWidget(editor)
    return editor
