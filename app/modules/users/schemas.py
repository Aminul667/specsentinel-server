import uuid
from datetime import datetime
from typing import Annotated

import phonenumbers
from pydantic import AfterValidator, BeforeValidator, StringConstraints

from app.shared.enums import PlatformRole, UserStatus
from app.shared.schemas import ApiModel

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


def _blank_to_none(value: object) -> object:
    return None if isinstance(value, str) and not value.strip() else value


def _international_phone(value: str) -> str:
    """A valid phone number with its country code, stored as E.164 (+8801712345678)."""
    try:
        number = phonenumbers.parse(value, None)
    except phonenumbers.NumberParseException:
        number = None
    if number is None or not phonenumbers.is_valid_number(number):
        raise ValueError("Enter a valid phone number with its country code, e.g. +880 1712 345678.")
    return phonenumbers.format_number(number, phonenumbers.PhoneNumberFormat.E164)


# Blank clears it
Phone = Annotated[
    Annotated[str, StringConstraints(max_length=32), AfterValidator(_international_phone)] | None,
    BeforeValidator(_blank_to_none),
]


class UserRead(ApiModel):
    """A user as seen by platform admins."""

    id: uuid.UUID
    email: str
    name: str
    image_url: str | None
    email_verified: bool
    has_password: bool
    platform_role: PlatformRole
    status: UserStatus
    last_login_at: datetime | None
    created_at: datetime


class UserUpdate(ApiModel):
    """Change your profile; leave a field out to keep it."""

    name: Name | None = None
    phone: Phone = None  # null or blank removes it
