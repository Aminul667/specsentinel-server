"""Colours and fonts of exported files: the app's brand colours, as hex without '#'."""

from typing import Final

from app.modules.notifications.email_theme import EMAIL_COLORS

# Office files want "RRGGBB"; the hex values themselves live in one place (email_theme.py)
COLORS: Final[dict[str, str]] = {
    name: EMAIL_COLORS[name].removeprefix("#").upper()
    for name in ("primary", "on_primary", "muted", "border", "danger")
}
CODE_FONT: Final[str] = "Consolas"
