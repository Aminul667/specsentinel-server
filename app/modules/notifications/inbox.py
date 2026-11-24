"""In-app notifications (the bell), and when each one is emailed.

Every email except the sign-in ones goes through `notify`: it adds the notification and
emails it according to the user's settings: now, in their next digest, or not at all.
Invitations always email now (the email carries the link to accept).
"""

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import SessionLocal
from app.core.exceptions.app_error import AppError
from app.modules.notifications.email import OutgoingEmail, get_email_sender
from app.modules.notifications.models import Notification, NotificationSettings
from app.modules.notifications.schemas import (
    NotificationList,
    NotificationRead,
    NotificationSettingsRead,
    NotificationSettingsUpdate,
)
from app.modules.notifications.service import digest_email
from app.modules.users.models import User
from app.shared.enums import Delivery, NotificationKind

logger = logging.getLogger("app.notifications")

DEFAULT_SETTINGS = NotificationSettingsRead(
    mention=Delivery.DIGEST,
    review_requested=Delivery.IMMEDIATELY,
    review_decided=Delivery.IMMEDIATELY,
    digest_hours=24,
)
# The kinds people choose for; the others are always emailed now
_SETTING_OF: dict[NotificationKind, str] = {
    NotificationKind.MENTION: "mention",
    NotificationKind.REVIEW_REQUESTED: "review_requested",
    NotificationKind.REVIEW_DECIDED: "review_decided",
}
# Where an invitation notification opens: the dashboard lists invitations to accept
INVITATIONS_PATH = "/dashboard#invitations"
BODY_LENGTH = 500  # of the text kept with a notification (e.g. a long comment)
LIST_LIMIT = 50
DIGEST_CHECK_SECONDS = 300


# --- Settings ----------------------------------------------------------------------------


async def get_settings(db: AsyncSession, user_id: uuid.UUID) -> NotificationSettingsRead:
    row = await db.get(NotificationSettings, user_id)
    if row is None:
        return DEFAULT_SETTINGS
    return NotificationSettingsRead.model_validate(row, from_attributes=True)


async def update_settings(
    db: AsyncSession, user_id: uuid.UUID, data: NotificationSettingsUpdate
) -> NotificationSettingsRead:
    row = await db.get(NotificationSettings, user_id)
    if row is None:
        row = NotificationSettings(user_id=user_id)
        db.add(row)
    for name, value in data.model_dump(by_alias=False).items():
        setattr(row, name, value)
    # Kinds no longer collected for a digest: nothing of theirs waits for one
    no_digest = [
        kind for kind, name in _SETTING_OF.items() if getattr(data, name) != Delivery.DIGEST
    ]
    await db.execute(
        update(Notification)
        .where(
            Notification.user_id == user_id,
            Notification.digest_pending,
            Notification.kind.in_(no_digest),
        )
        .values(digest_pending=False)
    )
    await db.commit()
    return await get_settings(db, user_id)


# --- Adding ------------------------------------------------------------------------------


async def account_for(db: AsyncSession, email: str) -> uuid.UUID | None:
    """The account with this (lowercase) email, if there is one: it gets the notification too."""
    return await db.scalar(select(User.id).where(User.email == email))


async def notify(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    kind: NotificationKind,
    title: str,
    path: str,
    body: str | None = None,
    actor_id: uuid.UUID | None = None,
    send_email: Callable[[], None],
) -> None:
    """Add a notification (the caller commits) and email it per the user's settings:
    `send_email` now, in the next digest, or never."""
    if kind in _SETTING_OF:
        delivery = getattr(await get_settings(db, user_id), _SETTING_OF[kind])
    else:
        delivery = Delivery.IMMEDIATELY
    db.add(
        Notification(
            user_id=user_id,
            kind=kind,
            title=title,
            body=body[:BODY_LENGTH] if body else None,
            path=path,
            actor_id=actor_id,
            digest_pending=delivery == Delivery.DIGEST,
        )
    )
    if delivery == Delivery.IMMEDIATELY:
        send_email()


# --- Reading -----------------------------------------------------------------------------


async def unread_count(db: AsyncSession, user_id: uuid.UUID) -> int:
    count = await db.scalar(
        select(func.count())
        .select_from(Notification)
        .where(Notification.user_id == user_id, Notification.read_at.is_(None))
    )
    return count or 0


async def list_notifications(db: AsyncSession, user_id: uuid.UUID) -> NotificationList:
    rows = (
        await db.execute(
            select(Notification, User.name)
            .outerjoin(User, User.id == Notification.actor_id)
            .where(Notification.user_id == user_id)
            .order_by(Notification.created_at.desc())
            .limit(LIST_LIMIT)
        )
    ).all()
    return NotificationList(
        items=[
            NotificationRead(
                id=notification.id,
                kind=notification.kind,
                title=notification.title,
                body=notification.body,
                path=notification.path,
                actor=actor,
                created_at=notification.created_at,
                read_at=notification.read_at,
            )
            for notification, actor in rows
        ],
        unread_count=await unread_count(db, user_id),
    )


async def mark_read(db: AsyncSession, user_id: uuid.UUID, notification_id: uuid.UUID) -> None:
    notification = await db.get(Notification, notification_id)
    if notification is None or notification.user_id != user_id:
        raise AppError(404, "Notification not found.")
    if notification.read_at is None:
        notification.read_at = datetime.now(UTC)
        notification.digest_pending = False  # seen: no need to email it
        await db.commit()


async def mark_all_read(db: AsyncSession, user_id: uuid.UUID) -> None:
    await db.execute(
        update(Notification)
        .where(Notification.user_id == user_id, Notification.read_at.is_(None))
        .values(read_at=datetime.now(UTC), digest_pending=False)
    )
    await db.commit()


# --- Digests -----------------------------------------------------------------------------


async def send_due_digests(
    db: AsyncSession, send: Callable[[OutgoingEmail], Awaitable[None]], now: datetime
) -> int:
    """Email each user whose oldest unread notification waiting for a digest is older than
    their digest interval, all of those in one email. Returns how many were sent."""
    waiting = (
        await db.execute(
            select(Notification.user_id, func.min(Notification.created_at))
            .where(Notification.digest_pending, Notification.read_at.is_(None))
            .group_by(Notification.user_id)
        )
    ).all()
    sent = 0
    for user_id, oldest in waiting:
        settings = await get_settings(db, user_id)
        if oldest > now - timedelta(hours=settings.digest_hours):
            continue
        # Locked, so two servers never send the same digest
        items = (
            await db.scalars(
                select(Notification)
                .where(
                    Notification.user_id == user_id,
                    Notification.digest_pending,
                    Notification.read_at.is_(None),
                )
                .order_by(Notification.created_at)
                .with_for_update(skip_locked=True)
            )
        ).all()
        user = await db.get(User, user_id)
        if not items or user is None:
            await db.rollback()
            continue
        email = digest_email(
            to=user.email,
            name=user.name,
            items=[(item.title, item.body, item.path) for item in items],
        )
        for item in items:
            item.digest_pending = False
        await db.commit()
        await send(email)
        sent += 1
    return sent


async def run_digests_forever() -> None:
    """Started with the app: sends due digests every few minutes."""
    sender = get_email_sender()
    while True:
        try:
            async with SessionLocal() as db:
                sent = await send_due_digests(db, sender.send_safely, datetime.now(UTC))
            if sent:
                logger.info("Sent %d notification digests", sent)
        except Exception:
            logger.exception("Sending notification digests failed")
        await asyncio.sleep(DIGEST_CHECK_SECONDS)
