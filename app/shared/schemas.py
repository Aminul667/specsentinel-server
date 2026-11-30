"""Base schema and common response models.

All API schemas extend `ApiModel`: Python code uses snake_case, JSON uses camelCase
(`error_sources` ↔ `errorSources`), matching what the frontend expects.
"""

from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, StringConstraints
from pydantic.alias_generators import to_camel

from app.shared.enums import MemberRole


class ApiModel(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        validate_by_name=True,
        validate_by_alias=True,
        serialize_by_alias=True,
        from_attributes=True,
    )


class ErrorSource(ApiModel):
    path: str
    message: str


class ErrorResponse(ApiModel):
    success: Literal[False] = False
    message: str
    error_sources: list[ErrorSource]
    # Machine-readable error code for errors the frontend handles specially
    code: str | None = None
    stack: str | None = None


# Codes the frontend may branch on. Add new ones here so they're documented in one place.
ERROR_CODES = {
    "invalid_credentials": "Wrong email or password",
    "email_not_verified": "Password is right but the email hasn't been verified yet",
    "account_blocked": "The account is blocked",
    "invitation_other_email": "Signed in with a different email than the invitation is for",
}


class InnerAccessRead(ApiModel):
    """No role on this project/study itself, but access to things inside it."""

    role: MemberRole  # the highest role there
    places: list[str]  # where, e.g. ["study 1001", "SPEC-1002-PPK"]


class MessageResponse(ApiModel):
    message: str


# Declare on routers so error types appear in OpenAPI (and in the generated frontend client)
ERROR_RESPONSES: dict[int | str, dict[str, object]] = {
    400: {"model": ErrorResponse},
    401: {"model": ErrorResponse},
    403: {"model": ErrorResponse},
    404: {"model": ErrorResponse},
    409: {"model": ErrorResponse},
    422: {"model": ErrorResponse},
    429: {"model": ErrorResponse},
}


# --- Reusable field types -------------------------------------------------------------


def blank_to_none(value: object) -> object:
    """Trims text; blank text becomes None (for optional fields, where "" clears them)."""
    if isinstance(value, str):
        value = value.strip()
        return value or None
    return value


# Optional free text: trimmed; "" becomes None (clears the field on update)
# (the length limit sits on the text type, so None is always allowed)
OptionalShortText = Annotated[
    Annotated[str, StringConstraints(max_length=50)] | None, BeforeValidator(blank_to_none)
]
OptionalName = Annotated[
    Annotated[str, StringConstraints(max_length=100)] | None, BeforeValidator(blank_to_none)
]
OptionalTitle = Annotated[
    Annotated[str, StringConstraints(max_length=200)] | None, BeforeValidator(blank_to_none)
]
OptionalLongText = Annotated[
    Annotated[str, StringConstraints(max_length=5000)] | None, BeforeValidator(blank_to_none)
]


# Short identifiers such as project codes (BX-100) and study numbers (1001): letters,
# digits, ".", "_" and "-"; stored uppercase.
Identifier = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, to_upper=True, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,39}$"
    ),
]
