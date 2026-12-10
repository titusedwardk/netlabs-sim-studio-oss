"""Authentication configuration; secret values never enter settings or logs."""
from __future__ import annotations

from netlabs_sim_studio.api import AppContext
from PySide6.QtWidgets import QWidget
import importlib
from copy import deepcopy
from dataclasses import replace
from PySide6.QtWidgets import QComboBox, QRadioButton, QHBoxLayout, QPushButton, QCheckBox, QLabel, QVBoxLayout
from netlabs_sim_studio.api import Capability, CardSecrets
from ..widgets import field, FormLayout as QFormLayout
from ..presentation import StudioPage as Page, label
from ..auth_parameters import AuthParameters

TITLE, ORDER = 'Authentication', 50
ALGORITHMS = [('Milenage', 'milenage'), ('XOR', 'xor'), ('TUAK', 'tuak'), ('COMP128 v1 (2G)', 'comp128v1'), ('COMP128 v2 (2G)', 'comp128v2'), ('COMP128 v3 (2G)', 'comp128v3')]


class AuthPage(Page):
    def __init__(self, ctx):
        super().__init__(ctx, 'Authentication', 'Program only test credentials that match your private network core. Secret values stay masked in review and audit logs.')
        panel = self.panel('Key material & algorithm')
        panel.addWidget(label('Use the same algorithm and credentials in the card and the private network core.', role='help', name='muted'))
        form = QFormLayout()
        form.setSpacing(12)
        panel.addLayout(form)
        self.algorithm = QComboBox()
        self.algorithm.setMaximumWidth(560)
        self.algorithm.setToolTip('The authentication calculation used by both the card and the network core.')
        form.addRow('Algorithm', self.algorithm)
        self.gate(self.algorithm, Capability.SELECT_ALGORITHM, panel)
        self.k = field(form, 'K / Ki', secret=True, hex=True, tip='Subscriber authentication key, normally 16 bytes (32 hex digits).')
        self.k.setPlaceholderText('Subscriber key · 32 hexadecimal digits')
        self.gate(self.k, Capability.WRITE_AUTH_KEYS, panel)
        self.opc_radio, self.op_radio = QRadioButton('OPc'), QRadioButton('OP')
        self.opc_radio.setChecked(True)
        self.opc_radio.setToolTip('Operator constant derived for this subscriber key.')
        self.op_radio.setToolTip('Shared operator constant; the subscriber-specific OPc is derived from K and OP.')
        choices = QHBoxLayout()
        choices.addWidget(self.opc_radio)
        choices.addWidget(self.op_radio)
        choices.addStretch()
        form.addRow('Operator parameter', choices)
        self.operator = field(form, 'OP / OPc (hex)', secret=True, hex=True, tip='OP is the operator constant; OPc is derived for this subscriber key.')
        self.gate(self.operator, Capability.WRITE_AUTH_KEYS, panel)
        self.show_keys = QCheckBox('Show typed key material')
        self.show_keys.toggled.connect(self._show)
        panel.addWidget(self.show_keys)
        buttons = QHBoxLayout()
        self.generate = QPushButton('Generate K')
        self.generate.setProperty('variant', 'secondary')
        self.generate.clicked.connect(self._generate)
        self.derive = QPushButton('Derive OPc from K + OP')
        self.derive.setProperty('variant', 'secondary')
        self.derive.clicked.connect(self._derive)
        buttons.addWidget(self.generate)
        buttons.addWidget(self.derive)
        buttons.addStretch()
        panel.addLayout(buttons)
        self.gate(self.generate, Capability.WRITE_AUTH_KEYS, panel)
        self.gate(self.derive, Capability.WRITE_AUTH_KEYS, panel)
        vault_buttons = QHBoxLayout()
        self.fill, self.save = QPushButton('Fill from vault'), QPushButton('Save to vault')
        self.fill.setProperty('variant', 'ghost')
        self.save.setProperty('variant', 'ghost')
        self.fill.clicked.connect(self._fill)
        self.save.clicked.connect(self._save)
        vault_buttons.addWidget(self.fill)
        vault_buttons.addWidget(self.save)
        vault_buttons.addStretch()
        panel.addLayout(vault_buttons)
        advanced_panel = self.panel('Advanced parameters')
        advanced = QPushButton('Show advanced parameters')
        advanced.setProperty('variant', 'ghost')
        advanced.setCheckable(True)
        advanced.setChecked(False)
        self.advanced = advanced
        advanced_panel.addWidget(advanced)
        self.advanced_contents = QWidget()
        extra = QVBoxLayout(self.advanced_contents)
        extra.setContentsMargins(0, 0, 0, 0)
        extra.setSpacing(12)
        advanced_panel.addWidget(self.advanced_contents)
        self.advanced_contents.hide()
        advanced.toggled.connect(self.advanced_contents.setVisible)
        advanced.toggled.connect(lambda on: advanced.setText('Hide advanced parameters' if on else 'Show advanced parameters'))
        self.current_status = QLabel('Verify ADM, then read the card’s current settings. Nothing secret is saved in snapshots.')
        self.current_status.setWordWrap(True)
        self.current_status.setObjectName('muted')
        self.current_status.setProperty('role', 'help')
        extra.addWidget(self.current_status)
        self.load_button = QPushButton('Read current authentication parameters')
        self.load_button.setProperty('variant', 'secondary')
        self.load_button.clicked.connect(self._load_current)
        extra.addWidget(self.load_button)
        self.parameters = AuthParameters()
        extra.addWidget(self.parameters)
        # JSON is an explicit fallback; these names remain available for integrations.
        self.constants = self.parameters.constants_json
        self.sqn = self.parameters.sqn_json
        self.tuak = self.parameters.tuak_json
        advanced_form = QFormLayout()
        extra.addLayout(advanced_form)
        self.res = QComboBox()
        self.res.setToolTip('RES length in bytes for programming. AKA vector controls use bits.')
        advanced_form.addRow('RES length (bytes)', self.res)
        self.algorithm.currentIndexChanged.connect(self._algorithm_changed)
        self.working_snapshot = None
        self.queue_button = self.action(panel, 'Queue key change', self._queue, Capability.WRITE_AUTH_KEYS, primary=True)
        ctx.subscribe('card', self._refresh)
        ctx.subscribe('adm', self._adm_changed)
        ctx.subscribe('snapshot', self._snapshot_changed)
        ctx.subscribe('vault', lambda _: self._vault())
        self._refresh(ctx.session().info if ctx.session() else None)

    def _snapshot_changed(self, snapshot):
        self.working_snapshot = None
        if self.ctx.adm.verified and snapshot.profile_id in ('sysmo-sja2', 'sysmo-sja5'):
            self._load_current()

    def _adm_changed(self, status):
        if status.verified:
            self._load_current()
        else:
            self.working_snapshot = None
            self.current_status.setText('Verify ADM before reading current authentication parameters.')

    def _show(self, on):
        from PySide6.QtWidgets import QLineEdit
        for edit in (self.k, self.operator):
            edit.setEchoMode(QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password)

    def _refresh(self, info):
        self.working_snapshot = None
        self.parameters.clear_current()
        self.algorithm.clear()
        # The shared API has no algorithm-list query: explicit documented profile support.
        supported = {'sysmo-sja2': {'milenage', 'xor', 'comp128v1', 'comp128v2', 'comp128v3'}, 'sysmo-sja5': {'milenage', 'xor', 'tuak', 'comp128v1', 'comp128v2', 'comp128v3'}}.get(info.profile_id if info else '', set())
        for name, key in ALGORITHMS:
            if key in supported:
                self.algorithm.addItem(name, key)
        if not supported:
            self.algorithm.addItem('Algorithm writes unavailable', None)
            self.advanced.setChecked(False)
        self.advanced.setEnabled(bool(supported))
        if info is None:
            self.show_keys.setChecked(False)
            self.working_snapshot = None
            self.k.clear()
            self.operator.clear()
            self.constants.setPlainText('{}')
            self.sqn.setPlainText('{}')
            self.tuak.setPlainText('{}')
        self._algorithm_changed()
        self._vault()

    def _algorithm_changed(self, *_):
        algorithm = self.algorithm.currentData()
        self.res.clear()
        self.res.addItem("Keep current length", None)
        for length in {"milenage": (4, 8), "xor": (4, 16), "tuak": (4, 8, 16, 32)}.get(algorithm, (4,)):
            self.res.addItem(str(length), length)
        self.parameters.edit_constants.setEnabled(algorithm == "milenage")
        self.parameters.reset_button.setEnabled(algorithm == "milenage")
        self.parameters.edit_tuak.setEnabled(algorithm == "tuak")
        self.parameters.edit_tuak.setVisible(algorithm == "tuak")
        for control in (self.parameters.edit_constants, self.parameters.reset_button, self.parameters.constant_controls):
            control.setVisible(algorithm == 'milenage')
        if algorithm != "milenage":
            self.parameters.edit_constants.setChecked(False)
        if algorithm != "tuak":
            self.parameters.edit_tuak.setChecked(False)
        self.operator.setEnabled(algorithm in ("milenage", "tuak"))
        self.derive.setEnabled(algorithm in ("milenage", "tuak"))
        self.derive.setText('Derive TOPc from K + TOP' if algorithm == 'tuak' else 'Derive OPc from K + OP')
        self.operator.setPlaceholderText("32-byte TOP / TOPc" if algorithm == "tuak" else "16-byte OP / OPc")

    def _load_current(self):
        session, snapshot = self.ctx.session(), self.ctx.snapshot()
        if not session or not snapshot or not self.ctx.adm.verified:
            self.ctx.notify("Verify ADM before reading authentication parameters.", "warn")
            return
        def read():
            working = deepcopy(snapshot)
            for path in snapshot.files:
                if path.endswith(("EF.MILENAGE_CFG", "EF.USIM_SQN", "EF.USIM_AUTH_KEY")):
                    value = session.read_file(path)
                    if not value.error:
                        working.files[path] = value
            return working
        def done(working):
            if self.ctx.session() is not session or self.ctx.snapshot() is not snapshot:
                return
            self.working_snapshot = working
            from pySim.sysmocom_sja2 import EF_MILENAGE_CFG, EF_USIM_SQN, EF_USIM_AUTH_KEY
            def data(suffix, ef):
                value = next((v for p, v in working.files.items() if p.endswith(suffix) and v.raw), None)
                return ef.decode_hex(value.raw) if value else None
            try:
                key = data("EF.USIM_AUTH_KEY", EF_USIM_AUTH_KEY())
                constants = data("EF.MILENAGE_CFG", EF_MILENAGE_CFG())
                self.parameters.load(constants, data("EF.USIM_SQN", EF_USIM_SQN()), key)
                if key:
                    self.algorithm.setCurrentIndex(max(0, self.algorithm.findData(key["cfg"]["algorithm"])))
                    length = key.get("tuak_cfg", {}).get("res_size", 0) // 8 or (4 if key["cfg"].get("only_4bytes_res_in_3g") else 16 if key["cfg"]["algorithm"] == "xor" else 8)
                    self.res.setItemText(0, f"Keep current ({length} bytes)")
                    self.ctx.emit("auth-config", {"algorithm": key["cfg"]["algorithm"], "res_len": length * 8,
                                                 "tuak_cfg": key.get("tuak_cfg"), "iterations": key.get("num_of_keccak_iterations", 1),
                                                 "milenage_constants": constants or {}})
                self.current_status.setText("Current card values loaded in memory. 3GPP defaults are shown beside the Milenage values.")
            except Exception:
                self.current_status.setText("The card’s authentication settings could not be decoded.")
        self.ctx.run(read, done, lambda _: self.ctx.notify("Could not read current authentication parameters.", "error"), "Reading authentication parameters…")

    def _vault(self):
        available = self.ctx.vault().unlocked and self.ctx.session() is not None
        self.fill.setEnabled(available)
        self.save.setEnabled(available)

    def _generate(self):
        session = self.ctx.session()
        self.ctx.run(lambda: importlib.import_module('netlabs_sim_studio.crypto.keys').random_key(16), lambda key: self.k.setText(key) if self.ctx.session() is session else None, busy_text='Generating key…')

    def _derive(self):
        k, op = self.k.text().strip(), self.operator.text().strip()
        algorithm = self.algorithm.currentData()
        session = self.ctx.session()
        def done(value):
            if self.ctx.session() is not session:
                return
            self.operator.setText(value.hex() if isinstance(value, bytes) else value)
            self.opc_radio.setChecked(True)
        def derive():
            if algorithm == 'tuak':
                return importlib.import_module('netlabs_sim_studio.crypto.tuak').derive_topc(k, op)
            return importlib.import_module('netlabs_sim_studio.crypto.milenage').derive_opc(k, op)
        self.ctx.run(derive, done, lambda _: self.ctx.notify('Cannot derive the operator key. Check K and OP / TOP lengths for this algorithm.', 'error'), 'Deriving operator key…')

    def _fill(self):
        try:
            secrets = self.ctx.vault().get(self.ctx.session().info.iccid)
            if secrets:
                self.k.setText(secrets.ki or '')
                self.operator.setText(secrets.opc or secrets.op or '')
                self.opc_radio.setChecked(bool(secrets.opc))
                self.op_radio.setChecked(not bool(secrets.opc))
                index = self.algorithm.findData(secrets.algorithm)
                if index >= 0:
                    self.algorithm.setCurrentIndex(index)
        except Exception:
            self.ctx.notify('Unlock the vault before loading credentials.', 'error')

    def _save(self):
        try:
            iccid = self.ctx.session().info.iccid
            existing = self.ctx.vault().get(iccid) or CardSecrets(iccid)
            self.ctx.vault().put(replace(existing, ki=self.k.text().strip(), opc=self.operator.text().strip() if self.opc_radio.isChecked() else None, op=self.operator.text().strip() if self.op_radio.isChecked() else None, algorithm=self.algorithm.currentData()))
            self.ctx.notify('Credentials saved to the encrypted vault.')
        except Exception:
            self.ctx.notify('Could not save credentials. Check the vault is unlocked.', 'error')

    def _queue(self):
        session, snapshot = self.ctx.session(), self.ctx.snapshot()
        if session is None or snapshot is None:
            return
        try:
            constants, sqn, tuak = self.parameters.values() if self.advanced.isChecked() else (None, None, None)
        except (ValueError, TypeError):
            self.ctx.notify('Check advanced parameter values and JSON object syntax.', 'warn')
            return
        kwargs = dict(profile_id=session.info.profile_id, algorithm=self.algorithm.currentData(), k=self.k.text().strip(),
                      milenage_constants=constants, sqn_config=sqn, tuak_params=tuak,
                      res_len=self.res.currentData() if self.advanced.isChecked() else None)
        if kwargs['algorithm'] in ('milenage', 'tuak'):
            kwargs['opc' if self.opc_radio.isChecked() else 'op'] = self.operator.text().strip()
        if constants is None and sqn is None and tuak is None and kwargs['res_len'] is None and self.working_snapshot is None:
            self.plan('auth', 'plan_auth', **kwargs)
            return
        def build():
            working = deepcopy(snapshot)
            # Refresh only the required advanced files. Never publish or persist
            # this working snapshot through the ordinary Context snapshot event.
            for path in snapshot.files:
                if path.endswith(('EF.MILENAGE_CFG', 'EF.USIM_SQN', 'EF.USIM_AUTH_KEY')):
                    value = session.read_file(path)
                    if not value.error:
                        working.files[path] = value
            return importlib.import_module('netlabs_sim_studio.plans.auth').plan_auth(working, **kwargs)
        def done(plan):
            if self.ctx.session() is session and self.ctx.snapshot() is snapshot:
                self.ctx.queue(plan)
        self.ctx.run(build, done, lambda _: self.ctx.notify('Authentication plan failed. Verify ADM and check the parameter values and key lengths.', 'error'), 'Preparing authentication changes…')


def create_page(ctx: AppContext) -> QWidget:
    """Create authentication editor."""
    return AuthPage(ctx)
