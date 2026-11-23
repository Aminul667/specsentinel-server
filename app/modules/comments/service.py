import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions.app_error import AppError
from app.modules import access
from app.modules.auth.permissions import Permission
from app.modules.comments.models import SpecComment, SpecCommentThread
from app.modules.comments.schemas import CommentBody, CommentRead, ThreadCreate, ThreadRead
from app.modules.reviews.queries import people
from app.modules.specs.content import read_content
from app.modules.specs.models import SpecVersion
from app.modules.specs.service import load_version
from app.shared.enums import SpecVersionStatus


async def _version(
    db: AsyncSession,
    user_id: uuid.UUID,
    spec_id: uuid.UUID,
    number: int,
    *,
    to_change: bool,
) -> SpecVersion:
    """The version, if the user can see it; for changes, also comment on it."""
    spec, _study, _project, spec_access = await access.get_spec(db, user_id, spec_id)
    version = await load_version(db, spec.id, number)
    if to_change:
        spec_access.require(Permission.COMMENT, "comment on this specification")
        if version.status == SpecVersionStatus.APPROVED:
            raise AppError(409, "This version is approved: its comments are kept as they are.")
    return version


async def _thread(
    db: AsyncSession, version: SpecVersion, thread_id: uuid.UUID
) -> SpecCommentThread:
    thread = await db.get(SpecCommentThread, thread_id)
    if thread is None or thread.version_id != version.id:
        raise AppError(404, "Comment thread not found.")
    return thread


async def _threads_read(db: AsyncSession, threads: list[SpecCommentThread]) -> list[ThreadRead]:
    if not threads:
        return []
    comments = (
        await db.scalars(
            select(SpecComment)
            .where(SpecComment.thread_id.in_([thread.id for thread in threads]))
            .order_by(SpecComment.created_at)
        )
    ).all()
    ids = {c.author_id for c in comments if c.author_id}
    ids |= {t.resolved_by_id for t in threads if t.resolved_by_id}
    found = await people(db, ids)
    return [
        ThreadRead(
            id=thread.id,
            row_id=thread.row_id,
            column_id=thread.column_id,
            created_at=thread.created_at,
            resolved_at=thread.resolved_at,
            resolved_by=found.get(thread.resolved_by_id) if thread.resolved_by_id else None,
            comments=[
                CommentRead(
                    id=comment.id,
                    author=found.get(comment.author_id) if comment.author_id else None,
                    body=comment.body,
                    created_at=comment.created_at,
                    edited_at=comment.edited_at,
                )
                for comment in comments
                if comment.thread_id == thread.id
            ],
        )
        for thread in threads
    ]


async def _thread_read(db: AsyncSession, thread: SpecCommentThread) -> ThreadRead:
    await db.refresh(thread)
    [read] = await _threads_read(db, [thread])
    return read


async def list_threads(
    db: AsyncSession, user_id: uuid.UUID, spec_id: uuid.UUID, number: int
) -> list[ThreadRead]:
    version = await _version(db, user_id, spec_id, number, to_change=False)
    threads = (
        await db.scalars(
            select(SpecCommentThread)
            .where(SpecCommentThread.version_id == version.id)
            .order_by(SpecCommentThread.created_at)
        )
    ).all()
    return await _threads_read(db, list(threads))


async def open_thread_count(db: AsyncSession, version_id: uuid.UUID) -> int:
    count = await db.scalar(
        select(func.count())
        .select_from(SpecCommentThread)
        .where(SpecCommentThread.version_id == version_id, SpecCommentThread.resolved_at.is_(None))
    )
    return count or 0


async def start_thread(
    db: AsyncSession, user_id: uuid.UUID, spec_id: uuid.UUID, number: int, data: ThreadCreate
) -> ThreadRead:
    version = await _version(db, user_id, spec_id, number, to_change=True)
    content = read_content(version.content)
    if content is None or not any(row.id == data.row_id for row in content.rows):
        raise AppError(422, "That row isn't in this version.")
    if data.column_id is not None and not any(c.id == data.column_id for c in content.columns):
        raise AppError(422, "That column isn't in this version.")
    thread = SpecCommentThread(
        version_id=version.id,
        row_id=data.row_id,
        column_id=data.column_id,
        created_by_id=user_id,
    )
    db.add(thread)
    await db.flush()
    db.add(SpecComment(thread_id=thread.id, author_id=user_id, body=data.body))
    await db.commit()
    return await _thread_read(db, thread)


def _require_open(thread: SpecCommentThread) -> None:
    if thread.resolved_at is not None:
        raise AppError(409, "This thread is resolved. Reopen it first.")


async def reply(
    db: AsyncSession,
    user_id: uuid.UUID,
    spec_id: uuid.UUID,
    number: int,
    thread_id: uuid.UUID,
    data: CommentBody,
) -> ThreadRead:
    version = await _version(db, user_id, spec_id, number, to_change=True)
    thread = await _thread(db, version, thread_id)
    _require_open(thread)
    db.add(SpecComment(thread_id=thread.id, author_id=user_id, body=data.body))
    await db.commit()
    return await _thread_read(db, thread)


async def edit_comment(
    db: AsyncSession,
    user_id: uuid.UUID,
    spec_id: uuid.UUID,
    number: int,
    thread_id: uuid.UUID,
    comment_id: uuid.UUID,
    data: CommentBody,
) -> ThreadRead:
    """Change your own comment's text (it shows as edited), while its thread is open."""
    version = await _version(db, user_id, spec_id, number, to_change=True)
    thread = await _thread(db, version, thread_id)
    comment = await db.get(SpecComment, comment_id)
    if comment is None or comment.thread_id != thread.id:
        raise AppError(404, "Comment not found.")
    if comment.author_id != user_id:
        raise AppError(403, "You can only edit your own comments.")
    _require_open(thread)
    if comment.body != data.body:
        comment.body = data.body
        comment.edited_at = datetime.now(UTC)
        await db.commit()
    return await _thread_read(db, thread)


async def set_resolved(
    db: AsyncSession,
    user_id: uuid.UUID,
    spec_id: uuid.UUID,
    number: int,
    thread_id: uuid.UUID,
    *,
    resolved: bool,
) -> ThreadRead:
    """Resolve or reopen a thread (anyone who can comment)."""
    version = await _version(db, user_id, spec_id, number, to_change=True)
    thread = await _thread(db, version, thread_id)
    if resolved and thread.resolved_at is None:
        thread.resolved_at = datetime.now(UTC)
        thread.resolved_by_id = user_id
    elif not resolved:
        thread.resolved_at = None
        thread.resolved_by_id = None
    await db.commit()
    return await _thread_read(db, thread)
