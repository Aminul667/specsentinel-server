import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions.app_error import AppError
from app.modules import access
from app.modules.auth.permissions import Permission
from app.modules.comments.models import SpecComment, SpecCommentMention, SpecCommentThread
from app.modules.comments.schemas import CommentBody, CommentRead, ThreadCreate, ThreadRead
from app.modules.notifications.inbox import notify
from app.modules.notifications.service import Notifier
from app.modules.reviews.queries import people, version_path
from app.modules.reviews.schemas import PersonRead
from app.modules.specs.content import read_content
from app.modules.specs.models import Spec, SpecVersion, spec_identifier, version_label
from app.modules.specs.service import load_version
from app.modules.studies.models import Study
from app.modules.users.models import User
from app.shared.enums import NotificationKind, SpecVersionStatus


@dataclass
class _Loaded:
    spec: Spec
    study: Study
    version: SpecVersion

    @property
    def label(self) -> str:
        identifier = spec_identifier(self.study.number, self.spec.dataset_type)
        return version_label(identifier, self.version.number)


async def _version(
    db: AsyncSession,
    user_id: uuid.UUID,
    spec_id: uuid.UUID,
    number: int,
    *,
    to_change: bool,
) -> _Loaded:
    """The version, if the user can see it; for changes, also comment on it."""
    spec, study, _project, spec_access = await access.get_spec(db, user_id, spec_id)
    version = await load_version(db, spec.id, number)
    if to_change:
        spec_access.require(Permission.COMMENT, "comment on this specification")
        if version.status == SpecVersionStatus.APPROVED:
            raise AppError(409, "This version is approved: its comments are kept as they are.")
    return _Loaded(spec, study, version)


