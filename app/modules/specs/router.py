import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Response

from app.api.deps import CurrentUserModelDep, DbSession
from app.modules.specs import service
from app.modules.specs.schemas import SpecCreate, SpecRead, SpecSummary, SpecUpdate
from app.shared.schemas import ERROR_RESPONSES

router = APIRouter(tags=["specs"], responses=ERROR_RESPONSES)


@router.get("/studies/{study_id}/specs", response_model=list[SpecSummary])
async def list_specs(
    study_id: uuid.UUID, user: CurrentUserModelDep, db: DbSession
) -> list[SpecSummary]:
    """The specifications you can see in a study."""
    return await service.list_specs(db, user.id, study_id)


@router.post("/studies/{study_id}/specs", status_code=201, response_model=SpecRead)
async def create_spec(
    study_id: uuid.UUID, data: SpecCreate, user: CurrentUserModelDep, db: DbSession
) -> SpecRead:
    """Create a specification in a study: one per dataset type. Starts as an empty v1 draft."""
    return await service.create_spec(db, user.id, study_id, data)


@router.get("/specs/recent", response_model=list[SpecSummary])
async def recent_specs(
    user: CurrentUserModelDep,
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=50)] = 8,
) -> list[SpecSummary]:
    """Recently updated specifications you can see, across all projects (for the dashboard)."""
    return await service.recent_specs(db, user.id, limit)


@router.get("/specs/{spec_id}", response_model=SpecRead)
async def get_spec(spec_id: uuid.UUID, user: CurrentUserModelDep, db: DbSession) -> SpecRead:
    """A specification with its versions, study and project, and your role on it."""
    return await service.read_spec(db, user.id, spec_id)


@router.patch("/specs/{spec_id}", response_model=SpecRead)
async def update_spec(
    spec_id: uuid.UUID, data: SpecUpdate, user: CurrentUserModelDep, db: DbSession
) -> SpecRead:
    """Change a specification's custom name (needs edit permission)."""
    return await service.update_spec(db, user.id, spec_id, data)


@router.delete("/specs/{spec_id}", status_code=204)
async def delete_spec(spec_id: uuid.UUID, user: CurrentUserModelDep, db: DbSession) -> Response:
    """Delete a specification and its versions (owners only)."""
    await service.delete_spec(db, user.id, spec_id)
    return Response(status_code=204)
