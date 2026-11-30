import uuid

from fastapi import APIRouter, Response

from app.api.deps import CurrentUserModelDep, DbSession
from app.modules.studies import service
from app.modules.studies.schemas import StudyCreate, StudyRead, StudyStatusUpdate, StudyUpdate
from app.shared.schemas import ERROR_RESPONSES

router = APIRouter(tags=["studies"], responses=ERROR_RESPONSES)


@router.get("/projects/{project_id}/studies", response_model=list[StudyRead])
async def list_studies(
    project_id: uuid.UUID, user: CurrentUserModelDep, db: DbSession
) -> list[StudyRead]:
    """The studies you can see in a project, ordered by study number."""
    return await service.list_studies(db, user.id, project_id)


@router.post("/projects/{project_id}/studies", status_code=201, response_model=StudyRead)
async def create_study(
    project_id: uuid.UUID, data: StudyCreate, user: CurrentUserModelDep, db: DbSession
) -> StudyRead:
    """Add a study to a project (needs edit permission on the project).

    Study numbers are unique per project.
    """
    return await service.create_study(db, user.id, project_id, data)


@router.get("/studies/{study_id}", response_model=StudyRead)
async def get_study(study_id: uuid.UUID, user: CurrentUserModelDep, db: DbSession) -> StudyRead:
    """A study's details, its project, and your role and permissions on it."""
    return await service.read_study(db, user.id, study_id)


@router.patch("/studies/{study_id}", response_model=StudyRead)
async def update_study(
    study_id: uuid.UUID, data: StudyUpdate, user: CurrentUserModelDep, db: DbSession
) -> StudyRead:
    """Change a study's title, phase or description (needs edit permission)."""
    return await service.update_study(db, user.id, study_id, data)


@router.delete("/studies/{study_id}", status_code=204)
async def delete_study(study_id: uuid.UUID, user: CurrentUserModelDep, db: DbSession) -> Response:
    """Delete a study with its specifications (owners only)."""
    await service.delete_study(db, user.id, study_id)
    return Response(status_code=204)


@router.put("/studies/{study_id}/status", response_model=StudyRead)
async def set_study_status(
    study_id: uuid.UUID, data: StudyStatusUpdate, user: CurrentUserModelDep, db: DbSession
) -> StudyRead:
    """Complete a study (it becomes read-only) or re-open a completed one (owners only).

    Ongoing becomes completed, completed becomes re-opened, re-opened becomes completed; not
    while its project is completed.
    """
    return await service.set_status(db, user.id, study_id, data)
