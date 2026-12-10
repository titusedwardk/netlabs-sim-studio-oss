"""5G SUCI provisioning with explicit private/public key separation."""
from __future__ import annotations

from netlabs_sim_studio.api import AppContext
from PySide6.QtCore import Qt
import importlib
import json
from PySide6.QtWidgets import QComboBox, QLabel, QCheckBox, QWidget, QVBoxLayout, QHBoxLayout, QFrame
from netlabs_sim_studio.api import Capability
from ..widgets import Page, field, json_editor, FormLayout as QFormLayout

TITLE, ORDER = '5G / SUCI', 90


class FivegPage(Page):
    def __init__(self, ctx):
        super().__init__(ctx, '5G / SUCI', 'SUCI conceals the subscriber identity with the home network public key. Keep the private key in the core’s protected key store.')
        self.body.setSpacing(12)
        empty = self.panel('SUCI support')
        self.empty_card = empty.parentWidget()
        self.empty_card.setProperty('tone', 'info')
        self.empty_title = empty.itemAt(0).widget()
        self.empty = QLabel()
        self.empty.setProperty('role', 'help')
        self.empty.setWordWrap(True)
        empty.addWidget(self.empty)
        self.controls = QWidget()
        inner = QVBoxLayout(self.controls)
        inner.setContentsMargins(0, 0, 0, 0)
        inner.setSpacing(12)
        self.body.addWidget(self.controls)

        columns = QHBoxLayout()
        columns.setSpacing(12)
        left_column, right_column = QVBoxLayout(), QVBoxLayout()
        left_column.setSpacing(12)
        right_column.setSpacing(12)
        left_column.setAlignment(Qt.AlignmentFlag.AlignTop)
        right_column.setAlignment(Qt.AlignmentFlag.AlignTop)
        columns.addLayout(left_column, 1)
        columns.addLayout(right_column, 1)
        inner.addLayout(columns)

        def section(title, column=left_column):
            layout = self.panel(title)
            column.addWidget(layout.parentWidget())
            return layout

        schemes = section('Protection schemes')
        cards = QHBoxLayout()
        cards.setSpacing(12)
        for title, description in [('Profile A', 'X25519 · 32-byte public key'), ('Profile B', 'secp256r1 · 33-byte compressed public key')]:
            frame = QFrame()
            frame.setObjectName('panel')
            card = QVBoxLayout(frame)
            heading = QLabel(title)
            heading.setObjectName('section')
            card.addWidget(heading)
            help_text = QLabel(description)
            help_text.setWordWrap(True)
            help_text.setObjectName('muted')
            card.addWidget(help_text)
            cards.addWidget(frame, 1)
        schemes.addLayout(cards)
        key = section('Home network key management')
        form = QFormLayout()
        form.setSpacing(12)
        key.addLayout(form)
        self.profile = QComboBox()
        self.profile.addItems(['A', 'B'])
        self.profile.setMaximumWidth(160)
        form.addRow('Protection profile', self.profile)
        self.public = field(form, 'Public key (hex)', hex=True, tip='Import a home-network PUBLIC key only. Private keys are never written to the card.')
        self.private = field(form, 'Private key for core', secret=True, hex=True, tip='Copy directly to the core’s protected key store. Cleared when the card is removed.')
        self.private.setReadOnly(True)
        self.show_private = QCheckBox('Reveal generated private key')
        self.show_private.toggled.connect(lambda checked: self.private.setEchoMode(self.private.EchoMode.Normal if checked else self.private.EchoMode.Password))
        form.addRow('', self.show_private)
        self.key_id = field(form, 'Public key identifier', '1', tip='An integer 0–255 matching the home-network key identifier in your core.')
        self.key_id.setMaximumWidth(160)
        actions = QHBoxLayout()
        self.action(actions, 'Generate key pair', self._generate).setProperty('variant', 'secondary')
        actions.addStretch()
        self.action(actions, 'Use public key below', self._use_public).setProperty('variant', 'secondary')
        key.addLayout(actions)
        configuration = section('Card configuration', right_column)
        routing = QFormLayout()
        routing.setSpacing(12)
        self.routing = field(routing, 'Routing indicator', '0000', tip='Up to four decimal digits used to route the concealed identity.')
        self.routing.setMaximumWidth(160)
        configuration.addLayout(routing)
        self.by_usim = QCheckBox('USIM computes SUCI (otherwise the phone computes it)')
        configuration.addWidget(self.by_usim)
        row = QVBoxLayout()
        row.setSpacing(12)
        left, right = QVBoxLayout(), QVBoxLayout()
        left.addWidget(QLabel('Protection schemes · JSON list'))
        self.schemes = json_editor(left, [], height=96)
        right.addWidget(QLabel('Home network public keys · JSON list'))
        self.keys = json_editor(right, [], height=96)
        for editor in (self.schemes, self.keys):
            editor.setProperty('hex', True)
            editor.setMaximumHeight(120)
        row.addLayout(left, 1)
        row.addLayout(right, 1)
        configuration.addLayout(row)
        queue = QHBoxLayout()
        queue.addStretch()
        self.action(queue, 'Queue SUCI configuration', self._queue, primary=True).setProperty('variant', 'primary')
        configuration.addLayout(queue)
        self.gate(self.controls, Capability.WRITE_SUCI, inner)
        for frame in self.findChildren(QFrame, 'panel'):
            frame.layout().setContentsMargins(20, 20, 20, 20)
            frame.layout().setSpacing(12)
        ctx.subscribe('card', self._card)
        self._card(ctx.session().info if ctx.session() else None)

    def _card(self, info):
        supported = bool(info and info.has_df_5gs)
        self.empty_card.setVisible(not supported)
        self.controls.setVisible(supported)
        self.empty_title.setText('Read a card to check SUCI support' if info is None else 'DF.5GS is not available on this card')
        self.empty.setText('Connect and read a card on the Card page to see its 5G identity protection options.' if info is None else
                           'This card has no DF.5GS; the phone sends a null-scheme SUCI. The subscriber identity is not concealed by a home-network public key.\n\nUse a sysmoISIM-SJA5 card to configure Profile A or B protection, home-network public keys and the routing indicator. DF.5GS cannot be added to an SJA2 card.')
        if info is None:
            self.public.clear()
            self.private.clear()
            self.show_private.setChecked(False)
            self.keys.setPlainText('[]')
            self.schemes.setPlainText('[]')

    def _generate(self):
        profile = self.profile.currentText()
        session = self.ctx.session()
        def done(pair):
            if self.ctx.session() is not session:
                return
            private, public = pair
            self.private.setText(private)
            self.public.setText(public)
            self.ctx.notify('Key pair generated. Keep the private key in the core’s protected key store.')
        self.ctx.run(lambda: importlib.import_module('netlabs_sim_studio.crypto.suci').generate_hn_keypair(profile), done, lambda _: self.ctx.notify('Could not generate the key pair. Check crypto package availability.', 'error'), 'Generating home-network keys…')

    def _use_public(self):
        try:
            key_id = int(self.key_id.text())
            public = self.public.text().strip()
            if not 0 <= key_id <= 255 or len(bytes.fromhex(public)) != (32 if self.profile.currentText() == 'A' else 33):
                raise ValueError()
        except ValueError:
            self.ctx.notify('Use a key identifier 0–255 and a 32-byte Profile A or 33-byte compressed Profile B public key.', 'warn')
            return
        self.keys.setPlainText(json.dumps([{'hnet_pubkey_identifier': key_id, 'hnet_pubkey': public}], indent=2))
        self.schemes.setPlainText(json.dumps([{'priority': 0, 'identifier': 1 if self.profile.currentText() == 'A' else 2, 'key_index': 1}], indent=2))

    def _queue(self):
        try:
            schemes, keys = json.loads(self.schemes.toPlainText()), json.loads(self.keys.toPlainText())
            if not isinstance(schemes, list) or not isinstance(keys, list):
                raise ValueError()
            if any('priv' in str(key).lower() for entry in keys if isinstance(entry, dict) for key in entry):
                self.ctx.notify('Remove private keys. Only public home-network keys belong on the card.', 'warn')
                return
        except ValueError:
            self.ctx.notify('Protection schemes and home network keys must be JSON lists.', 'warn')
            return
        self.plan('fiveg', 'plan_suci', protection_schemes=schemes, hn_keys=keys, routing_indicator=self.routing.text().strip(), suci_by_usim=self.by_usim.isChecked())


def create_page(ctx: AppContext) -> QWidget:
    """Create 5G SUCI editor."""
    return FivegPage(ctx)
