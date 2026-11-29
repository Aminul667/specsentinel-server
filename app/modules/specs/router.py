import uuid
from typing import Annotated

from fastapi import APIRouter, Path, Query, Response

from app.api.deps import CurrentUserModelDep, DbSession
from app.modules.specs import service
from app.modules.specs.compare import VersionComparison
from app.modules.specs.content import RowId
from app.modules.specs.schemas import (
    ColumnsUpdate,
    OutputUpdate,
    RowCreate,
    RowMove,
    RowSaved,
    RowsUpdate,
    RowValuesUpdate,
    SourcesUpdate,
    SpecCreate,
    SpecRead,
    SpecSummary,
    SpecUpdate,
    SpecVersionCreate,
    SpecVersionRead,
    TextsUpdate,
)
from app.shared.schemas import ERROR_RESPONSES

router = APIRouter(tags=["specs"], responses=ERROR_RESPONSES)


@router.get("/studies/{study_id}/specs", response_model=list[SpecRead])
async def list_specs(
    study_id: uuid.UUID, user: CurrentUserModelDep, db: DbSession
) -> list[SpecRead]:
    """The specifications you can see in a study, each with its versions (newest first)."""
    return await service.list_specs(db, user.id, study_id)


@router.post("/studies/{study_id}/specs", status_code=201, response_model=SpecRead)
async def create_spec(
    study_id: uuid.UUID, data: SpecCreate, user: CurrentUserModelDep, db: DbSession
) -> SpecRead:
    """Create a specification in a study: its name and first version's number (spec-1001, 1).

    It has no versions yet; its versions' names (spec-1001-v1) must be unique in the study.
    """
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
    """Rename a specification (needs edit permission); its versions' names follow."""
    return await service.update_spec(db, user.id, spec_id, data)


@router.delete("/specs/{spec_id}", status_code=204)
async def delete_spec(spec_id: uuid.UUID, user: CurrentUserModelDep, db: DbSession) -> Response:
    """Delete a specification and its versions (owners only)."""
    await service.delete_spec(db, user.id, spec_id)
    return Response(status_code=204)


@router.post("/specs/{spec_id}/versions", status_code=201, response_model=SpecVersionRead)
async def create_version(
    spec_id: uuid.UUID, data: SpecVersionCreate, user: CurrentUserModelDep, db: DbSession
) -> SpecVersionRead:
    """Create a specification's v1 as a draft, from its output dataset (setup step 1)."""
    return await service.create_version(db, user.id, spec_id, data)


@router.post("/specs/{spec_id}/versions/next", status_code=201, response_model=SpecVersionRead)
async def start_next_version(
    spec_id: uuid.UUID, user: CurrentUserModelDep, db: DbSession
) -> SpecVersionRead:
    """Start the next version as a draft copy of the latest one, once that is approved."""
    return await service.start_next_version(db, user.id, spec_id)


@router.delete("/specs/{spec_id}/versions/{number}", status_code=204)
async def delete_version(
    spec_id: uuid.UUID,
    number: Annotated[int, Path(ge=1)],
    user: CurrentUserModelDep,
    db: DbSession,
) -> Response:
    """Delete the latest version while it's a draft or has changes requested (owners only)."""
    await service.delete_version(db, user.id, spec_id, number)
    return Response(status_code=204)


@router.get("/specs/{spec_id}/versions/{number}", response_model=SpecVersionRead)
async def get_version(
    spec_id: uuid.UUID,
    number: Annotated[int, Path(ge=1)],
    user: CurrentUserModelDep,
    db: DbSession,
) -> SpecVersionRead:
    """One version of a specification with its content."""
    return await service.read_version(db, user.id, spec_id, number)


@router.get("/specs/{spec_id}/versions/{number}/compare", response_model=VersionComparison)
async def compare_versions(
    spec_id: uuid.UUID,
    number: Annotated[int, Path(ge=1)],
    base: Annotated[
        int, Query(ge=1, description="The version to compare with, e.g. the one before")
    ],
    user: CurrentUserModelDep,
    db: DbSession,
) -> VersionComparison:
    """What changed between two versions: output, sources, columns, rows and cells, texts."""
    return await service.compare_versions(db, user.id, spec_id, number, base)


