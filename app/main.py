"""Application entry point (replaces src/app.ts and src/server.ts).

Run with `uv run poe dev`. Uvicorn handles shutdown signals; `lifespan` runs code at
startup and shutdown.
"""

import asyncio
import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.routing import APIRoute
from slowapi.middleware import SlowAPIMiddleware
from starlette.middleware.sessions import SessionMiddleware
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from app.api.health import check_dependencies
from app.api.health import router as health_router
from app.api.router import api_router
from app.core.config import settings
from app.core.database import engine
from app.core.exceptions.handlers import register_exception_handlers
from app.core.logging import configure_logging
from app.core.middleware import OriginCheckMiddleware, RequestIdMiddleware
from app.core.rate_limit import limiter
from app.core.redis import redis_client
from app.modules.notifications.inbox import run_digests_forever

logger = logging.getLogger("app")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    configure_logging(debug=settings.is_development)
    checks = await check_dependencies()
    logger.info("%s API starting (%s) - %s", settings.APP_NAME, settings.APP_ENV, checks)
    if not settings.REQUIRE_EMAIL_VERIFICATION:
        log = logger.warning if settings.is_production else logger.info
        log("Email verification is OFF: users can sign in without verifying their email")
    # Digest emails of notifications, every few minutes
    digests = asyncio.create_task(run_digests_forever())
    yield
    digests.cancel()
    await engine.dispose()
    await redis_client.aclose()
    logger.info("%s API stopped", settings.APP_NAME)


def _operation_id(route: APIRoute) -> str:
    """Clean names for the generated frontend client: `auth-login` → `authLogin`."""
    return f"{route.tags[0]}-{route.name}" if route.tags else route.name


def create_app() -> FastAPI:
    app = FastAPI(
        title=f"{settings.APP_NAME} API",
        version="0.1.0",
        lifespan=lifespan,
        generate_unique_id_function=_operation_id,
        # Interactive docs off in production; openapi.json stays available for codegen
        docs_url=None if settings.is_production else "/docs",
        redoc_url=None,
    )

    app.state.limiter = limiter
    register_exception_handlers(app)

    # Middleware: the LAST added runs FIRST. Request order:
    # (ProxyHeaders, serverless only →) RequestId → CORS → OriginCheck → Session → SlowAPI → route
    app.add_middleware(SlowAPIMiddleware)
    app.add_middleware(
        SessionMiddleware,  # short-lived Google sign-in state only
        secret_key=settings.SESSION_SECRET.get_secret_value(),
        session_cookie="oauth_state",
        max_age=600,
        same_site="lax",
        https_only=settings.COOKIE_SECURE,
    )
    app.add_middleware(
        OriginCheckMiddleware, allowed_origins=[*settings.allowed_origins, settings.API_URL]
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Content-Type", "Authorization", "X-Request-ID"],
        expose_headers=["X-Request-ID"],
    )
    app.add_middleware(RequestIdMiddleware)
    if settings.TRUST_PROXY_HEADERS:
        # Serverless: no `uvicorn --proxy-headers`, so the visitor's IP (for rate limits) is
        # read here, first of all, from the platform's X-Forwarded-For
        app.add_middleware(ProxyHeadersMiddleware, trusted_hosts="*")

    app.include_router(health_router)
    app.include_router(api_router)
    return app


app = create_app()
