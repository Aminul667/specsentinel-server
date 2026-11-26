"""Send one of every email template to your SMTP server, to see how they look.

    uv run poe emails            # to preview@example.com
    uv run poe emails you@x.com  # to another address

Meant for Mailpit (docker compose): open http://localhost:8026. With a real SMTP
server in .env these are real emails, so use your own address.
"""

import asyncio
import sys

from app.core.config import settings
from app.modules.notifications.email import EmailSender, OutgoingEmail
from app.modules.notifications.service import digest_email, frontend_link


def _samples(to: str) -> list[OutgoingEmail]:
    return [
        OutgoingEmail(
            to=to,
            subject=f"[Preview] Verify your email for {settings.APP_NAME}",
            template_name="verify_email",
            context={
                "name": "Ann",
                "link": frontend_link("/verify-email", token="preview-token"),
                "expires_hours": settings.EMAIL_VERIFY_TOKEN_EXPIRE_HOURS,
            },
            text="Preview of the verification email.",
        ),
        OutgoingEmail(
            to=to,
            subject=f"[Preview] Reset your {settings.APP_NAME} password",
            template_name="reset_password",
            context={
                "name": "Ann",
                "link": frontend_link("/reset-password", token="preview-token"),
                "expires_minutes": settings.PASSWORD_RESET_TOKEN_EXPIRE_MINUTES,
            },
            text="Preview of the password reset email.",
        ),
        OutgoingEmail(
            to=to,
            subject=f"[Preview] You already have a {settings.APP_NAME} account",
            template_name="account_exists",
            context={
                "name": "Ann",
                "login_link": frontend_link("/login"),
                "reset_link": frontend_link("/forgot-password"),
            },
            text="Preview of the account-exists email.",
        ),
        OutgoingEmail(
            to=to,
            subject=f"[Preview] Ann invited you to SPEC-1001-PPK on {settings.APP_NAME}",
            template_name="invitation",
            context={
                "inviter": "Ann",
                "place": "SPEC-1001-PPK",
                "role": "reviewer",
                "email": to,
                "link": frontend_link("/invitations/preview-token"),
                "expires_hours": settings.INVITATION_EXPIRE_HOURS,
            },
            text="Preview of the invitation email.",
        ),
        OutgoingEmail(
            to=to,
            subject="Ann asked you to review SPEC-1001-PPK-v2",
            template_name="review_requested",
            context={
                "name": "Ben",
                "submitter": "Ann",
                "label": "SPEC-1001-PPK-v2",
                "change_note": "Adds WT; fixes the EVID derivation for dosing records.",
                "link": frontend_link("/specs/preview/versions/2"),
            },
            text="Preview of the review request email.",
        ),
        OutgoingEmail(
            to=to,
            subject=f"Ann asked you to review SPEC-1001-PPK-v2 on {settings.APP_NAME}",
            template_name="review_invitation",
            context={
                "submitter": "Ann",
                "label": "SPEC-1001-PPK-v2",
                "change_note": "Adds WT; fixes the EVID derivation for dosing records.",
                "email": to,
                "link": frontend_link("/invitations/preview-token"),
                "expires_hours": settings.INVITATION_EXPIRE_HOURS,
            },
            text="Preview of the review invitation email.",
        ),
        OutgoingEmail(
            to=to,
            subject="Ann mentioned you on SPEC-1001-PPK-v2",
            template_name="comment_mention",
            context={
                "name": "Ben",
                "author": "Ann",
                "label": "SPEC-1001-PPK-v2",
                "target": "row 3 (EVID), Derivation",
                "body": "@Ben is 4 right for other events?",
                "link": frontend_link("/specs/preview/versions/2", thread="preview"),
            },
            text="Preview of the mention email.",
        ),
        digest_email(
            to=to,
            name="Ben",
            items=[
                (
                    "Ann mentioned you on SPEC-1001-PPK-v2",
                    "@Ben is 4 right for other events?",
                    "/specs/preview/versions/2?thread=a",
                ),
                (
                    "Ed mentioned you on SPEC-1002-ER-v1",
                    "@Ben can you check the units?",
                    "/specs/preview/versions/1?thread=b",
                ),
            ],
        ),
        OutgoingEmail(
            to=to,
            subject="Ann assigned you as QC programmer on SPEC-1001-PPK-v2",
            template_name="assigned",
            context={
                "name": "Ben",
                "assigner": "Ann",
                "role": "QC programmer",
                "label": "SPEC-1001-PPK-v2",
                "link": frontend_link("/specs/preview/versions/2/workspace"),
            },
            text="Preview of the assignment email.",
        ),
        OutgoingEmail(
            to=to,
            subject="Ben requested changes to SPEC-1001-PPK-v2",
            template_name="review_decided",
            context={
                "name": "Ann",
                "reviewer": "Ben",
                "label": "SPEC-1001-PPK-v2",
                "approved": False,
                "comment": "EVID should be 1 for every dosing record.",
                "link": frontend_link("/specs/preview/versions/2"),
            },
            text="Preview of the review decision email.",
        ),
    ]


async def main() -> None:
    to = sys.argv[1] if len(sys.argv) > 1 else "preview@example.com"
    sender = EmailSender(settings)
    for email in _samples(to):
        await sender.send(email)
        print(f"Sent {email.template_name} to {to}")


if __name__ == "__main__":
    asyncio.run(main())
