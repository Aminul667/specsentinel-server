"""Health checks for the load balancer / container platform (not versioned, not rate-limited)."""

import logging
from datetime import UTC, datetime

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.core.config import settings
from app.core.database import engine
from app.core.rate_limit import limiter
from app.core.redis import redis_client

logger = logging.getLogger("app.health")

router = APIRouter(tags=["health"])


@router.get("/", include_in_schema=False)
@limiter.exempt
async def root(request: Request) -> dict[str, str | bool]:
    """Quick check in the browser that the server is up."""
    now = datetime.now(UTC)
    return {
        "success": True,
        "message": f"{settings.APP_NAME} server is running",
        "timestamp": now.isoformat(timespec="seconds").replace("+00:00", "Z"),
    }


@router.get("/health")
@limiter.exempt
async def health(request: Request) -> dict[str, str]:
    """Liveness: the process is up."""
    return {"status": "ok"}


async def check_dependencies() -> dict[str, str]:
    checks: dict[str, str] = {}
    try:
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except Exception:
        logger.exception("Database health check failed")
        checks["database"] = "unavailable"
    try:
        await redis_client.ping()  # pyright: ignore[reportGeneralTypeIssues]
        checks["redis"] = "ok"
    except Exception:
        logger.exception("Redis health check failed")
        checks["redis"] = "unavailable"
    return checks


@router.get("/health/ready")
@limiter.exempt
async def ready(request: Request) -> JSONResponse:
    """Readiness: the database and Redis are reachable."""
    checks = await check_dependencies()
    healthy = all(value == "ok" for value in checks.values())
    return JSONResponse(
        status_code=200 if healthy else 503,
        content={"status": "ok" if healthy else "unavailable", "checks": checks},
    )
