"""Service table checklist, bounded by the actual EF length."""
from __future__ import annotations

from netlabs_sim_studio.api import AppContext
from PySide6.QtWidgets import QWidget
import importlib
from PySide6.QtCore import Qt
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QComboBox, QLineEdit, QListWidget, QListWidgetItem, QLabel, QHBoxLayout, QStyledItemDelegate, QStyleOptionViewItem, QStyle
from netlabs_sim_studio.api import Capability
from ..presentation import StudioPage as Page, section_card, label

TITLE, ORDER = 'Services', 70


class ServiceDelegate(QStyledItemDelegate):
    """Use the theme's monospace role for numbers and normal text for names."""
    def __init__(self, parent):
        super().__init__(parent)
        self.number_style = label(role='mono')
        self.number_style.setParent(parent)
        self.number_style.hide()

    def paint(self, painter, option, index):
        item = QStyleOptionViewItem(option)
        self.initStyleOption(item, index)
        text = item.text
        style = item.widget.style()
        text_rect = style.subElementRect(QStyle.SubElement.SE_ItemViewItemText, item, item.widget)
        item.text = ''
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, item, painter, item.widget)
        painter.save()
        group = QPalette.ColorGroup.Normal if item.state & QStyle.StateFlag.State_Enabled else QPalette.ColorGroup.Disabled
        painter.setPen(item.palette.color(group, QPalette.ColorRole.Text))
        self.number_style.ensurePolished()
        painter.setFont(self.number_style.font())
        painter.drawText(text_rect.adjusted(4, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, text[:3])
        painter.setFont(item.font)
        painter.drawText(text_rect.adjusted(48, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, text[5:])
        painter.restore()


class ServicesPage(Page):
    def __init__(self, ctx):
        super().__init__(ctx, 'Services', 'Service bits advertise features to the phone. Enabling a service without its backing files can break registration.')
        panel = self.panel('USIM / ISIM service tables')
        tools = QHBoxLayout()
        self.table = QComboBox()
        self.table.addItems(['UST', 'IST', 'EST'])
        self.table.setToolTip('UST: USIM services. IST: IMS voice and multimedia services. EST: services currently enabled on the USIM.')
        self.table.currentTextChanged.connect(self._refresh)
        tools.addWidget(self.table)
        self.search = QLineEdit()
        self.search.setPlaceholderText('Search by service name or number')
        self.search.setAccessibleName('Search services')
        self.search.textChanged.connect(self._filter)
        tools.addWidget(self.search, 1)
        panel.addLayout(tools)
        count = QHBoxLayout()
        self.enabled_count = label('0', role='stat-value')
        self.enabled_count.setObjectName('vaultStatus')
        self.enabled_count.setSizePolicy(self.table.sizePolicy())
        count.addWidget(self.enabled_count)
        count.addWidget(label('services enabled', role='stat-label', name='muted'))
        count.addStretch()
        panel.addLayout(count)
        self.limit = QLabel()
        self.limit.setWordWrap(True)
        self.limit.setObjectName('muted')
        self.limit.setProperty('role', 'help')
        panel.addWidget(self.limit)
        self.list = QListWidget()
        self.list.setObjectName('servicesList')
        self.list.setItemDelegate(ServiceDelegate(self.list))
        self.list.itemChanged.connect(self._count_enabled)
        self.list.setMinimumHeight(280)
        panel.addWidget(self.list)
        self.warning, warning = section_card(tone='warn')
        warning.setContentsMargins(20, 20, 20, 20)
        warning.addWidget(label('5G services need matching files', name='section'))
        warning.addWidget(label('Services 122–125 require the 5G files supported by the card profile. Review any warnings before applying changes.', role='help'))
        panel.insertWidget(panel.indexOf(self.list), self.warning)
        self.gate(self.list, Capability.WRITE_SERVICES, panel)
        self.queue_button = self.action(panel, 'Queue service table changes', self._queue, Capability.WRITE_SERVICES, primary=True)
        self.original = set()
        ctx.subscribe('snapshot', self._refresh)
        ctx.subscribe('card', lambda info: self._clear() if info is None else None)
        self._refresh()

    def _count_enabled(self, *_):
        self.enabled_count.setText(str(sum(self.list.item(n).checkState() == Qt.CheckState.Checked for n in range(self.list.count()))))

    def _card_changed(self, info):
        super()._card_changed(info)
        if hasattr(self, 'queue_button') and not getattr(self, '_table_ready', False):
            self.queue_button.setEnabled(False)

    def _clear(self):
        self._table_ready = False
        if hasattr(self, 'queue_button'):
            self.queue_button.setEnabled(False)
        self.list.clear()
        self.enabled_count.setText('0')
        self.limit.setText('Read the card to determine the service-table length.')
        self.original = set()

    def _refresh(self, *_):
        snapshot = self.ctx.snapshot()
        table = self.table.currentText()
        self.warning.setVisible(table == 'UST')
        value = next((value for path, value in snapshot.files.items() if path.endswith('/EF.' + table)), None) if snapshot else None
        self._clear()
        if value is None or not value.raw or value.error:
            self.limit.setText(f'EF.{table} is not readable on this card.')
            return
        try:
            raw = bytes.fromhex(value.raw)
        except ValueError:
            self.limit.setText('The card returned an invalid service table.')
            return
        count = len(raw) * 8
        self.original = {n for n in range(1, count + 1) if raw[(n - 1) // 8] & (1 << ((n - 1) % 8))}
        self.limit.setText(f'Services 1–{count} are available in this table. Only features that fit the card can be selected.')
        def done(names):
            if self.ctx.snapshot() is not snapshot or self.table.currentText() != table:
                return
            self.list.clear()
            self.list.blockSignals(True)
            for n in range(1, count + 1):
                item = QListWidgetItem(f'{n:03d}  {names.get(n, "Reserved / unspecified")}')
                item.setData(Qt.ItemDataRole.UserRole, n)
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Checked if n in self.original else Qt.CheckState.Unchecked)
                self.list.addItem(item)
            self.list.blockSignals(False)
            self._count_enabled()
            self._table_ready = True
            self._card_changed(self.ctx.session().info if self.ctx.session() else None)
            self._filter()
        self.ctx.run(lambda: importlib.import_module('netlabs_sim_studio.codecs').service_names(table), done, lambda _: self.limit.setText('Service names are unavailable. Install the companion codecs package to edit this table.'), busy_text='Loading service names…')

    def _filter(self, *_):
        query = self.search.text().lower()
        for n in range(self.list.count()):
            item = self.list.item(n)
            item.setHidden(query not in item.text().lower())

    def _queue(self):
        if not getattr(self, '_table_ready', False):
            self.ctx.notify('Load a readable service table before queuing changes.', 'warn')
            return
        selected = {self.list.item(n).data(Qt.ItemDataRole.UserRole) for n in range(self.list.count()) if self.list.item(n).checkState() == Qt.CheckState.Checked}
        self.plan('services', 'plan_services', table=self.table.currentText(), enable=selected - self.original, disable=self.original - selected)


def create_page(ctx: AppContext) -> QWidget:
    """Create service checklist."""
    return ServicesPage(ctx)