@router.put("/specs/{spec_id}/versions/{number}/output", response_model=SpecVersionRead)
async def update_output(
    spec_id: uuid.UUID,
    number: Annotated[int, Path(ge=1)],
    data: OutputUpdate,
    user: CurrentUserModelDep,
    db: DbSession,
) -> SpecVersionRead:
    """Replace a draft version's output dataset. Send the revision you loaded; 409 if changed."""
    return await service.update_output(db, user.id, spec_id, number, data)


@router.put("/specs/{spec_id}/versions/{number}/sources", response_model=SpecVersionRead)
async def update_sources(
    spec_id: uuid.UUID,
    number: Annotated[int, Path(ge=1)],
    data: SourcesUpdate,
    user: CurrentUserModelDep,
    db: DbSession,
) -> SpecVersionRead:
    """Replace a draft version's source datasets (at least one). 409 if the revision changed."""
    return await service.update_sources(db, user.id, spec_id, number, data)


@router.put("/specs/{spec_id}/versions/{number}/columns", response_model=SpecVersionRead)
async def update_columns(
    spec_id: uuid.UUID,
    number: Annotated[int, Path(ge=1)],
    data: ColumnsUpdate,
    user: CurrentUserModelDep,
    db: DbSession,
) -> SpecVersionRead:
    """Replace a draft version's specification table columns, in order (new ones get an id)."""
    return await service.update_columns(db, user.id, spec_id, number, data)


# --- Rows (variables): each change touches only its row, so no revision is needed ---------


@router.post(
    "/specs/{spec_id}/versions/{number}/rows", status_code=201, response_model=SpecVersionRead
)
async def add_row(
    spec_id: uuid.UUID,
    number: Annotated[int, Path(ge=1)],
    data: RowCreate,
    user: CurrentUserModelDep,
    db: DbSession,
) -> SpecVersionRead:
    """Add a row (a variable) to a draft's specification table: empty, or a copy of another."""
    return await service.add_row(db, user.id, spec_id, number, data)


@router.patch("/specs/{spec_id}/versions/{number}/rows/{row_id}", response_model=RowSaved)
async def update_row(
    spec_id: uuid.UUID,
    number: Annotated[int, Path(ge=1)],
    row_id: RowId,
    data: RowValuesUpdate,
    user: CurrentUserModelDep,
    db: DbSession,
) -> RowSaved:
    """Set some cells of a row by column id ("" empties one); returns just that row."""
    return await service.update_row(db, user.id, spec_id, number, row_id, data)


@router.post(
    "/specs/{spec_id}/versions/{number}/rows/{row_id}/move", response_model=SpecVersionRead
)
async def move_row(
    spec_id: uuid.UUID,
    number: Annotated[int, Path(ge=1)],
    row_id: RowId,
    data: RowMove,
    user: CurrentUserModelDep,
    db: DbSession,
) -> SpecVersionRead:
    """Move a row to another position (0 = first)."""
    return await service.move_row(db, user.id, spec_id, number, row_id, data)


@router.delete("/specs/{spec_id}/versions/{number}/rows/{row_id}", response_model=SpecVersionRead)
async def delete_row(
    spec_id: uuid.UUID,
    number: Annotated[int, Path(ge=1)],
    row_id: RowId,
    user: CurrentUserModelDep,
    db: DbSession,
) -> SpecVersionRead:
    """Delete a row and its values. Returns the version as it is now."""
    return await service.delete_row(db, user.id, spec_id, number, row_id)


@router.put("/specs/{spec_id}/versions/{number}/texts", response_model=SpecVersionRead)
async def update_texts(
    spec_id: uuid.UUID,
    number: Annotated[int, Path(ge=1)],
    data: TextsUpdate,
    user: CurrentUserModelDep,
    db: DbSession,
) -> SpecVersionRead:
    """Set the rich text shown before and/or after the specification table ("" removes it)."""
    return await service.update_texts(db, user.id, spec_id, number, data)


@router.patch("/specs/{spec_id}/versions/{number}/rows", response_model=SpecVersionRead)
async def update_rows(
    spec_id: uuid.UUID,
    number: Annotated[int, Path(ge=1)],
    data: RowsUpdate,
    user: CurrentUserModelDep,
    db: DbSession,
) -> SpecVersionRead:
    """Set cells in many rows and add rows at the end, in one save (e.g. pasting a block)."""
    return await service.update_rows(db, user.id, spec_id, number, data)
