"""One method per kind of email. Each builds the links and queues the email to send
after the response.

    async def signup(..., notifier: NotifierDep): notifier.verification_email(...)
"""

from typing import Annotated
from urllib.parse import urlencode

from fastapi import BackgroundTasks, Depends

from app.core.config import settings
from app.modules.notifications.email import EmailSender, OutgoingEmail, get_email_sender


def frontend_link(path: str, **query: str) -> str:
    url = f"{settings.FRONTEND_URL}{path}"
    return f"{url}?{urlencode(query)}" if query else url


def digest_email(*, to: str, name: str, items: list[tuple[str, str | None, str]]) -> OutgoingEmail:
    """One email with several notifications: (title, body, app path) each, oldest first."""
    entries = [
        {"title": title, "body": body, "link": frontend_link(path)} for title, body, path in items
    ]
    count = len(entries)
    lines = "\n\n".join(
        f"{e['title']}\n{e['body'] + chr(10) if e['body'] else ''}{e['link']}" for e in entries
    )
    return OutgoingEmail(
        to=to,
        subject=f"{count} {'update' if count == 1 else 'updates'} on {settings.APP_NAME}",
        template_name="digest",
        context={
            "name": name,
            "count": count,
            "items": entries,
            "app_link": frontend_link("/dashboard"),
        },
        text=f"Hi {name}, here's what happened since your last digest:\n\n{lines}",
    )


