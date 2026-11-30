import uuid
from datetime import datetime

from app.modules.projects.schemas import ProjectRef
from app.shared.enums import MemberRole, ProjectStatus
from app.shared.schemas import (
    ApiModel,
    Identifier,
    InnerAccessRead,
    OptionalLongText,
    OptionalShortText,
    OptionalTitle,
)


class StudyCreate(ApiModel):
    number: Identifier
    title: OptionalTitle = None
    phase: OptionalShortText = None
    description: OptionalLongText = None


class StudyUpdate(ApiModel):
    """Only the fields sent are changed; send null or "" to clear one. The number can't change."""

    title: OptionalTitle = None
    phase: OptionalShortText = None
    description: OptionalLongText = None


class StudyRef(ApiModel):
    """Short form, e.g. for breadcrumbs."""

    id: uuid.UUID
    number: str
    title: str | None
    status: ProjectStatus


class StudyRead(ApiModel):
    id: uuid.UUID
    number: str
    title: str | None
    phase: str | None
    description: str | None
    status: ProjectStatus  # completed: read-only until re-opened
    project: ProjectRef
    spec_count: int
    # None: you can see the study only through access to a specification in it
    my_role: MemberRole | None
    # When my_role is None: your role on the specifications inside, and which
    inner_access: InnerAccessRead | None = None
    permissions: list[str]
    created_at: datetime
    updated_at: datetime


class StudyStatusUpdate(ApiModel):
    """Complete the study (read-only), or re-open a completed one."""

    status: ProjectStatus
