"""Auth request/response schemas (replaces auth.interface.ts, auth.validation.ts and
requestUser.interface.ts)."""

import uuid
from typing import Annotated

from pydantic import EmailStr, StringConstraints

from app.shared.enums import AuthProvider, PlatformRole
from app.shared.schemas import ApiModel

PASSWORD_MIN_LENGTH = 10
PASSWORD_MAX_LENGTH = 128

NewPassword = Annotated[
    str, StringConstraints(min_length=PASSWORD_MIN_LENGTH, max_length=PASSWORD_MAX_LENGTH)
]
# Existing passwords are only length-capped (rules may have changed since they were set)
ExistingPassword = Annotated[str, StringConstraints(min_length=1, max_length=PASSWORD_MAX_LENGTH)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
OneTimeToken = Annotated[str, StringConstraints(min_length=10, max_length=200)]


# A page in the frontend to continue to after verifying (e.g. an invitation): a path only,
# so the verification link can't send anyone to another site
NextPath = Annotated[str, StringConstraints(max_length=300, pattern=r"^/([^/\\\s]\S*)?$")]


class SignupRequest(ApiModel):
    name: Name
    email: EmailStr
    password: NewPassword
    next: NextPath | None = None  # where the verification link leads after verifying


class LoginRequest(ApiModel):
    email: EmailStr
    password: ExistingPassword


class EmailRequest(ApiModel):
    email: EmailStr


class ResendVerificationRequest(EmailRequest):
    next: NextPath | None = None  # as in SignupRequest


class TokenRequest(ApiModel):
    token: OneTimeToken


class ResetPasswordRequest(ApiModel):
    token: OneTimeToken
    new_password: NewPassword


class ChangePasswordRequest(ApiModel):
    current_password: ExistingPassword
    new_password: NewPassword


class SetPasswordRequest(ApiModel):
    new_password: NewPassword


class CurrentUser(ApiModel):
    """The signed-in user: returned by /auth/me and injected into routes."""

    id: uuid.UUID
    email: str
    name: str
    image_url: str | None
    phone: str | None  # only ever sent to the user themselves
    email_verified: bool
    has_password: bool
    platform_role: PlatformRole
    linked_providers: list[AuthProvider]
    permissions: list[str]


class SignupResponse(ApiModel):
    """`verificationRequired: true` → show "check your email".
    `false` → the user is signed in (cookies are set) and `user` is filled in."""

    message: str
    verification_required: bool
    user: CurrentUser | None = None
