import uuid
from datetime import datetime

from app.shared.enums import WorkspaceRole, WorkspaceType
from app.shared.schemas import ApiModel


class WorkspaceRead(ApiModel):
    id: uuid.UUID
    name: str
    type: WorkspaceType
    role: WorkspaceRole
    created_at: datetime
