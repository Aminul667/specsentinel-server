"""Email sending (replaces `utils/email.ts`): aiosmtplib + Jinja2 templates.

Templates live in `notifications/templates/<name>.html` and extend `base.html`.
Use `Notifier` (notifications.service) from other modules. It sends in the background
after the response, so a slow SMTP server never delays a request.
"""

import logging
from dataclasses import dataclass, field
from email.message import EmailMessage
from pathlib import Path
from typing import Any

import aiosmtplib
from jinja2 import Environment, FileSystemLoader, select_autoescape

from app.core.config import Settings, settings

logger = logging.getLogger("app.email")

TEMPLATES_DIR = Path(__file__).parent / "templates"


@dataclass(frozen=True)
class Attachment:
    filename: str
    content: bytes
    mime_type: str = "application/octet-stream"


@dataclass(frozen=True)
class OutgoingEmail:
    to: str
    subject: str
    template_name: str
    context: dict[str, Any]
    text: str  # plain-text fallback for clients that don't render HTML
    attachments: list[Attachment] = field(default_factory=list[Attachment])


class EmailSender:
    def __init__(self, config: Settings) -> None:
        self._config = config
        self._jinja = Environment(
            loader=FileSystemLoader(TEMPLATES_DIR),
            autoescape=select_autoescape(["html"]),
        )

    def render(self, template_name: str, context: dict[str, Any]) -> str:
        template = self._jinja.get_template(f"{template_name}.html")
        return template.render(app_name=self._config.APP_NAME, **context)

    def build_message(self, email: OutgoingEmail) -> EmailMessage:
        message = EmailMessage()
        message["From"] = self._config.SMTP_FROM
        message["To"] = email.to
        message["Subject"] = email.subject
        message.set_content(email.text)
        message.add_alternative(self.render(email.template_name, email.context), subtype="html")
        for attachment in email.attachments:
            maintype, _, subtype = attachment.mime_type.partition("/")
            message.add_attachment(
                attachment.content,
                maintype=maintype,
                subtype=subtype or "octet-stream",
                filename=attachment.filename,
            )
        return message

    async def send(self, email: OutgoingEmail) -> None:
        message = self.build_message(email)
        password = self._config.SMTP_PASSWORD
        await aiosmtplib.send(
            message,
            hostname=self._config.SMTP_HOST,
            port=self._config.SMTP_PORT,
            username=self._config.SMTP_USER,
            password=password.get_secret_value() if password else None,
            use_tls=self._config.SMTP_USE_TLS,
            start_tls=self._config.SMTP_START_TLS,
            timeout=15,
        )
        # Never log the context: it contains one-time tokens
        logger.info("Email sent: template=%s to=%s", email.template_name, email.to)

    async def send_safely(self, email: OutgoingEmail) -> None:
        """For background tasks: log failures instead of raising (the response is already sent)."""
        try:
            await self.send(email)
        except Exception:
            logger.exception("Email failed: template=%s to=%s", email.template_name, email.to)


_email_sender = EmailSender(settings)


def get_email_sender() -> EmailSender:
    """FastAPI dependency. Tests override it with a fake that records emails."""
    return _email_sender
