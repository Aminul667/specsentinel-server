"""Every email renders with the shared layout and an embedded logo. No database needed."""

from email.message import EmailMessage

import pytest

from app.core.config import settings
from app.modules.notifications.email import EmailSender, OutgoingEmail
from app.modules.notifications.email_theme import EMAIL_COLORS, LOGO_CID

SAMPLES = {
    "verify_email": {
        "name": "Ann",
        "link": "http://frontend.test/verify-email?token=abc",
        "expires_hours": 24,
    },
    "reset_password": {
        "name": "Ann",
        "link": "http://frontend.test/reset-password?token=abc",
        "expires_minutes": 60,
    },
    "account_exists": {
        "name": "Ann",
        "login_link": "http://frontend.test/login",
        "reset_link": "http://frontend.test/forgot-password",
    },
    "invitation": {
        "inviter": "Ann",
        "place": "SPEC-1001-PPK",
        "role": "reviewer",
        "email": "ben@example.com",
        "link": "http://frontend.test/invitations/abc",
        "expires_hours": 72,
    },
    "review_requested": {
        "name": "Ben",
        "submitter": "Ann",
        "label": "SPEC-1001-PPK-v2",
        "change_note": "Adds WT",
        "link": "http://frontend.test/specs/s1/versions/2",
    },
    "review_invitation": {
        "submitter": "Ann",
        "label": "SPEC-1001-PPK-v2",
        "change_note": "Adds WT",
        "email": "ben@example.com",
        "link": "http://frontend.test/invitations/abc",
        "expires_hours": 72,
    },
    "comment_mention": {
        "name": "Ben",
        "author": "Ann",
        "label": "SPEC-1001-PPK-v2",
        "target": "row 3 (EVID), Derivation",
        "body": "@Ben is 4 right?",
        "link": "http://frontend.test/specs/s1/versions/2?thread=t1",
    },
    "digest": {
        "name": "Ben",
        "count": 2,
        "items": [
            {"title": "Ann mentioned you", "body": "@Ben check", "link": "http://f.test/a"},
            {"title": "Ed mentioned you", "body": None, "link": "http://f.test/b"},
        ],
        "app_link": "http://frontend.test/dashboard",
    },
    "assigned": {
        "name": "Ben",
        "assigner": "Ann",
        "role": "QC programmer",
        "label": "SPEC-1001-PPK-v2",
        "link": "http://frontend.test/specs/s1/versions/2/workspace",
    },
    "review_decided": {
        "name": "Ann",
        "reviewer": "Ben",
        "label": "SPEC-1001-PPK-v2",
        "approved": True,
        "comment": "Looks good",
        "link": "http://frontend.test/specs/s1/versions/2",
    },
}


def _build(template: str) -> EmailMessage:
    sender = EmailSender(settings)
    return sender.build_message(
        OutgoingEmail(
            to="ann@example.com",
            subject="Test",
            template_name=template,
            context=SAMPLES[template],
            text="Plain-text version",
        )
    )


@pytest.mark.parametrize("template", list(SAMPLES))
def test_email_uses_shared_layout(template: str) -> None:
    message = _build(template)
    html_part = message.get_body(preferencelist=("html",))
    assert isinstance(html_part, EmailMessage)
    html = html_part.get_content()

    assert f'src="cid:{LOGO_CID}"' in html  # header logo
    assert EMAIL_COLORS["primary"] in html  # header and button colour
    assert EMAIL_COLORS["footer"] in html  # footer band
    assert "The SpecSentinel team" in html  # sign-off
    assert "{{" not in html  # nothing left unrendered
    assert "{%" not in html


@pytest.mark.parametrize("template", list(SAMPLES))
def test_logo_is_embedded_and_plain_text_kept(template: str) -> None:
    message = _build(template)
    images = [part for part in message.walk() if part.get_content_type() == "image/png"]
    assert len(images) == 1
    assert images[0]["Content-ID"] == f"<{LOGO_CID}>"

    text_part = message.get_body(preferencelist=("plain",))
    assert isinstance(text_part, EmailMessage)
    assert text_part.get_content().strip() == "Plain-text version"


def test_links_are_html_escaped() -> None:
    sender = EmailSender(settings)
    html = sender.render(
        "verify_email",
        {"name": "<script>", "link": "http://x.test/?a=1&b=2", "expires_hours": 24},
    )
    assert "<script>" not in html
    assert "a=1&amp;b=2" in html