async def _thread(db: AsyncSession, loaded: _Loaded, thread_id: uuid.UUID) -> SpecCommentThread:
    thread = await db.get(SpecCommentThread, thread_id)
    if thread is None or thread.version_id != loaded.version.id:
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
    mentions = (
        await db.execute(
            select(SpecCommentMention.comment_id, SpecCommentMention.user_id).where(
                SpecCommentMention.comment_id.in_([comment.id for comment in comments])
            )
        )
    ).all()
    ids = {c.author_id for c in comments if c.author_id}
    ids |= {t.resolved_by_id for t in threads if t.resolved_by_id}
    ids |= {user_id for _, user_id in mentions}
    found = await people(db, ids)

    def mentioned(comment_id: uuid.UUID) -> list[PersonRead]:
        return sorted(
            (found[u] for c, u in mentions if c == comment_id and u in found),
            key=lambda person: person.name,
        )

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
                    mentions=mentioned(comment.id),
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
    loaded = await _version(db, user_id, spec_id, number, to_change=False)
    threads = (
        await db.scalars(
            select(SpecCommentThread)
            .where(SpecCommentThread.version_id == loaded.version.id)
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


# --- Mentions ----------------------------------------------------------------------------


async def mentionable_people(
    db: AsyncSession, user_id: uuid.UUID, spec_id: uuid.UUID
) -> list[PersonRead]:
    """Who can be @mentioned on this specification: everyone who can see it, except you."""
    spec, study, _project, spec_access = await access.get_spec(db, user_id, spec_id)
    spec_access.require(Permission.COMMENT, "comment on this specification")
    roles = await access.spec_people(db, spec, study)
    found = await people(db, set(roles) - {user_id})
    return sorted(found.values(), key=lambda person: person.name)


async def _check_mentions(
    db: AsyncSession, loaded: _Loaded, author_id: uuid.UUID, mention_ids: list[uuid.UUID]
) -> set[uuid.UUID]:
    """The people to mention (never the author); 422 if one can't see the specification."""
    wanted = set(mention_ids) - {author_id}
    if wanted and not wanted <= set(await access.spec_people(db, loaded.spec, loaded.study)):
        raise AppError(422, "You can only mention people who can see this specification.")
    return wanted


def _target(loaded: _Loaded, thread: SpecCommentThread) -> str:
    """Where a thread is, as in the app: "row 3 (EVID), Derivation"."""
    content = read_content(loaded.version.content)
    rows = content.rows if content else []
    columns = content.columns if content else []
    index = next((i for i, row in enumerate(rows) if row.id == thread.row_id), None)
    if index is None:
        row = "a deleted row"
    else:
        first = rows[index].values.get(columns[0].id, "").split("\n")[0] if columns else ""
        row = f"row {index + 1} ({first})" if first else f"row {index + 1}"
    if thread.column_id is None:
        return row
    column = next((c.name for c in columns if c.id == thread.column_id), "a deleted column")
    return f"{row}, {column}"


async def _notify_mentioned(
    db: AsyncSession,
    notifier: Notifier,
    loaded: _Loaded,
    thread: SpecCommentThread,
    author: User,
    body: str,
    user_ids: set[uuid.UUID],
) -> None:
    if not user_ids:
        return
    path = f"{version_path(loaded.spec.id, loaded.version.number)}?thread={thread.id}"
    target = _target(loaded, thread)
    for person in (await people(db, user_ids)).values():
        await notify(
            db,
            user_id=person.user_id,
            kind=NotificationKind.MENTION,
            title=f"{author.name} mentioned you on {loaded.label}",
            body=body,
            path=path,
            actor_id=author.id,
            send_email=partial(
                notifier.comment_mention_email,
                to=person.email,
                name=person.name,
                author=author.name,
                label=loaded.label,
                target=target,
                body=body,
                path=path,
            ),
        )
    await db.commit()


async def _add_comment(
    db: AsyncSession,
    notifier: Notifier,
    loaded: _Loaded,
    thread: SpecCommentThread,
    author: User,
    data: CommentBody,
) -> None:
    mentioned = await _check_mentions(db, loaded, author.id, data.mention_ids)
    comment = SpecComment(thread_id=thread.id, author_id=author.id, body=data.body)
    db.add(comment)
    await db.flush()
    db.add_all(SpecCommentMention(comment_id=comment.id, user_id=u) for u in mentioned)
    await db.commit()
    await _notify_mentioned(db, notifier, loaded, thread, author, data.body, mentioned)


# --- Changes -----------------------------------------------------------------------------


async def start_thread(
    db: AsyncSession,
    user: User,
    spec_id: uuid.UUID,
    number: int,
    data: ThreadCreate,
    notifier: Notifier,
) -> ThreadRead:
    loaded = await _version(db, user.id, spec_id, number, to_change=True)
    content = read_content(loaded.version.content)
    if content is None or not any(row.id == data.row_id for row in content.rows):
        raise AppError(422, "That row isn't in this version.")
    if data.column_id is not None and not any(c.id == data.column_id for c in content.columns):
        raise AppError(422, "That column isn't in this version.")
    thread = SpecCommentThread(
        version_id=loaded.version.id,
        row_id=data.row_id,
        column_id=data.column_id,
        created_by_id=user.id,
    )
    db.add(thread)
    await db.flush()
    await _add_comment(db, notifier, loaded, thread, user, data)
    return await _thread_read(db, thread)


def _require_open(thread: SpecCommentThread) -> None:
    if thread.resolved_at is not None:
        raise AppError(409, "This thread is resolved. Reopen it first.")


async def reply(
    db: AsyncSession,
    user: User,
    spec_id: uuid.UUID,
    number: int,
    thread_id: uuid.UUID,
    data: CommentBody,
    notifier: Notifier,
) -> ThreadRead:
    loaded = await _version(db, user.id, spec_id, number, to_change=True)
    thread = await _thread(db, loaded, thread_id)
    _require_open(thread)
    await _add_comment(db, notifier, loaded, thread, user, data)
    return await _thread_read(db, thread)


async def edit_comment(
    db: AsyncSession,
    user: User,
    spec_id: uuid.UUID,
    number: int,
    thread_id: uuid.UUID,
    comment_id: uuid.UUID,
    data: CommentBody,
    notifier: Notifier,
) -> ThreadRead:
    """Change your own comment (it shows as edited) while its thread is open. Only people
    newly mentioned are emailed."""
    loaded = await _version(db, user.id, spec_id, number, to_change=True)
    thread = await _thread(db, loaded, thread_id)
    comment = await db.get(SpecComment, comment_id)
    if comment is None or comment.thread_id != thread.id:
        raise AppError(404, "Comment not found.")
    if comment.author_id != user.id:
        raise AppError(403, "You can only edit your own comments.")
    _require_open(thread)
    mentioned = await _check_mentions(db, loaded, user.id, data.mention_ids)
    before = set(
        (
            await db.scalars(
                select(SpecCommentMention.user_id).where(
                    SpecCommentMention.comment_id == comment.id
                )
            )
        ).all()
    )
    if comment.body == data.body and mentioned == before:
        return await _thread_read(db, thread)
    comment.body = data.body
    comment.edited_at = datetime.now(UTC)
    await db.execute(
        delete(SpecCommentMention).where(
            SpecCommentMention.comment_id == comment.id,
            SpecCommentMention.user_id.in_(before - mentioned),
        )
    )
    db.add_all(SpecCommentMention(comment_id=comment.id, user_id=u) for u in mentioned - before)
    await db.commit()
    await _notify_mentioned(db, notifier, loaded, thread, user, data.body, mentioned - before)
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
    loaded = await _version(db, user_id, spec_id, number, to_change=True)
    thread = await _thread(db, loaded, thread_id)
    if resolved and thread.resolved_at is None:
        thread.resolved_at = datetime.now(UTC)
        thread.resolved_by_id = user_id
    elif not resolved:
        thread.resolved_at = None
        thread.resolved_by_id = None
    await db.commit()
    return await _thread_read(db, thread)
