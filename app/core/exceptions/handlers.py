"""Global exception handlers (replaces `globalErrorHandler.ts` and `notFound.ts`).

Every error response has the same shape:

    {"success": false, "message": "...", "errorSources": [{"path": "", "message": "..."}]}

Details are shown only in development or for operational errors. Everything else gets
a generic message in production. `stack` is included in development only.
"""

import logging
import traceback
from collections.abc import Mapping
from http import HTTPStatus
from typing import cast

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from slowapi.errors import RateLimitExceeded
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.config import settings
from app.core.exceptions.app_error import AppError
from app.core.exceptions.db_errors import classify_db_error
from app.core.exceptions.messages import generic_message_for_status
from app.core.exceptions.validation_errors import validation_error_sources
from app.shared.schemas import ErrorResponse, ErrorSource

logger = logging.getLogger("app.errors")


def _error_response(
    *,
    status_code: int,
    message: str,
    error_sources: list[ErrorSource] | None,
    exc: BaseException,
    is_operational: bool,
    headers: Mapping[str, str] | None = None,
    code: str | None = None,
) -> JSONResponse:
    expose_details = settings.is_development or is_operational
    safe_message = generic_message_for_status(status_code)

    body = ErrorResponse(
        message=message if expose_details else safe_message,
        error_sources=(
            error_sources or [ErrorSource(path="", message=message)]
            if expose_details
            else [ErrorSource(path="", message=safe_message)]
        ),
        code=code if expose_details else None,
        stack="".join(traceback.format_exception(exc)) if settings.is_development else None,
    )
    return JSONResponse(
        status_code=status_code,
        content=body.model_dump(by_alias=True, exclude_none=True),
        headers=headers,
    )


async def app_error_handler(request: Request, exc: Exception) -> JSONResponse:
    err = cast(AppError, exc)
    if not err.is_operational:
        logger.error("Non-operational AppError: %s", err.message, exc_info=err)
    return _error_response(
        status_code=err.status_code,
        message=err.message,
        error_sources=None,
        exc=err,
        is_operational=err.is_operational,
        code=err.code,
    )


async def validation_error_handler(request: Request, exc: Exception) -> JSONResponse:
    err = cast(RequestValidationError, exc)
    return _error_response(
        status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
        message="Validation error",
        error_sources=validation_error_sources(err.errors()),
        exc=exc,
        is_operational=True,
    )


async def http_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    err = cast(StarletteHTTPException, exc)
    if err.status_code == HTTPStatus.NOT_FOUND and err.detail == "Not Found":
        message = f"Route {request.url.path} Not Found"
    else:
        message = str(err.detail)
    return _error_response(
        status_code=err.status_code,
        message=message,
        error_sources=None,
        exc=err,
        is_operational=True,
        headers=err.headers,
    )


async def rate_limit_handler(request: Request, exc: Exception) -> JSONResponse:
    return _error_response(
        status_code=HTTPStatus.TOO_MANY_REQUESTS,
        message="Too many requests, please try again later.",
        error_sources=None,
        exc=exc,
        is_operational=True,
    )


async def database_error_handler(request: Request, exc: Exception) -> JSONResponse:
    info = classify_db_error(cast(SQLAlchemyError, exc))
    if not info.is_operational:
        logger.error("Database error", exc_info=exc)
    detail = str(exc).splitlines()[0] if settings.is_development else info.message
    return _error_response(
        status_code=info.status_code,
        message=info.message,
        error_sources=[ErrorSource(path=info.code or "", message=detail)],
        exc=exc,
        is_operational=info.is_operational,
    )


async def unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled error on %s %s", request.method, request.url.path, exc_info=exc)
    return _error_response(
        status_code=HTTPStatus.INTERNAL_SERVER_ERROR,
        message=str(exc) or "Internal Server Error",
        error_sources=None,
        exc=exc,
        is_operational=False,
    )


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, app_error_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)
    app.add_exception_handler(RateLimitExceeded, rate_limit_handler)
    app.add_exception_handler(SQLAlchemyError, database_error_handler)
    app.add_exception_handler(Exception, unhandled_error_handler)
