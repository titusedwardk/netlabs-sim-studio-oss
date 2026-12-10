"""netLabs design tokens, bundled type, icons and the shared Qt style vocabulary."""
from __future__ import annotations

from pathlib import Path
from PySide6.QtCore import QByteArray, Qt, QSize
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QPainter, QPixmap, QPalette
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication, QStyledItemDelegate, QStyleOptionViewItem

ASSETS = Path(__file__).with_name('assets')
# `accent` and `ink` remain the legacy primary/on-primary names used by VaultSwitch.
PALETTES = {
    'light': dict(bg='#F3F4F5', surface='#FFFFFF', raised='#F3F4F5', border='#E3E5E8',
                  text='#14171A', muted='#5B5F64', disabled='#62666C', accent='#0A709F',
                  hover='#075A80', ink='#FFFFFF', signal='#F58634', selection='#E7F1F6',
                  danger='#B3261E', warning='#89420B', ok='#1E6B3A'),
    'dark': dict(bg='#14171A', surface='#1E2328', raised='#2B3036', border='#3E464F',
                 text='#F3F4F5', muted='#B2B9C2', disabled='#B2B9C2', accent='#69BDE5',
                 hover='#8FCDEC', ink='#102431', signal='#FFAD70', selection='#173747',
                 danger='#FF9690', warning='#FFC294', ok='#91D3A6'),
}
CHIPS = {
    'light': dict(ok=('#EAF4ED', '#1E6B3A'), neutral=('#F0F1F3', '#52575D'),
                  info=('#E7F1F6', '#075A80'), warn=('#FFF2E7', '#89420B'),
                  danger=('#FBECEB', '#B3261E'), brand=('#FFE4CE', '#813900')),
    'dark': dict(ok=('#193A29', '#91D3A6'), neutral=('#2B3036', '#C3CAD2'),
                 info=('#173747', '#8ECFED'), warn=('#422D1E', '#FFC294'),
                 danger=('#432827', '#FFAAA4'), brand=('#422D1E', '#FFB77F')),
}


def resolve_mode(mode: str = 'system') -> str:
    if mode == 'system':
        return 'dark' if QApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark else 'light'
    return mode if mode in PALETTES else 'dark'


def load_fonts() -> tuple[str, str]:
    """Register static UI faces and mono fonts once per app, with native fallbacks.

    Qt's QSS weight selection does not instantiate the WOFF2 variation axis.
    Keep the variable source for regeneration, but never register it at runtime.
    """
    app = QApplication.instance()
    if app is None:
        return 'sans-serif', 'monospace'
    cached = app.property('netlabsFontFamilies')
    if cached:
        return tuple(cached)
    families = []
    for name in ('instrument-sans-latin-400.ttf', 'instrument-sans-latin-500.ttf',
                 'instrument-sans-latin-600.ttf', 'instrument-sans-latin-700.ttf',
                 'ibm-plex-mono-latin-400.woff2', 'ibm-plex-mono-latin-500.woff2'):
        font_id = QFontDatabase.addApplicationFont(str(ASSETS / 'fonts' / name))
        families.append(QFontDatabase.applicationFontFamilies(font_id) if font_id >= 0 else [])
    ui = next((f[0] for f in families[:4] if f), QFontDatabase.systemFont(QFontDatabase.SystemFont.GeneralFont).family())
    mono = next((f[0] for f in families[4:] if f), QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont).family())
    font = QFont(ui)
    font.setPixelSize(13)
    app.setFont(font)
    app.setProperty('netlabsFontFamilies', [ui, mono])
    return ui, mono


def logo_pixmap(mode: str = 'light', width: int = 184) -> QPixmap:
    """The complete, un-cropped wordmark, scaled with its original aspect ratio."""
    name = 'netlabs-logo-dark@2x.png' if resolve_mode(mode) == 'dark' else 'netlabs-logo@2x.png'
    pixmap = QPixmap(str(ASSETS / 'brand' / name))
    return pixmap.scaledToWidth(width * 2, Qt.TransformationMode.SmoothTransformation) if not pixmap.isNull() else pixmap


def app_icon() -> QIcon:
    return QIcon(str(ASSETS / 'brand' / 'netlabs-sim-studio.svg'))


def splash_pixmap(mode: str = 'system') -> QPixmap:
    """A full wordmark on a theme-matched plate, at desktop HiDPI resolution."""
    logo = logo_pixmap(mode, 306)
    logo.setDevicePixelRatio(2)
    result = QPixmap(740, 304)
    result.setDevicePixelRatio(2)
    result.fill(QColor(PALETTES[resolve_mode(mode)]['surface']))
    painter = QPainter(result)
    painter.drawPixmap(32, 32, logo)
    painter.end()
    return result


