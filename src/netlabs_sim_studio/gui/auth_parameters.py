"""Typed editors for pySim's sysmocom authentication configuration layouts."""
from __future__ import annotations

import json
from typing import Any
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QGridLayout, QLabel,
                               QSpinBox, QLineEdit, QCheckBox, QPushButton, QComboBox)
from .widgets import field, json_editor, FormLayout as QFormLayout
from .presentation import label
from netlabs_sim_studio.crypto.milenage import DEFAULT_R, DEFAULT_C


class AuthParameters(QWidget):
    """Edit explicit parameter groups while preserving unedited card configuration."""
    def __init__(self) -> None:
        super().__init__()
        self._json_active = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        self.json_mode = QCheckBox('Use JSON editor')
        self.json_mode.setToolTip('Optional structured input for advanced settings. Only the parameter groups you enter will change.')
        layout.addWidget(self.json_mode)
        self.forms = QWidget()
        forms = QVBoxLayout(self.forms)
        forms.setContentsMargins(0, 0, 0, 0)
        forms.setSpacing(12)
        self.edit_constants = QCheckBox('Change Milenage constants')
        forms.addWidget(self.edit_constants)
        self.constant_controls = QWidget()
        grid = QGridLayout(self.constant_controls)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(8)
        for col in range(1, 4):
            grid.setColumnStretch(col, 1)
        for col, name in enumerate(('Constant', 'New value', 'Current on card', '3GPP default')):
            grid.addWidget(label(name, role='stat-label', name='muted'), 0, col)
        self.rotations: dict[str, QSpinBox] = {}
        self.constants: dict[str, QLineEdit] = {}
        self.current_constants: dict[str, QLabel] = {}
        for i in range(1, 6):
            rotation = QSpinBox()
            rotation.setRange(0, 127)
            rotation.setSuffix(' bits')
            rotation.setValue(DEFAULT_R[i - 1])
            self.rotations[f'r{i}'] = rotation
            grid.addWidget(label(f'R{i}', role='mono'), i, 0)
            grid.addWidget(rotation, i, 1)
            grid.addWidget(label(str(DEFAULT_R[i - 1]) + ' bits', role='mono'), i, 3)
            constant = QLineEdit(DEFAULT_C[i - 1].hex())
            constant.setProperty('hex', True)
            constant.setToolTip('A 128-bit Milenage constant: exactly 32 hexadecimal digits.')
            self.constants[f'c{i}'] = constant
            grid.addWidget(label(f'C{i}', role='mono'), i + 5, 0)
            grid.addWidget(constant, i + 5, 1)
            default = label(DEFAULT_C[i - 1].hex(), role='mono')
            grid.addWidget(default, i + 5, 3)
            for key, row in ((f'r{i}', i), (f'c{i}', i + 5)):
                current = label('Not read', role='mono')
                self.current_constants[key] = current
                grid.addWidget(current, row, 2)
        self.reset_button = QPushButton('Reset to standard')
        self.reset_button.setProperty('variant', 'secondary')
        self.reset_button.setToolTip('Fill the 3GPP R1–R5 and C1–C5 values. Queue and review to write them to the card.')
        self.reset_button.clicked.connect(self.reset_standard)
        forms.addWidget(self.reset_button)
        forms.addWidget(self.constant_controls)
        self.constant_controls.setEnabled(False)
        self.edit_constants.toggled.connect(self.constant_controls.setEnabled)
        self.edit_sqn = QCheckBox('Change SQN configuration')
        self.edit_sqn.setToolTip('Sequence Number freshness and replay checks from EF.USIM_SQN.')
        forms.addWidget(self.edit_sqn)
        self.sqn_controls = QWidget()
        sqn_form = QFormLayout(self.sqn_controls)
        self.flags: dict[str, QCheckBox] = {}
        labels = {'skip_next_sqn_check': 'Skip next SQN check', 'delta_max_check': 'Check maximum SQN delta',
                  'age_limit_check': 'Check age limit', 'sqn_check': 'Enable SQN checking',
                  'dont_clear_amf_for_macs': 'Keep AMF for MAC-S (nonstandard)',
                  'aus_concealed': 'Conceal AUTS sequence number', 'autn_concealed': 'Conceal AUTN sequence number'}
        for key, title in labels.items():
            check = QCheckBox(title)
            self.flags[key] = check
            sqn_form.addRow(check)
        self.ind_len = QSpinBox()
        self.ind_len.setRange(0, 5)
        self.ind_len.setToolTip('Number of index bits. The card has 2^IND_LEN freshness counters; changing layout requires exactly that many counters.')
        sqn_form.addRow('IND length (bits)', self.ind_len)
        self.delta_max = field(sqn_form, 'Maximum SQN delta', tip='Unsigned 48-bit integer; decimal or 0x hexadecimal.')
        self.age_limit = field(sqn_form, 'SQN age limit', tip='Unsigned 48-bit integer; decimal or 0x hexadecimal.')
        self.freshness = field(sqn_form, 'Freshness counters', tip='Comma-separated unsigned 48-bit integers; exactly 2^IND_LEN counters. Existing counters are loaded from the card.')
        forms.addWidget(self.sqn_controls)
        self.sqn_controls.setEnabled(False)
        self.edit_sqn.toggled.connect(self.sqn_controls.setEnabled)
        self.sqn_controls.hide()
        self.edit_sqn.toggled.connect(self.sqn_controls.setVisible)
        self.edit_tuak = QCheckBox('Change TUAK parameters (SJA5)')
        forms.addWidget(self.edit_tuak)
        self.tuak_controls = QWidget()
        tuak_form = QFormLayout(self.tuak_controls)
        self.mac = QComboBox()
        self.mac.addItems(['64', '128', '256'])
        tuak_form.addRow('MAC size (bits)', self.mac)
        self.ck_ik = QComboBox()
        self.ck_ik.addItems(['128', '256'])
        tuak_form.addRow('CK / IK size (bits)', self.ck_ik)
        self.iterations = QSpinBox()
        self.iterations.setRange(1, 255)
        tuak_form.addRow('Keccak iterations', self.iterations)
        forms.addWidget(self.tuak_controls)
        self.tuak_controls.setEnabled(False)
        self.edit_tuak.toggled.connect(self.tuak_controls.setEnabled)
        self.tuak_controls.hide()
        self.edit_tuak.toggled.connect(self.tuak_controls.setVisible)
        layout.addWidget(self.forms)
        self.json_controls = QWidget()
        extra = QVBoxLayout(self.json_controls)
        extra.addWidget(label('Milenage constants', name='section'))
        self.constants_json = json_editor(extra, {})
        extra.addWidget(label('Sequence number configuration', name='section'))
        self.sqn_json = json_editor(extra, {})
        extra.addWidget(label('TUAK parameters', name='section'))
        self.tuak_json = json_editor(extra, {})
        layout.addWidget(self.json_controls)
        self.json_controls.hide()
        self.json_mode.toggled.connect(self._mode)

    def clear_current(self) -> None:
        """Forget values from the previous card or verified session."""
        for current in self.current_constants.values():
            current.setText('Not read')
        for check in (self.edit_constants, self.edit_sqn, self.edit_tuak):
            check.setChecked(False)

    def _mode(self, on: bool) -> None:
        if on:
            constants, sqn, tuak = self.values()
            for edit, value in ((self.constants_json, constants), (self.sqn_json, sqn), (self.tuak_json, tuak)):
                edit.setPlainText(json.dumps(value or {}, indent=2))
        self._json_active = on
        self.forms.setVisible(not on)
        self.json_controls.setVisible(on)

    def reset_standard(self) -> None:
        """Fill the published 3GPP Milenage constants, requiring review before apply."""
        for i in range(1, 6):
            self.rotations[f'r{i}'].setValue(DEFAULT_R[i - 1])
            self.constants[f'c{i}'].setText(DEFAULT_C[i - 1].hex())
        self.edit_constants.setChecked(True)

    def load(self, constants: dict[str, Any] | None, sqn: dict[str, Any] | None,
             key_config: dict[str, Any] | None) -> None:
        """Show the current card values without retaining subscriber key material."""
        if constants:
            for key, spin in self.rotations.items():
                spin.setValue(constants[key])
                self.current_constants[key].setText(f'{constants[key]} bits')
            for key, edit in self.constants.items():
                value = constants[key]
                edit.setText(value.hex() if isinstance(value, bytes) else value)
                self.current_constants[key].setText(edit.text())
        if sqn:
            for key, check in self.flags.items():
                group = 'flag1' if key in sqn['flag1'] else 'flag2'
                check.setChecked(sqn[group][key])
            self.ind_len.setValue(sqn['flag1']['ind_len'])
            self.delta_max.setText(str(sqn['delta_max']))
            self.age_limit.setText(str(sqn['age_limit']))
            self.freshness.setText(', '.join(map(str, sqn['freshness'])))
        if key_config and key_config.get('tuak_cfg'):
            config = key_config['tuak_cfg']
            self.mac.setCurrentText(str(config['mac_size']))
            self.ck_ik.setCurrentText(str(config['ck_and_ik_size']))
            self.iterations.setValue(key_config['num_of_keccak_iterations'])

    def values(self) -> tuple[dict | None, dict | None, dict | None]:
        """Return selected partial planner dictionaries; validate all integer/hex input."""
        if self._json_active:
            values = [json.loads(edit.toPlainText()) for edit in (self.constants_json, self.sqn_json, self.tuak_json)]
            if any(not isinstance(v, dict) for v in values):
                raise ValueError('Advanced parameters must be JSON objects.')
            return tuple(v or None for v in values)
        constants = None
        if self.edit_constants.isChecked():
            constants = {key: spin.value() for key, spin in self.rotations.items()}
            for key, edit in self.constants.items():
                raw = bytes.fromhex(edit.text().strip())
                if len(raw) != 16:
                    raise ValueError('Each Milenage C constant must contain 16 bytes.')
                constants[key] = raw.hex()
        sqn = None
        if self.edit_sqn.isChecked():
            number = lambda text: int(text.strip(), 16 if text.strip().lower().startswith('0x') else 10)
            sqn = {'flag1': {k: self.flags[k].isChecked() for k in ('skip_next_sqn_check', 'delta_max_check', 'age_limit_check', 'sqn_check')},
                   'flag2': {k: self.flags[k].isChecked() for k in ('dont_clear_amf_for_macs', 'aus_concealed', 'autn_concealed')},
                   'delta_max': number(self.delta_max.text()), 'age_limit': number(self.age_limit.text()),
                   'freshness': [number(v) for v in self.freshness.text().split(',')]}
            sqn['flag1']['ind_len'] = self.ind_len.value()
        tuak = ({'mac_size': int(self.mac.currentText()), 'ck_and_ik_size': int(self.ck_ik.currentText()),
                 'num_of_keccak_iterations': self.iterations.value()} if self.edit_tuak.isChecked() else None)
        return constants, sqn, tuak
