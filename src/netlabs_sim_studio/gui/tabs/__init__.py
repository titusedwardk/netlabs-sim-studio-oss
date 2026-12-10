"""Known tab registry. Optional ops modules can arrive independently."""
from __future__ import annotations

from importlib import import_module
from types import ModuleType

MODULE_NAMES = (
    'card_tab', 'overview_tab', 'identity_tab', 'network_tab', 'auth_tab',
    'aka_tab', 'services_tab', 'isim_tab', 'fiveg_tab', 'pins_tab',
    'core_tab', 'batch_tab', 'vault_tab', 'expert_tab', 'settings_tab',
)

# One host-owned order keeps independently delivered tabs in their workflow groups.
SECTIONS = (
    ('Card', ('Card', 'Overview')),
    ('Program', ('Identity', 'Network', 'Authentication', 'Services', 'ISIM', '5G / SUCI', 'PINs')),
    ('Verify & deploy', ('AKA test', 'Core network', 'Batch')),
    ('Tools', ('Vault', 'Expert', 'Settings')),
)
TAB_ORDER = {title: n for n, title in enumerate(title for _, titles in SECTIONS for title in titles)}


def load_tabs(names: tuple[str, ...] = MODULE_NAMES) -> list[ModuleType]:
    """Load tabs in workflow order; suppress only a genuinely missing tab module."""
    modules = []
    for name in names:
        qualified = f'{__name__}.{name}'
        try:
            module = import_module(qualified)
        except ModuleNotFoundError as exc:
            if exc.name != qualified:
                raise
            continue
        modules.append(module)
    return sorted(modules, key=lambda module: (TAB_ORDER.get(module.TITLE, len(TAB_ORDER)), module.ORDER))
