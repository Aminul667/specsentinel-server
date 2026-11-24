import uuid
from typing import Annotated

from fastapi import APIRouter, Path, Request

from app.api.deps import CurrentUserModelDep, DbSession
from app.core.rate_limit import SHARE_INVITE_LIMIT, limiter
from app.modules.notifications.service import NotifierDep
from app.modules.reviews import service
from app.modules.reviews.schemas import ReviewDecision, ReviewerCandidate, ReviewSubmit
from app.modules.reviews.waiting import WaitingReview, waiting_for
from app.modules.specs.schemas import SpecVersionRead
from app.shared.schemas import ERROR_RESPONSES

router = APIRouter(tags=["reviews"], responses=ERROR_RESPONSES)

VersionNumber = Annotated[int, Path(ge=1)]


@router.get("/reviews/waiting", response_model=list[WaitingReview])
async def list_waiting_reviews(user: CurrentUserModelDep, db: DbSession) -> list[WaitingReview]:
    """Versions waiting for your review (you were picked and haven't decided), oldest first."""
    return await waiting_for(db, user.id)


@router.get("/specs/{spec_id}/reviewers", response_model=list[ReviewerCandidate])
async def list_reviewers(
    spec_id: uuid.UUID, user: CurrentUserModelDep, db: DbSession
) -> list[ReviewerCandidate]:
    """Who can be asked to review this specification (review permission on it, not you)."""
    return await service.list_reviewers(db, user.id, spec_id)


@router.post("/specs/{spec_id}/versions/{number}/submit", response_model=SpecVersionRead)
@limiter.limit(SHARE_INVITE_LIMIT)
async def submit_for_review(
    request: Request,
    spec_id: uuid.UUID,
    number: VersionNumber,
    data: ReviewSubmit,
    user: CurrentUserModelDep,
    db: DbSession,
    notifier: NotifierDep,
) -> SpecVersionRead:
    """Submit a version for review to reviewers picked or invited by email; read-only meanwhile.

    Invited addresses get a Reviewer invitation to the specification and join the review
    when they accept it.
    """
    return await service.submit(db, user, spec_id, number, data, notifier)


@router.post("/specs/{spec_id}/versions/{number}/withdraw", response_model=SpecVersionRead)
async def withdraw_review(
    spec_id: uuid.UUID, number: VersionNumber, user: CurrentUserModelDep, db: DbSession
) -> SpecVersionRead:
    """Take a version back from review (its submitter or an owner); it becomes a draft again."""
    return await service.withdraw(db, user.id, spec_id, number)


@router.post("/specs/{spec_id}/versions/{number}/decision", response_model=SpecVersionRead)
async def decide_review(
    spec_id: uuid.UUID,
    number: VersionNumber,
    data: ReviewDecision,
    user: CurrentUserModelDep,
    db: DbSession,
    notifier: NotifierDep,
) -> SpecVersionRead:
    """Approve a version in review, or request changes with a comment (a picked reviewer)."""
    return await service.decide(db, user, spec_id, number, data, notifier)
