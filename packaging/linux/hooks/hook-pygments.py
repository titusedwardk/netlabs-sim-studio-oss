"""Rich/cmd2 need Python/JSON/shell highlighting, not every language lexer."""
from PyInstaller.utils.hooks import collect_submodules

hiddenimports = [
    "pygments.lexers.python", "pygments.lexers.data", "pygments.lexers.shell",
    "pygments.lexers.special", "pygments.formatters.terminal",
    "pygments.formatters.terminal256", "pygments.formatters.html",
] + collect_submodules("pygments.styles")