class Notifier:
    def __init__(self, background: BackgroundTasks, sender: EmailSender) -> None:
        self._background = background
        self._sender = sender

    def _queue(self, email: OutgoingEmail) -> None:
        self._background.add_task(self._sender.send_safely, email)

    def verification_email(
        self, *, to: str, name: str, token: str, next_path: str | None = None
    ) -> None:
        """`next_path`: a frontend path to continue to after verifying (e.g. an invitation)."""
        link = frontend_link(
            "/verify-email", token=token, **({"next": next_path} if next_path else {})
        )
        hours = settings.EMAIL_VERIFY_TOKEN_EXPIRE_HOURS
        self._queue(
            OutgoingEmail(
                to=to,
                subject=f"Verify your email for {settings.APP_NAME}",
                template_name="verify_email",
                context={"name": name, "link": link, "expires_hours": hours},
                text=f"Hi {name},\n\nVerify your email address: {link}\n\n"
                f"This link expires in {hours} hours.",
            )
        )

    def password_reset_email(self, *, to: str, name: str, token: str) -> None:
        link = frontend_link("/reset-password", token=token)
        minutes = settings.PASSWORD_RESET_TOKEN_EXPIRE_MINUTES
        self._queue(
            OutgoingEmail(
                to=to,
                subject=f"Reset your {settings.APP_NAME} password",
                template_name="reset_password",
                context={"name": name, "link": link, "expires_minutes": minutes},
                text=f"Hi {name},\n\nReset your password: {link}\n\n"
                f"This link expires in {minutes} minutes. If you didn't ask for this, "
                "you can ignore this email.",
            )
        )

    def invitation_email(self, *, to: str, inviter: str, place: str, role: str, token: str) -> None:
        link = frontend_link(f"/invitations/{token}")
        hours = settings.INVITATION_EXPIRE_HOURS
        self._queue(
            OutgoingEmail(
                to=to,
                subject=f"{inviter} invited you to {place} on {settings.APP_NAME}",
                template_name="invitation",
                context={
                    "inviter": inviter,
                    "place": place,
                    "role": role,
                    "email": to,
                    "link": link,
                    "expires_hours": hours,
                },
                text=f"{inviter} invited you to {place} on {settings.APP_NAME} as {role}.\n\n"
                f"Accept the invitation: {link}\n\n"
                f"It is for {to} only and expires in {hours} hours.",
            )
        )

    def review_invitation_email(
        self, *, to: str, submitter: str, label: str, change_note: str | None, token: str
    ) -> None:
        """A review request to someone without access yet: accepting the invitation (a
        reviewer on this specification) opens the version to review."""
        link = frontend_link(f"/invitations/{token}")
        hours = settings.INVITATION_EXPIRE_HOURS
        note = f"\n\nWhat changed: {change_note}" if change_note else ""
        self._queue(
            OutgoingEmail(
                to=to,
                subject=f"{submitter} asked you to review {label} on {settings.APP_NAME}",
                template_name="review_invitation",
                context={
                    "submitter": submitter,
                    "label": label,
                    "change_note": change_note,
                    "email": to,
                    "link": link,
                    "expires_hours": hours,
                },
                text=f"{submitter} submitted {label} for review on {settings.APP_NAME} and "
                f"invited you as a reviewer.\n\nAccept the invitation and review it: {link}"
                f"{note}\n\nIt is for {to} only and expires in {hours} hours.",
            )
        )

    def comment_mention_email(
        self,
        *,
        to: str,
        name: str,
        author: str,
        label: str,
        target: str,
        body: str,
        path: str,
    ) -> None:
        link = frontend_link(path)
        self._queue(
            OutgoingEmail(
                to=to,
                subject=f"{author} mentioned you on {label}",
                template_name="comment_mention",
                context={
                    "name": name,
                    "author": author,
                    "label": label,
                    "target": target,
                    "body": body,
                    "link": link,
                },
                text=f"Hi {name},\n\n{author} mentioned you in a comment on {label} "
                f"({target}):\n\n{body}\n\nOpen the thread: {link}",
            )
        )

    def review_requested_email(
        self,
        *,
        to: str,
        name: str,
        submitter: str,
        label: str,
        change_note: str | None,
        path: str,
    ) -> None:
        link = frontend_link(path)
        note = f"\n\nWhat changed: {change_note}" if change_note else ""
        self._queue(
            OutgoingEmail(
                to=to,
                subject=f"{submitter} asked you to review {label}",
                template_name="review_requested",
                context={
                    "name": name,
                    "submitter": submitter,
                    "label": label,
                    "change_note": change_note,
                    "link": link,
                },
                text=f"Hi {name},\n\n{submitter} submitted {label} for review and picked you "
                f"as a reviewer. Approve it or request changes: {link}{note}",
            )
        )

    def assigned_email(
        self, *, to: str, name: str, assigner: str, role: str, label: str, path: str
    ) -> None:
        link = frontend_link(path)
        self._queue(
            OutgoingEmail(
                to=to,
                subject=f"{assigner} assigned you as {role} on {label}",
                template_name="assigned",
                context={
                    "name": name,
                    "assigner": assigner,
                    "role": role,
                    "label": label,
                    "link": link,
                },
                text=f"Hi {name},\n\n{assigner} assigned you as {role} on {label}, an approved "
                f"specification. Open your workspace to track each variable: {link}",
            )
        )

    def review_decided_email(
        self,
        *,
        to: str,
        name: str,
        reviewer: str,
        label: str,
        approved: bool,
        comment: str | None,
        path: str,
    ) -> None:
        link = frontend_link(path)
        verb = "approved" if approved else "requested changes to"
        remark = f"\n\n{reviewer}'s comment: {comment}" if comment else ""
        self._queue(
            OutgoingEmail(
                to=to,
                subject=f"{reviewer} {verb} {label}",
                template_name="review_decided",
                context={
                    "name": name,
                    "reviewer": reviewer,
                    "label": label,
                    "approved": approved,
                    "comment": comment,
                    "link": link,
                },
                text=f"Hi {name},\n\n{reviewer} {verb} {label}: {link}{remark}",
            )
        )

    def account_exists_email(self, *, to: str, name: str) -> None:
        login_link = frontend_link("/login")
        reset_link = frontend_link("/forgot-password")
        self._queue(
            OutgoingEmail(
                to=to,
                subject=f"You already have a {settings.APP_NAME} account",
                template_name="account_exists",
                context={"name": name, "login_link": login_link, "reset_link": reset_link},
                text=f"Hi {name},\n\nSomeone tried to sign up with this email, but you "
                f"already have an account.\nSign in: {login_link}\n"
                f"Forgot your password? {reset_link}",
            )
        )


def get_notifier(
    background: BackgroundTasks,
    sender: Annotated[EmailSender, Depends(get_email_sender)],
) -> Notifier:
    return Notifier(background, sender)


NotifierDep = Annotated[Notifier, Depends(get_notifier)]