def palette(mode: str = 'system') -> QPalette:
    """Native paint paths (progress text, viewports, dialogs) share the QSS tokens."""
    p = PALETTES[resolve_mode(mode)]
    result = QPalette()
    roles = {'Window': 'bg', 'WindowText': 'text', 'Base': 'surface', 'AlternateBase': 'raised',
             'Text': 'text', 'Button': 'surface', 'ButtonText': 'text', 'Highlight': 'accent',
             'HighlightedText': 'ink', 'ToolTipBase': 'raised', 'ToolTipText': 'text',
             'PlaceholderText': 'muted', 'Link': 'accent', 'Light': 'raised', 'Mid': 'border', 'Dark': 'border'}
    for role, token in roles.items():
        result.setColor(getattr(QPalette.ColorRole, role), QColor(p[token]))
    for role in ('WindowText', 'Text', 'ButtonText', 'PlaceholderText'):
        result.setColor(QPalette.ColorGroup.Disabled, getattr(QPalette.ColorRole, role), QColor(p['disabled']))
    return result


def stylesheet(mode: str = 'system') -> str:
    """Complete public vocabulary; page modules only choose semantic properties."""
    mode = resolve_mode(mode)
    p = PALETTES[mode]
    ui, mono = load_fonts()
    tick = (ASSETS / f'check-{mode}.svg').as_posix()
    arrow = (ASSETS / f'chevron-{mode}.svg').as_posix()
    arrow_up = (ASSETS / f'chevron-up-{mode}.svg').as_posix()
    qss = f"""
    QWidget {{ color: {p['text']}; font-family: '{ui}'; font-size: 13px; selection-background-color: {p['accent']}; selection-color: {p['ink']}; }}
    QMainWindow, QDialog, QScrollArea, QWidget#page {{ background: {p['bg']}; }}
    QFrame#panel, QWidget#header, QWidget#sidebar {{ background: {p['surface']}; border: 1px solid {p['border']}; border-radius: 10px; }}
    QLabel {{ background: transparent; border: none; }}
    QLabel#title {{ font-size: 26px; font-weight: 700; }}
    QLabel#brand, QLabel#studioBrand {{ font-size: 20px; font-weight: 700; color: {p['text']}; }}
    QLabel#subtitle, QLabel#muted, QLabel[role="help"], QLabel[role="kv-key"], QLabel[role="stat-label"] {{ color: {p['muted']}; }}
    QLabel#section {{ font-size: 16px; font-weight: 600; }}
    QLabel[role="kv-key"] {{ font-weight: 600; }}
    QLabel[role="eyebrow"] {{ font-size: 10px; font-weight: 700; color: {p['muted']}; letter-spacing: 1px; }}
    QLabel[role="stat-value"] {{ font-size: 30px; font-weight: 700; color: {p['accent']}; }}
    QLabel[role="stat-label"], QLabel[role="help"] {{ font-size: 12px; }}
    QLabel[role="kv-value"] {{ font-weight: 500; }}
    QLabel[role="mono"], QLabel[hex="true"], QLineEdit[hex="true"], QPlainTextEdit[hex="true"], QPlainTextEdit {{ font-family: '{mono}'; }}
    QLabel#vaultStatus {{ font-size: 22px; font-weight: 600; }}
    QLabel#summaryValue {{ font-size: 18px; font-weight: 400; color: {p['text']}; }}
    QLabel#warning {{ color: {p['warning']}; background: {CHIPS[mode]['warn'][0]}; padding: 10px 12px; border-radius: 6px; }}
    QLabel#danger {{ color: {p['danger']}; font-weight: 600; }}
    QLabel#pass {{ color: {p['ok']}; font-size: 32px; font-weight: 700; }}
    QLabel#fail {{ color: {p['danger']}; font-size: 32px; font-weight: 700; }}
    QPushButton, QPushButton[variant="secondary"], QToolButton {{ background: {p['surface']}; border: 1px solid {p['border']}; border-radius: 6px; padding: 8px 14px; min-height: 18px; font-weight: 500; }}
    QPushButton:hover, QToolButton:hover {{ background: {p['raised']}; border-color: {p['accent']}; }}
    QPushButton:pressed, QToolButton:pressed {{ background: {p['selection']}; }}
    QPushButton[variant="ghost"] {{ background: transparent; border-color: transparent; color: {p['accent']}; }}
    QPushButton[variant="ghost"]:hover {{ background: {p['selection']}; }}
    QPushButton[variant="danger"], QPushButton[destructive="true"] {{ color: {p['danger']}; border-color: {p['danger']}; }}
    QPushButton#primary, QPushButton[primary="true"], QPushButton[variant="primary"] {{ background: {p['accent']}; color: {p['ink']}; border-color: {p['accent']}; font-weight: 600; }}
    QPushButton#primary:hover, QPushButton[primary="true"]:hover, QPushButton[variant="primary"]:hover {{ background: {p['hover']}; border-color: {p['hover']}; }}
    QPushButton:disabled, QToolButton:disabled, QPushButton#primary:disabled, QPushButton[primary="true"]:disabled, QPushButton[variant="primary"]:disabled, QPushButton[variant="danger"]:disabled, QPushButton[variant="ghost"]:disabled {{ background: {p['raised']}; color: {p['disabled']}; border: 1px solid {p['border']}; }}
    QWidget:disabled {{ color: {p['disabled']}; }}
    QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit, QTextEdit {{ background: {p['surface']}; border: 1px solid {p['border']}; border-radius: 6px; padding: 7px 9px; min-height: 18px; }}
    QLineEdit, QPlainTextEdit, QTextEdit {{ placeholder-text-color: {p['muted']}; }}
    QLineEdit:hover, QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover {{ border-color: {p['muted']}; }}
    QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QPlainTextEdit:focus, QTextEdit:focus {{ border: 2px solid {p['accent']}; padding: 6px 8px; }}
    QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QPlainTextEdit:disabled, QTextEdit:disabled {{ background: {p['raised']}; color: {p['disabled']}; border-color: {p['border']}; }}
    QComboBox {{ padding-right: 28px; }}
    QComboBox::drop-down {{ width: 26px; border: none; }}
    QComboBox::down-arrow {{ image: url("{arrow}"); width: 12px; height: 12px; }}
    QComboBox QAbstractItemView {{ background: {p['surface']}; color: {p['text']}; selection-background-color: {p['selection']}; selection-color: {p['text']}; padding: 4px; }}
    QSpinBox::up-button, QDoubleSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::down-button {{ background: {p['raised']}; border: none; width: 18px; }}
    QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{ image: url("{arrow_up}"); width: 10px; height: 10px; }}
    QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{ image: url("{arrow}"); width: 10px; height: 10px; }}
    QGroupBox {{ background: {p['surface']}; border: 1px solid {p['border']}; border-radius: 8px; margin-top: 18px; padding: 20px 16px 16px; font-weight: 600; }}
    QGroupBox::title {{ subcontrol-origin: margin; left: 16px; padding: 0 4px; }}
    QCheckBox, QRadioButton {{ spacing: 8px; background: transparent; }}
    QCheckBox::indicator, QAbstractItemView::indicator, QGroupBox::indicator, QRadioButton::indicator {{ width: 16px; height: 16px; border: 1px solid {p['muted']}; border-radius: 4px; background: {p['surface']}; }}
    QRadioButton::indicator {{ border-radius: 8px; }}
    QCheckBox::indicator:checked, QAbstractItemView::indicator:checked, QGroupBox::indicator:checked, QRadioButton::indicator:checked {{ background: {p['accent']}; border-color: {p['accent']}; image: url("{tick}"); }}
    QCheckBox::indicator:disabled, QAbstractItemView::indicator:disabled, QGroupBox::indicator:disabled, QRadioButton::indicator:disabled {{ border-color: {p['border']}; background: {p['raised']}; }}
    QCheckBox::indicator:checked:disabled, QAbstractItemView::indicator:checked:disabled, QGroupBox::indicator:checked:disabled, QRadioButton::indicator:checked:disabled {{ background: {p['muted']}; border-color: {p['muted']}; }}
    QCheckBox:focus, QRadioButton:focus {{ color: {p['accent']}; }}
    QCheckBox::indicator:focus, QRadioButton::indicator:focus {{ border: 2px solid {p['accent']}; }}
    QAbstractItemView, QTableView, QTableWidget, QListWidget, QTreeWidget {{ background: {p['surface']}; alternate-background-color: {p['raised']}; border: 1px solid {p['border']}; border-radius: 6px; gridline-color: {p['border']}; selection-background-color: {p['selection']}; selection-color: {p['text']}; outline: none; }}
    QAbstractItemView::item:selected {{ background: {p['selection']}; color: {p['text']}; }}
    QAbstractItemView:focus {{ border-color: {p['accent']}; }}
    QAbstractItemView::item:focus {{ border: 1px solid {p['accent']}; }}
    QHeaderView, QAbstractScrollArea::corner, QTableCornerButton {{ background: {p['raised']}; border: none; }}
    QHeaderView::section {{ background: {p['raised']}; color: {p['muted']}; border: none; border-bottom: 1px solid {p['border']}; padding: 9px 10px; font-size: 12px; font-weight: 600; }}
    QTableCornerButton::section {{ background: {p['raised']}; border: none; }}
    QListWidget#navigation {{ border: none; outline: none; background: transparent; }}
    QListWidget#navigation::item {{ padding: 4px 8px; margin: 0; border-left: 3px solid transparent; border-radius: 4px; }}
    QListWidget#navigation::item:hover {{ background: {p['raised']}; }}
    QListWidget#navigation::item:selected {{ background: {p['selection']}; color: {p['accent']}; border-left: 3px solid {p['signal']}; }}
    QListWidget#servicesList::item {{ min-height: 20px; padding: 2px 4px; }}
    QTabWidget::pane {{ border: 1px solid {p['border']}; background: {p['surface']}; border-radius: 6px; }}
    QTabBar::tab {{ background: {p['raised']}; color: {p['muted']}; padding: 9px 16px; border-bottom: 2px solid transparent; }}
    QTabBar::tab:selected {{ color: {p['accent']}; background: {p['surface']}; border-bottom-color: {p['accent']}; }}
    QTabBar::tab:focus {{ border-bottom: 2px solid {p['accent']}; }}
    QMenuBar, QMenu {{ background: {p['surface']}; color: {p['text']}; }}
    QMenu {{ border: 1px solid {p['border']}; padding: 4px; }}
    QMenu::item {{ padding: 7px 24px; border-radius: 4px; }}
    QMenu::item:selected, QMenuBar::item:selected {{ background: {p['selection']}; color: {p['text']}; }}
    QMenu::separator {{ height: 1px; background: {p['border']}; margin: 4px 8px; }}
    QMessageBox QLabel#qt_msgbox_label, QInputDialog QLabel {{ font-size: 16px; font-weight: 600; }}
    QMessageBox QPushButton:default, QInputDialog QPushButton:default {{ background: {p['accent']}; color: {p['ink']}; border-color: {p['accent']}; }}
    QProgressBar {{ color: {p['text']}; background: {p['raised']}; border: 1px solid {p['border']}; border-radius: 4px; text-align: center; min-height: 8px; }}
    QProgressBar::chunk {{ background: {p['selection']}; border-radius: 3px; }}
    QScrollArea {{ border: none; background: transparent; }}
    QScrollBar:vertical {{ background: {p['bg']}; width: 10px; margin: 0; }}
    QScrollBar::handle:vertical {{ background: {p['border']}; min-height: 28px; border-radius: 4px; }}
    QScrollBar:horizontal {{ background: {p['bg']}; height: 10px; margin: 0; }}
    QScrollBar::handle:horizontal {{ background: {p['border']}; min-width: 28px; border-radius: 4px; }}
    QScrollBar::handle:hover {{ background: {p['muted']}; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
    QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
    QToolTip {{ background: {p['raised']}; color: {p['text']}; border: 1px solid {p['border']}; border-radius: 4px; padding: 8px; }}
    QStatusBar, QLabel#statusText {{ color: {p['muted']}; font-size: 12px; background: transparent; }}
    QLabel#pendingCount {{ background: {p['signal']}; color: #14171A; border-radius: 10px; font-size: 11px; font-weight: 700; padding: 0 5px; }}
    QPushButton#pendingButton {{ padding-right: 38px; }}
    QPushButton#aboutButton {{ min-height: 14px; padding: 4px 10px; font-size: 12px; }}
    """
    aliases = {'ok': ['QLabel#updatedBadge', 'QLabel#available'],
               'neutral': ['QLabel#chip', 'QLabel#notUpdatedBadge'],
               'warn': ['QLabel#unavailable'], 'danger': ['QLabel#rejectBadge']}
    for kind, (background, foreground) in CHIPS[mode].items():
        selectors = [f'QLabel[chip="{kind}"]', f'QPushButton[chip="{kind}"]'] + aliases.get(kind, [])
        # Explicit semantic properties take precedence over legacy ID aliases.
        selectors += [f'{alias}[chip="{kind}"]' for names in aliases.values() for alias in names]
        qss += f"\n{', '.join(selectors)} {{ background: {background}; color: {foreground}; padding: 5px 9px; border: 1px solid transparent; border-radius: 6px; font-size: 12px; font-weight: 600; }}"
        if kind in {'info', 'warn', 'danger', 'brand'}:
            # Brand callouts use primary blue; orange belongs to compact brand
            # chips, count badges and the active navigation marker.
            callout_bg, callout_fg = CHIPS[mode]['info'] if kind == 'brand' else (background, foreground)
            qss += f'\nQFrame[tone="{kind}"], QFrame#panel[tone="{kind}"] {{ background: {callout_bg}; border: 1px solid {p["border"]}; border-left: 3px solid {callout_fg}; border-radius: 6px; }}'
            qss += f'\nQFrame[tone="{kind}"] QLabel[role="help"] {{ color: {callout_fg}; }}'
    # A stat may carry a semantic chip; keep the full stat hierarchy, not the
    # 12 px chip typography. Headings always retain neutral section styling.
    qss += '\nQLabel[role="stat-value"][chip] { font-size: 30px; }'
    qss += f'\nQLabel#section {{ color: {p["text"]}; }}'
    qss += '\nQPushButton[chip] { min-height: 24px; }'
    # Apply after chip/variant borders. Blue-on-blue cannot indicate keyboard
    # focus on a filled primary; use the contrasting on-primary token there.
    qss += f'\nQPushButton:focus, QToolButton:focus {{ border: 2px solid {p["accent"]}; padding: 7px 13px; }}'
    qss += f'\nQPushButton[chip]:focus {{ border: 2px solid {p["accent"]}; padding: 4px 8px; }}'
    qss += f'\nQPushButton#primary:focus, QPushButton[primary="true"]:focus, QPushButton[variant="primary"]:focus {{ border: 2px solid {p["ink"]}; padding: 7px 13px; }}'
    return qss


