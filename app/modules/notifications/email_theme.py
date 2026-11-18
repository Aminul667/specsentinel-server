"""Colours and fonts for every email.

Email clients (Outlook, Gmail…) don't support CSS variables or `oklch()`, so emails
use plain hex. Each value is the light-mode hex equivalent of a token in the
client's `src/app/globals.css` ("Clinical Teal"). When a token changes there, update
the matching value here so emails and the app stay the same colour.
"""

from typing import Final

EMAIL_COLORS: Final[dict[str, str]] = {
    # globals.css token        → used for
    "page": "#eef5f5",  # --muted            → background around the email
    "surface": "#ffffff",  # --card             → email body
    "text": "#0e1b1f",  # --foreground       → headlines, strong text
    "muted": "#57666a",  # --muted-foreground → body text, captions
    "border": "#dae3e4",  # --border           → dividers
    "primary": "#00797e",  # --primary          → header, buttons, links, eyebrow
    "on_primary": "#f8fdfd",  # --primary-foreground → text on header/buttons
    "tip_bg": "#e0f7f7",  # --accent           → tip box background
    "tip_text": "#004d51",  # --accent-foreground → tip box text
    "footer": "#00484c",  # --secondary-foreground → footer band
    "on_footer": "#f8fdfd",  # --primary-foreground → footer text
    "danger": "#cc2827",  # --destructive      → warnings in emails
}

# Web fonts don't load reliably in email; use each platform's system font.
EMAIL_FONT: Final[str] = (
    "-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif"
)

# Content-ID of the logo embedded in every email (referenced as src="cid:...")
LOGO_CID: Final[str] = "specsentinel-logo"
