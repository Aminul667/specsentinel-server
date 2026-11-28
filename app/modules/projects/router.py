import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response

from app.api.deps import CurrentUserModelDep, DbSession
from app.modules import access
from app.modules.projects import service
from app.modules.projects.schemas import (
    ProjectCreate,
    ProjectRead,
    ProjectStatusUpdate,
    ProjectUpdate,
)
from app.shared.enums import ProjectStatus
from app.shared.pagination import Page, QueryParams, query_params
from app.shared.schemas import ERROR_RESPONSES

router = APIRouter(prefix="/projects", tags=["projects"], responses=ERROR_RESPONSES)


@router.get("", response_model=Page[ProjectRead])
async def list_projects(
    user: CurrentUserModelDep,
    db: DbSession,
    params: Annotated[QueryParams, Depends(query_params)],
    status: Annotated[ProjectStatus | None, Query()] = None,
) -> Page[ProjectRead]:
    """Projects you can see. Search by code, title or compound, filter by status; newest
    activity first."""
    return await service.list_projects(db, user.id, params, status)


@router.post("", status_code=201, response_model=ProjectRead)
async def create_project(
    data: ProjectCreate, user: CurrentUserModelDep, db: DbSession
) -> ProjectRead:
    """Create a project in your workspace. You become its owner. Codes are unique per workspace."""
    return await service.create_project(db, user, data)


@router.get("/{project_id}", response_model=ProjectRead)
async def get_project(
    project_id: uuid.UUID, user: CurrentUserModelDep, db: DbSession
) -> ProjectRead:
    """A project's details, with your role and permissions on it."""
    project, project_access = await access.get_project(db, user.id, project_id)
    return await service.read_project(db, user.id, project, project_access)


@router.patch("/{project_id}", response_model=ProjectRead)
async def update_project(
    project_id: uuid.UUID, data: ProjectUpdate, user: CurrentUserModelDep, db: DbSession
) -> ProjectRead:
    """Change a project's title, compound, indication or description (needs edit permission)."""
    return await service.update_project(db, user.id, project_id, data)


@router.delete("/{project_id}", status_code=204)
async def delete_project(
    project_id: uuid.UUID, user: CurrentUserModelDep, db: DbSession
) -> Response:
    """Delete a project with its studies and specifications (owners only)."""
    await service.delete_project(db, user.id, project_id)
    return Response(status_code=204)


@router.put("/{project_id}/status", response_model=ProjectRead)
async def set_project_status(
    project_id: uuid.UUID, data: ProjectStatusUpdate, user: CurrentUserModelDep, db: DbSession
) -> ProjectRead:
    """Complete a project (it becomes read-only) or re-open a completed one (owners only).

    Ongoing becomes completed, completed becomes re-opened, re-opened becomes completed.
    """
    return await service.set_status(db, user, project_id, data)
