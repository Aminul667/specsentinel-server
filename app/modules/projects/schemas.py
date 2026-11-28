import uuid
from datetime import datetime

from app.shared.enums import MemberRole, ProjectStatus
from app.shared.schemas import (
    ApiModel,
    Identifier,
    InnerAccessRead,
    OptionalLongText,
    OptionalName,
    OptionalTitle,
)


class ProjectCreate(ApiModel):
    code: Identifier
    title: OptionalTitle = None
    compound: OptionalName = None
    indication: OptionalTitle = None
    description: OptionalLongText = None


class ProjectUpdate(ApiModel):
    """Only the fields sent are changed; send null or "" to clear one. The code can't change."""

    title: OptionalTitle = None
    compound: OptionalName = None
    indication: OptionalTitle = None
    description: OptionalLongText = None


class ProjectRef(ApiModel):
    """Short form, e.g. for breadcrumbs."""

    id: uuid.UUID
    code: str
    title: str | None
    status: ProjectStatus


class ProjectRead(ApiModel):
    id: uuid.UUID
    code: str
    title: str | None
    compound: str | None
    indication: str | None
    description: str | None
    status: ProjectStatus  # completed: read-only until re-opened
    study_count: int
    # None: you can see the project only through access to something inside it
    my_role: MemberRole | None
    # When my_role is None: your role on the studies/specifications inside, and which
    inner_access: InnerAccessRead | None = None
    permissions: list[str]
    created_at: datetime
    updated_at: datetime


class ProjectStatusUpdate(ApiModel):
    """Complete the project (read-only), or re-open a completed one."""

    status: ProjectStatus
