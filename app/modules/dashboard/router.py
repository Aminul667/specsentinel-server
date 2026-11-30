from fastapi import APIRouter

from app.api.deps import CurrentUserModelDep, DbSession
from app.modules.dashboard import service
from app.modules.dashboard.schemas import DashboardSummary
from app.shared.schemas import ERROR_RESPONSES

router = APIRouter(prefix="/dashboard", tags=["dashboard"], responses=ERROR_RESPONSES)


@router.get("/summary", response_model=DashboardSummary)
async def get_summary(user: CurrentUserModelDep, db: DbSession) -> DashboardSummary:
    """Your numbers for the dashboard: projects, specifications by status, reviews waiting for
    you, open threads you're mentioned in, and versions you program."""
    return await service.summary(db, user.id)
