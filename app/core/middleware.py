"""HTTP middleware: request IDs + access log, and the CSRF origin check."""

import logging
import time
import uuid
from collections.abc import Iterable

from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response
from starlette.types import ASGIApp

from app.core.logging import request_id_ctx
from app.shared.schemas import ErrorResponse, ErrorSource

access_logger = logging.getLogger("app.access")

REQUEST_ID_HEADER = "X-Request-ID"
_SAFE_METHODS = {"GET", "HEAD", "OPTIONS", "TRACE"}


class RequestIdMiddleware(BaseHTTPMiddleware):
    """Gives every request an ID (or reuses the caller's), logs the request, and
    returns the ID in the `X-Request-ID` response header."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        incoming = request.headers.get(REQUEST_ID_HEADER, "")
        request_id = incoming if 0 < len(incoming) <= 64 else uuid.uuid4().hex
        token = request_id_ctx.set(request_id)
        started = time.perf_counter()
        try:
            response = await call_next(request)
            duration_ms = (time.perf_counter() - started) * 1000
            response.headers[REQUEST_ID_HEADER] = request_id
            access_logger.info(
                "%s %s %s %.1fms",
                request.method,
                request.url.path,
                response.status_code,
                duration_ms,
            )
            return response
        finally:
            request_id_ctx.reset(token)


class OriginCheckMiddleware(BaseHTTPMiddleware):
    """CSRF protection for cookie-authenticated requests.

    Browsers send an `Origin` header on cross-origin and POST requests. A state-changing
    request whose Origin isn't one of ours is rejected. Requests without an Origin
    (server-to-server, curl, tests) are allowed: CSRF needs a browser, and browsers
    always send it.
    """

    def __init__(self, app: ASGIApp, allowed_origins: Iterable[str]) -> None:
        super().__init__(app)
        self.allowed_origins = {origin.rstrip("/") for origin in allowed_origins}

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        if request.method not in _SAFE_METHODS:
            origin = request.headers.get("origin")
            if origin is not None and origin.rstrip("/") not in self.allowed_origins:
                body = ErrorResponse(
                    message="Request origin is not allowed.",
                    error_sources=[ErrorSource(path="origin", message="Origin not allowed")],
                )
                return JSONResponse(
                    status_code=403, content=body.model_dump(by_alias=True, exclude_none=True)
                )
        return await call_next(request)
