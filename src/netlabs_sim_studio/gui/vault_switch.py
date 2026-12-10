"""A painted power switch retaining Qt's native checkbox accessibility and keys."""
from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Property, QEasingCurve, QPropertyAnimation, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QApplication, QCheckBox

from .theme import PALETTES


class VaultSwitch(QCheckBox):
    """Large ON/OFF pill; Tab focuses it and Space toggles the checked state."""

    def __init__(self, theme: Callable[[], str], parent=None):
        super().__init__('Credential vault', parent)
        self._theme = theme
        self._position = 0.0
        self.setAccessibleName('Credential vault')
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(self.sizeHint())
        self.animation = QPropertyAnimation(self, b'position', self)
        self.animation.setDuration(180)
        self.animation.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self.toggled.connect(self._animate)

    def sizeHint(self):
        return QSize(116, 56)

    def hitButton(self, point):
        return self.rect().contains(point)

    def _get_position(self):
        return self._position

    def _set_position(self, value):
        self._position = value
        self.update()

    position = Property(float, _get_position, _set_position)

    def _animate(self, checked):
        self.animation.stop()
        self.animation.setStartValue(self._position)
        self.animation.setEndValue(1.0 if checked else 0.0)
        self.animation.start()

    def sync(self, checked: bool):
        """Reflect backend state without emitting another user action."""
        previous = self.blockSignals(True)
        self.setChecked(checked)
        self.blockSignals(previous)
        self._animate(checked)

    def paintEvent(self, event):
        mode = self._theme()
        if mode == 'system':
            mode = 'dark' if QApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark else 'light'
        colours = PALETTES.get(mode, PALETTES['dark'])
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(0.5)
        track = QRectF(self.rect()).adjusted(5, 5, -5, -5)
        if self.hasFocus():
            painter.setPen(QPen(QColor(colours['accent']), 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(track.adjusted(-4, -4, 4, 4), 27, 27)
        painter.setPen(QPen(QColor(colours['accent'] if self.isChecked() else colours['muted']), 1.5))
        painter.setBrush(QColor(colours['accent'] if self.isChecked() else colours['raised']))
        painter.drawRoundedRect(track, 23, 23)
        font = self.font()
        font.setPixelSize(14)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor(colours['ink'] if self.isChecked() else colours['text']))
        label = QRectF(track.left() + (5 if self.isChecked() else 43), track.top(), 58, track.height())
        painter.drawText(label, Qt.AlignmentFlag.AlignCenter, 'ON' if self.isChecked() else 'OFF')
        diameter = track.height() - 10
        left = track.left() + 5 + self._position * (track.width() - diameter - 10)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(colours['ink'] if self.isChecked() else colours['muted']))
        painter.drawEllipse(QRectF(left, track.top() + 5, diameter, diameter))
