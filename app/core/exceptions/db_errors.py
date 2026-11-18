"""Translate database errors into HTTP status codes and client-safe messages.

Replaces the Express `handlePrismaErrors.ts`. PostgreSQL reports a SQLSTATE code for
each error; we map the few that matter.
"""

from dataclasses import dataclass
from http import HTTPStatus

from sqlalchemy.exc import DBAPIError, InterfaceError, OperationalError, SQLAlchemyError


@dataclass(frozen=True)
class DbErrorInfo:
    status_code: int
    message: str
    code: str | None
    # Safe-to-show errors are caused by the request (e.g. a duplicate value),
    # not by a server problem.
    is_operational: bool


_SQLSTATE_MAP: dict[str, tuple[int, str]] = {
    "23505": (HTTPStatus.CONFLICT, "A record with this value already exists."),
    "23503": (
        HTTPStatus.CONFLICT,
        "This operation refers to a record that does not exist or is still in use.",
    ),
    "23502": (HTTPStatus.BAD_REQUEST, "A required value is missing."),
    "23514": (HTTPStatus.BAD_REQUEST, "A value is not allowed."),
    "22001": (HTTPStatus.BAD_REQUEST, "A value is too long."),
    "22P02": (HTTPStatus.BAD_REQUEST, "A value has an invalid format."),
    "57014": (HTTPStatus.GATEWAY_TIMEOUT, "The database operation timed out."),
}


def _sqlstate(exc: DBAPIError) -> str | None:
    orig = exc.orig
    for candidate in (orig, getattr(orig, "__cause__", None)):
        code = getattr(candidate, "sqlstate", None) or getattr(candidate, "pgcode", None)
        if isinstance(code, str):
            return code
    return None


def classify_db_error(exc: SQLAlchemyError) -> DbErrorInfo:
    # Connection problems: the database is down or unreachable
    if isinstance(exc, (OperationalError, InterfaceError)):
        return DbErrorInfo(
            HTTPStatus.SERVICE_UNAVAILABLE,
            "The database is temporarily unavailable.",
            None,
            is_operational=False,
        )

    if isinstance(exc, DBAPIError):
        code = _sqlstate(exc)
        if code in _SQLSTATE_MAP:
            status_code, message = _SQLSTATE_MAP[code]
            return DbErrorInfo(status_code, message, code, is_operational=status_code < 500)
        if code is not None and code.startswith("08"):  # connection exception class
            return DbErrorInfo(
                HTTPStatus.SERVICE_UNAVAILABLE,
                "The database is temporarily unavailable.",
                code,
                is_operational=False,
            )
        return DbErrorInfo(
            HTTPStatus.INTERNAL_SERVER_ERROR, "Database error.", code, is_operational=False
        )

    return DbErrorInfo(
        HTTPStatus.INTERNAL_SERVER_ERROR, "Database error.", None, is_operational=False
    )
