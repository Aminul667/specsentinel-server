import uuid
from datetime import datetime

from app.modules.projects.schemas import ProjectRef
from app.modules.studies.schemas import StudyRef
from app.shared.enums import DatasetType, MemberRole, SpecVersionStatus
from app.shared.schemas import ApiModel, OptionalTitle


class SpecCreate(ApiModel):
    dataset_type: DatasetType
    custom_name: OptionalTitle = None


class SpecUpdate(ApiModel):
    """Send null or "" to remove the custom name. The dataset type can't change."""

    custom_name: OptionalTitle = None


class SpecVersionSummary(ApiModel):
    number: int
    label: str  # SPEC-1001-PPK-v2
    status: SpecVersionStatus
    created_at: datetime
    updated_at: datetime


class SpecSummary(ApiModel):
    id: uuid.UUID
    identifier: str  # SPEC-1001-PPK
    version_label: str  # SPEC-1001-PPK-v2 (the latest version)
    dataset_type: DatasetType
    custom_name: str | None
    current_version: int
    current_status: SpecVersionStatus
    study: StudyRef
    project: ProjectRef
    my_role: MemberRole
    permissions: list[str]  # what my_role allows, so lists can offer the right actions
    created_at: datetime
    updated_at: datetime


class SpecRead(SpecSummary):
    profile: str
    versions: list[SpecVersionSummary]  # newest first
