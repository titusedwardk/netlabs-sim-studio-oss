"""Identity editing using the shared pure planner."""
from __future__ import annotations

from netlabs_sim_studio.api import AppContext
from PySide6.QtWidgets import QWidget
from PySide6.QtWidgets import QComboBox, QHBoxLayout
from netlabs_sim_studio.api import Capability
from ..widgets import field, FormLayout as QFormLayout
from ..presentation import StudioPage as Page, ResponsiveCards, section_card, file_summary, decode_public_file, label

TITLE, ORDER = 'Identity', 30


class IdentityPage(Page):
    FIELDS = [
        ('imsi', 'IMSI', Capability.WRITE_IMSI, 'International Mobile Subscriber Identity: MCC + MNC + subscriber number.'),
        ('msisdn', 'MSISDN', Capability.WRITE_MSISDN, 'The phone number stored on the card; it does not assign a number in the core.'),
        ('spn', 'SPN', Capability.WRITE_SPN, 'Service Provider Name shown by the phone.'),
        ('acc', 'ACC (hex)', Capability.WRITE_ACC, 'Access Class Control: a two-byte bitmap of permitted access classes.'),
        ('mnc_length', 'MNC length', Capability.WRITE_AD, 'Use 2 or 3 digits; must agree with the network operator code.'),
        ('iccid', 'ICCID', Capability.WRITE_ICCID, 'The physical card serial number. Many cards prohibit changing it.'),
    ]

    def __init__(self, ctx):
        super().__init__(ctx, 'Subscriber identity', 'Edit decoded values. Changes are staged until you review and apply them.')
        self.body.addWidget(label('Leave a field blank to keep its current value. The current value appears inside each field.', role='help', name='muted'))
        grid = ResponsiveCards(minimum_width=420, maximum_columns=2)
        forms, panels = {}, {}
        for title in ('Subscriber details', 'Card settings'):
            frame, panel = section_card(title)
            form = QFormLayout()
            form.setSpacing(12)
            form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
            panel.addLayout(form)
            forms[title], panels[title] = form, panel
            grid.add_card(frame)
        self.body.addWidget(grid)
        self.fields = {}
        for key, title, cap, tip in self.FIELDS:
            group = 'Subscriber details' if key in ('imsi', 'msisdn', 'spn') else 'Card settings'
            form, panel = forms[group], panels[group]
            edit = field(form, title, tip=tip, hex=key in ('imsi', 'msisdn', 'iccid', 'acc'))
            edit.setMaximumWidth(560)
            edit.setPlaceholderText('Leave blank to keep current value')
            form.addRow('', label(tip, role='help', name='muted'))
            self.fields[key] = edit
            self.gate(edit, cap, panel)
        form, panel = forms['Subscriber details'], panels['Subscriber details']
        self.display = QComboBox()
        self.display.setMaximumWidth(560)
        self.display.addItem('Keep current display condition', None)
        self.display.addItem('0 · home display off; roaming hide off', 0)
        self.display.addItem('1 · home display on; roaming hide off', 1)
        self.display.addItem('2 · home display off; roaming hide on', 2)
        self.display.addItem('3 · home display on; roaming hide on', 3)
        self.display.setToolTip('Home display asks the phone to show the SPN on the home network. Roaming hide asks it to hide the SPN on other networks.')
        form.addRow('SPN display condition', self.display)
        self.gate(self.display, Capability.WRITE_SPN, panel)
        actions = QHBoxLayout()
        actions.addStretch()
        self.body.addLayout(actions)
        self.queue_button = self.action(actions, 'Queue identity changes', self._queue, primary=True)
        ctx.subscribe('snapshot', self._refresh)
        ctx.subscribe('card', lambda info: self._clear() if info is None else None)
        if ctx.snapshot():
            self._refresh(ctx.snapshot())

    def _clear(self):
        for edit in self.fields.values():
            edit.clear()
            edit.setPlaceholderText('Leave blank to keep current value')
        self.display.setCurrentIndex(0)

    def _refresh(self, snapshot):
        for key, ef in [('imsi', 'IMSI'), ('msisdn', 'MSISDN'), ('spn', 'SPN'), ('acc', 'ACC'), ('mnc_length', 'AD'), ('iccid', 'ICCID')]:
            value = next((v for p, v in snapshot.files.items() if p.endswith('/EF.' + ef)), None)
            try:
                summary = (value.raw if key == 'acc' else file_summary(value)) if value else 'Unavailable'
                if key == 'spn' and value and not value.error:
                    summary = decode_public_file(value)['spn']
            except (ValueError, KeyError, TypeError):
                summary = 'Cannot decode'
            self.fields[key].setPlaceholderText('Current: ' + str(summary))

    def _queue(self):
        values = {key: edit.text().strip() for key, edit in self.fields.items() if edit.isEnabled() and edit.text().strip()}
        if 'acc' in values:
            try:
                if len(values['acc']) != 4:
                    raise ValueError
                values['acc'] = int(values['acc'], 16)
            except ValueError:
                self.ctx.notify('ACC must contain exactly four hexadecimal digits.', 'warn')
                return
        if 'mnc_length' in values:
            if values['mnc_length'] not in {'2', '3'}:
                self.ctx.notify('MNC length must be 2 or 3.', 'warn')
                return
            values['mnc_length'] = int(values['mnc_length'])
        if self.display.isEnabled() and self.display.currentData() is not None:
            values['spn_display'] = self.display.currentData()
        if not values:
            self.ctx.notify('Enter a value to change.', 'warn')
            return
        self.plan('identity', 'plan_identity', **values)


def create_page(ctx: AppContext) -> QWidget:
    """Create subscriber identity editor."""
    return IdentityPage(ctx)
