"""All versioned API routes, mounted at /v1 (replaces routes/index.ts).

Add each new module's router here.
"""

from fastapi import APIRouter

from app.modules.admin.router import router as admin_router
from app.modules.auth.router import router as auth_router
from app.modules.comments.router import router as comments_router
from app.modules.dashboard.router import router as dashboard_router
from app.modules.exports.router import router as exports_router
from app.modules.notifications.router import router as notifications_router
from app.modules.programming.router import router as programming_router
from app.modules.projects.router import router as projects_router
from app.modules.reviews.router import router as reviews_router
from app.modules.sharing.router import router as sharing_router
from app.modules.specs.router import router as specs_router
from app.modules.studies.router import router as studies_router
from app.modules.users.router import router as users_router
from app.modules.workspaces.router import router as workspaces_router

api_router = APIRouter(prefix="/v1")

api_router.include_router(auth_router)
api_router.include_router(users_router)
api_router.include_router(workspaces_router)
api_router.include_router(projects_router)
api_router.include_router(studies_router)
api_router.include_router(specs_router)
api_router.include_router(sharing_router)
api_router.include_router(exports_router)
api_router.include_router(reviews_router)
api_router.include_router(comments_router)
api_router.include_router(notifications_router)
api_router.include_router(programming_router)
api_router.include_router(admin_router)
api_router.include_router(dashboard_router)
