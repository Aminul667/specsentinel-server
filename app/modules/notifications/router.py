import uuid

from fastapi import APIRouter, Response

from app.api.deps import CurrentUserModelDep, DbSession
from app.modules.notifications import inbox
from app.modules.notifications.schemas import (
    NotificationFilter,
    NotificationList,
    NotificationSettingsRead,
    NotificationSettingsUpdate,
    UnreadCount,
)
from app.shared.schemas import ERROR_RESPONSES

router = APIRouter(prefix="/notifications", tags=["notifications"], responses=ERROR_RESPONSES)


@router.get("", response_model=NotificationList)
async def list_notifications(
    user: CurrentUserModelDep, db: DbSession, show: NotificationFilter = "all"
) -> NotificationList:
    """Your latest notifications (newest first; all, unread or read), with how many are unread."""
    return await inbox.list_notifications(db, user.id, show)


@router.get("/unread-count", response_model=UnreadCount)
async def count_unread_notifications(user: CurrentUserModelDep, db: DbSession) -> UnreadCount:
    """How many of your notifications are unread (cheap to poll for the bell)."""
    return UnreadCount(count=await inbox.unread_count(db, user.id))


@router.post("/{notification_id}/read", status_code=204)
async def mark_notification_read(
    notification_id: uuid.UUID, user: CurrentUserModelDep, db: DbSession
) -> Response:
    """Mark one of your notifications read (it then stays out of your digest)."""
    await inbox.mark_read(db, user.id, notification_id)
    return Response(status_code=204)


@router.post("/read-all", status_code=204)
async def mark_all_notifications_read(user: CurrentUserModelDep, db: DbSession) -> Response:
    """Mark all your notifications read."""
    await inbox.mark_all_read(db, user.id)
    return Response(status_code=204)


@router.get("/settings", response_model=NotificationSettingsRead)
async def get_notification_settings(
    user: CurrentUserModelDep, db: DbSession
) -> NotificationSettingsRead:
    """How you get mention emails (everything else is emailed straight away)."""
    return await inbox.get_settings(db, user.id)


@router.put("/settings", response_model=NotificationSettingsRead)
async def update_notification_settings(
    data: NotificationSettingsUpdate, user: CurrentUserModelDep, db: DbSession
) -> NotificationSettingsRead:
    """Choose mention emails immediately, in a digest or never, and how often digests come."""
    return await inbox.update_settings(db, user.id, data)
