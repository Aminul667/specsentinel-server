import uuid
from typing import Annotated

from fastapi import APIRouter, Path

from app.api.deps import CurrentUserModelDep, DbSession
from app.modules.comments import service
from app.modules.comments.schemas import CommentBody, ThreadCreate, ThreadRead
from app.modules.notifications.service import NotifierDep
from app.modules.reviews.schemas import PersonRead
from app.shared.schemas import ERROR_RESPONSES

router = APIRouter(tags=["comments"], responses=ERROR_RESPONSES)

VersionNumber = Annotated[int, Path(ge=1)]
THREADS = "/specs/{spec_id}/versions/{number}/threads"


@router.get("/specs/{spec_id}/mentionable", response_model=list[PersonRead])
async def list_mentionable_people(
    spec_id: uuid.UUID, user: CurrentUserModelDep, db: DbSession
) -> list[PersonRead]:
    """Who you can @mention in comments on this specification (everyone who can see it)."""
    return await service.mentionable_people(db, user.id, spec_id)


@router.get(THREADS, response_model=list[ThreadRead])
async def list_threads(
    spec_id: uuid.UUID, number: VersionNumber, user: CurrentUserModelDep, db: DbSession
) -> list[ThreadRead]:
    """The version's comment threads, open and resolved, oldest first."""
    return await service.list_threads(db, user.id, spec_id, number)


@router.post(THREADS, status_code=201, response_model=ThreadRead)
async def start_thread(
    spec_id: uuid.UUID,
    number: VersionNumber,
    data: ThreadCreate,
    user: CurrentUserModelDep,
    db: DbSession,
    notifier: NotifierDep,
) -> ThreadRead:
    """Comment on a cell or a row of the table, starting a thread (not on approved versions).

    People in `mentionIds` are emailed a link to the thread.
    """
    return await service.start_thread(db, user, spec_id, number, data, notifier)


@router.post(THREADS + "/{thread_id}/comments", status_code=201, response_model=ThreadRead)
async def reply_to_thread(
    spec_id: uuid.UUID,
    number: VersionNumber,
    thread_id: uuid.UUID,
    data: CommentBody,
    user: CurrentUserModelDep,
    db: DbSession,
    notifier: NotifierDep,
) -> ThreadRead:
    """Reply in an open thread (people mentioned are emailed)."""
    return await service.reply(db, user, spec_id, number, thread_id, data, notifier)


@router.patch(THREADS + "/{thread_id}/comments/{comment_id}", response_model=ThreadRead)
async def edit_comment(
    spec_id: uuid.UUID,
    number: VersionNumber,
    thread_id: uuid.UUID,
    comment_id: uuid.UUID,
    data: CommentBody,
    user: CurrentUserModelDep,
    db: DbSession,
    notifier: NotifierDep,
) -> ThreadRead:
    """Edit your own comment in an open thread; it shows as edited (people newly mentioned
    are emailed)."""
    return await service.edit_comment(
        db, user, spec_id, number, thread_id, comment_id, data, notifier
    )


@router.post(THREADS + "/{thread_id}/resolve", response_model=ThreadRead)
async def resolve_thread(
    spec_id: uuid.UUID,
    number: VersionNumber,
    thread_id: uuid.UUID,
    user: CurrentUserModelDep,
    db: DbSession,
) -> ThreadRead:
    """Mark a thread resolved (anyone who can comment)."""
    return await service.set_resolved(db, user.id, spec_id, number, thread_id, resolved=True)


@router.post(THREADS + "/{thread_id}/reopen", response_model=ThreadRead)
async def reopen_thread(
    spec_id: uuid.UUID,
    number: VersionNumber,
    thread_id: uuid.UUID,
    user: CurrentUserModelDep,
    db: DbSession,
) -> ThreadRead:
    """Open a resolved thread again (anyone who can comment)."""
    return await service.set_resolved(db, user.id, spec_id, number, thread_id, resolved=False)