class NavigationDelegate(QStyledItemDelegate):
    """Compact section eyebrows, keeping the navigation row/page mapping intact."""
    HEADER_TOP = 10
    HEADER_HEIGHT = 31
    ROW_HEIGHT = 29
    header_colour = QColor(PALETTES['dark']['muted'])

    def sizeHint(self, option, index):
        return QSize(180, self.ROW_HEIGHT + (self.HEADER_HEIGHT if index.data(Qt.ItemDataRole.UserRole) else 0))

    def paint(self, painter, option, index):
        item = QStyleOptionViewItem(option)
        section = index.data(Qt.ItemDataRole.UserRole)
        if section:
            painter.save()
            font = QFont(option.font)
            font.setPixelSize(10)
            font.setBold(True)
            font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.8)
            painter.setFont(font)
            painter.setPen(self.header_colour)
            painter.drawText(option.rect.adjusted(11, self.HEADER_TOP, 0, 0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop, section.upper())
            painter.restore()
            item.rect.adjust(0, self.HEADER_HEIGHT, 0, 0)
        super().paint(painter, item, index)


DRAWINGS = {
    'card': '<rect x="5" y="3" width="14" height="18" rx="2"/><path d="M8 9h8v8H8zM12 9v8M8 13h8"/>',
    'overview': '<path d="M3 3h8v8H3zM15 3h6v8h-6zM3 15h8v6H3zM15 15h6v6h-6z"/>',
    'network': '<circle cx="12" cy="5" r="2"/><circle cx="5" cy="19" r="2"/><circle cx="19" cy="19" r="2"/><path d="M11 7 6 17M13 7l5 10M7 19h10"/>',
    'key': '<circle cx="8" cy="9" r="5"/><path d="m12 13 8 8m-3-3 3-3m-6 0 3-3"/>',
    'settings': '<circle cx="12" cy="12" r="4"/><path d="M12 2v4m0 12v4M2 12h4m12 0h4M5 5l3 3m8 8 3 3M5 19l3-3M16 8l3-3"/>',
    'files': '<path d="M4 3h10l6 6v12H4zM14 3v6h6M8 13h8M8 17h6"/>',
    'shield': '<path d="m12 3 8 3v6c0 5-8 9-8 9s-8-4-8-9V6zM8 12l3 3 5-6"/>',
    'deploy': '<path d="M4 15v6h16v-6M12 16V3m-5 5 5-5 5 5"/>',
    'terminal': '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="m7 9 3 3-3 3m6 0h4"/>',
}


def icon(name: str, colour: str = '#0A709F') -> QIcon:
    """Locally rendered vector icons, tinted from the active palette by the shell."""
    drawing = DRAWINGS.get(name, DRAWINGS['files'])
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{colour}" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">{drawing}</svg>'
    pix = QPixmap(48, 48)
    pix.fill(QColor('transparent'))
    painter = QPainter(pix)
    QSvgRenderer(QByteArray(svg.encode())).render(painter)
    painter.end()
    return QIcon(pix)
