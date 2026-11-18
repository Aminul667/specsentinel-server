import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.users.models import User
from app.modules.workspaces.models import Workspace, WorkspaceMember
from app.modules.workspaces.schemas import WorkspaceRead
from app.shared.enums import WorkspaceRole, WorkspaceType


async def create_personal_workspace(db: AsyncSession, user: User) -> Workspace:
    """Every user gets one personal workspace at sign-up. The caller commits."""
    workspace = Workspace(
        name=f"{user.name}'s workspace", type=WorkspaceType.PERSONAL, created_by_id=user.id
    )
    db.add(workspace)
    await db.flush()
    db.add(WorkspaceMember(workspace_id=workspace.id, user_id=user.id, role=WorkspaceRole.OWNER))
    return workspace


async def list_for_user(db: AsyncSession, user_id: uuid.UUID) -> list[WorkspaceRead]:
    rows = await db.execute(
        select(Workspace, WorkspaceMember.role)
        .join(WorkspaceMember, WorkspaceMember.workspace_id == Workspace.id)
        .where(WorkspaceMember.user_id == user_id, Workspace.deleted_at.is_(None))
        .order_by(Workspace.created_at)
    )
    return [
        WorkspaceRead(
            id=workspace.id,
            name=workspace.name,
            type=workspace.type,
            role=role,
            created_at=workspace.created_at,
        )
        for workspace, role in rows
    ]


async def get_personal_workspace(db: AsyncSession, user_id: uuid.UUID) -> Workspace | None:
    return (
        await db.execute(
            select(Workspace).where(
                Workspace.created_by_id == user_id,
                Workspace.type == WorkspaceType.PERSONAL,
                Workspace.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
