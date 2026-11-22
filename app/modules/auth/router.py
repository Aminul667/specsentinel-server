"""Auth endpoints: /v1/auth/*

Password:  signup → verify-email → login;  forgot-password → reset-password
Google:    GET google/login → Google → GET google/callback → redirect to the frontend
Session:   refresh (rotates tokens), logout, me
"""

import logging
from typing import Annotated
from urllib.parse import urlencode

from authlib.integrations.starlette_client import OAuthError
from fastapi import APIRouter, Query, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse

from app.api.deps import CurrentUserDep, CurrentUserModelDep, DbSession
from app.core.config import settings
from app.core.exceptions.app_error import AppError
from app.core.oauth import oauth
from app.core.rate_limit import (
    AUTH_EMAIL_LIMIT,
    AUTH_LOGIN_LIMIT,
    AUTH_REFRESH_LIMIT,
    AUTH_SIGNUP_LIMIT,
    limiter,
)
from app.modules.auth import google, service
from app.modules.auth.cookies import (
    REFRESH_TOKEN_COOKIE,
    clear_auth_cookies,
    set_auth_cookies,
    set_session_hint,
)
from app.modules.auth.schemas import (
    ChangePasswordRequest,
    CurrentUser,
    EmailRequest,
    LoginRequest,
    ResendVerificationRequest,
    ResetPasswordRequest,
    SetPasswordRequest,
    SignupRequest,
    SignupResponse,
    TokenRequest,
)
from app.modules.notifications.service import NotifierDep
from app.shared.schemas import ERROR_RESPONSES, ErrorResponse, ErrorSource, MessageResponse

logger = logging.getLogger("app.auth")

router = APIRouter(prefix="/auth", tags=["auth"], responses=ERROR_RESPONSES)

_POST_LOGIN_REDIRECT_KEY = "post_login_redirect"
_CHECK_EMAIL = "If the details are valid, we've sent you an email. Please check your inbox."


def _client_info(request: Request) -> service.ClientInfo:
    return service.ClientInfo(
        user_agent=request.headers.get("user-agent"),
        ip_address=request.client.host if request.client else None,
    )


def _safe_next_path(next_path: str | None) -> str:
    """Only allow relative paths on our own frontend (no open redirects)."""
    if (
        next_path
        and next_path.startswith("/")
        and not next_path.startswith("//")
        and "\\" not in next_path
        and "\n" not in next_path
    ):
        return next_path
    return "/"


# --- Email + password ------------------------------------------------------------------


@router.post("/signup", response_model=SignupResponse)
@limiter.limit(AUTH_SIGNUP_LIMIT)
async def signup(
    request: Request,
    data: SignupRequest,
    response: Response,
    db: DbSession,
    notifier: NotifierDep,
) -> SignupResponse:
    """Create an account. A verification email is always sent.

    - Verification required (REQUIRE_EMAIL_VERIFICATION=true): `verificationRequired: true`,
      same response whether or not the email is already registered.
    - Not required: the user is signed in immediately (cookies set, `user` returned);
      an already-registered email gets 409.
    """
    user = await service.signup(db, data, notifier)
    if user is None:
        return SignupResponse(message=_CHECK_EMAIL, verification_required=True)
    tokens = await service.start_session(db, user, _client_info(request))
    set_auth_cookies(response, access_token=tokens.access_token, refresh_token=tokens.refresh_token)
    return SignupResponse(
        message="Account created. We've also sent you an email to verify your address.",
        verification_required=False,
        user=await service.build_current_user(db, user),
    )


@router.post("/verify-email", response_model=CurrentUser)
async def verify_email(
    request: Request, data: TokenRequest, response: Response, db: DbSession
) -> CurrentUser:
    """Confirm the email with the token from the verification link, and sign in."""
    user = await service.verify_email(db, data.token)
    tokens = await service.start_session(db, user, _client_info(request))
    set_auth_cookies(response, access_token=tokens.access_token, refresh_token=tokens.refresh_token)
    return await service.build_current_user(db, user)


@router.post("/resend-verification", status_code=202, response_model=MessageResponse)
@limiter.limit(AUTH_EMAIL_LIMIT)
async def resend_verification(
    request: Request, data: ResendVerificationRequest, db: DbSession, notifier: NotifierDep
) -> MessageResponse:
    """Send a new verification email. Same response whether or not the email exists."""
    await service.resend_verification(db, data.email, notifier, data.next)
    return MessageResponse(message=_CHECK_EMAIL)


@router.post("/login", response_model=CurrentUser)
@limiter.limit(AUTH_LOGIN_LIMIT)
async def login(
    request: Request, data: LoginRequest, response: Response, db: DbSession
) -> CurrentUser:
    """Sign in with email and password; sets the auth cookies.

    Errors carry a `code`: `invalid_credentials`, `email_not_verified` or `account_blocked`.
    """
    user = await service.authenticate(db, data.email, data.password)
    tokens = await service.start_session(db, user, _client_info(request))
    set_auth_cookies(response, access_token=tokens.access_token, refresh_token=tokens.refresh_token)
    return await service.build_current_user(db, user)


@router.post("/forgot-password", status_code=202, response_model=MessageResponse)
@limiter.limit(AUTH_EMAIL_LIMIT)
async def forgot_password(
    request: Request, data: EmailRequest, db: DbSession, notifier: NotifierDep
) -> MessageResponse:
    """Email a password-reset link. Same response whether or not the email exists."""
    await service.forgot_password(db, data.email, notifier)
    return MessageResponse(message=_CHECK_EMAIL)


@router.post("/reset-password", status_code=204)
async def reset_password(data: ResetPasswordRequest, db: DbSession) -> Response:
    """Set a new password using the token from the reset email. Signs out all sessions."""
    await service.reset_password(db, data.token, data.new_password)
    response = Response(status_code=204)
    clear_auth_cookies(response)
    return response


@router.post("/change-password", response_model=CurrentUser)
async def change_password(
    request: Request,
    data: ChangePasswordRequest,
    response: Response,
    user: CurrentUserModelDep,
    db: DbSession,
) -> CurrentUser:
    """Change password. Other sessions are signed out; this one gets new tokens."""
    await service.change_password(db, user, data.current_password, data.new_password)
    tokens = await service.start_session(db, user, _client_info(request))
    set_auth_cookies(response, access_token=tokens.access_token, refresh_token=tokens.refresh_token)
    return await service.build_current_user(db, user)


@router.post("/set-password", response_model=CurrentUser)
async def set_password(
    data: SetPasswordRequest, user: CurrentUserModelDep, db: DbSession
) -> CurrentUser:
    """Add a password to an account that signs in with Google only."""
    await service.set_password(db, user, data.new_password)
    return await service.build_current_user(db, user)


# --- Session ---------------------------------------------------------------------------


@router.post(
    "/refresh",
    response_model=CurrentUser,
    responses={409: {"model": ErrorResponse, "description": "Refreshed in parallel; retry"}},
)
@limiter.limit(AUTH_REFRESH_LIMIT)
async def refresh(request: Request, response: Response, db: DbSession) -> CurrentUser | Response:
    """Exchange the refresh-token cookie for a new token pair.

    401 → sign the user out on the frontend. 409 → another tab refreshed at the same
    moment; just retry the original request (the new cookies are already set)."""
    raw = request.cookies.get(REFRESH_TOKEN_COOKIE)
    if not raw:
        raise AppError(401, "Not authenticated.")
    try:
        user, tokens = await service.refresh_session(db, raw, _client_info(request))
    except service.RefreshRaceError:
        raise
    except AppError as exc:
        if exc.status_code != 401:
            raise
        # Clear the dead cookies so the browser stops sending them
        body = ErrorResponse(
            message=exc.message, error_sources=[ErrorSource(path="", message=exc.message)]
        )
        failed = JSONResponse(
            status_code=401, content=body.model_dump(by_alias=True, exclude_none=True)
        )
        clear_auth_cookies(failed)
        return failed
    set_auth_cookies(response, access_token=tokens.access_token, refresh_token=tokens.refresh_token)
    return await service.build_current_user(db, user)


@router.post("/logout", status_code=204)
async def logout(request: Request, db: DbSession) -> Response:
    """Revoke this device's session and clear the cookies. Always succeeds."""
    await service.end_session(db, request.cookies.get(REFRESH_TOKEN_COOKIE))
    response = Response(status_code=204)
    clear_auth_cookies(response)
    return response


@router.get("/me", response_model=CurrentUser)
async def me(user: CurrentUserDep, response: Response) -> CurrentUser:
    """The signed-in user: profile, linked sign-in providers and permissions."""
    set_session_hint(response)
    return user


# --- Google ----------------------------------------------------------------------------


@router.get("/google/login", response_class=RedirectResponse, status_code=302)
async def google_login(
    request: Request,
    next_path: Annotated[str | None, Query(alias="next", max_length=500)] = None,
) -> Response:
    """Start Google sign-in (also used for sign-up). Open this URL in the browser, not
    with fetch. `next` is the frontend path to return to afterwards."""
    request.session[_POST_LOGIN_REDIRECT_KEY] = _safe_next_path(next_path)
    redirect: Response = await oauth.google.authorize_redirect(
        request, settings.GOOGLE_REDIRECT_URI
    )
    return redirect


@router.get("/google/callback", include_in_schema=False)
async def google_callback(request: Request, db: DbSession) -> RedirectResponse:
    """Google redirects here. We sign the user in and redirect to the frontend."""
    next_path = _safe_next_path(request.session.pop(_POST_LOGIN_REDIRECT_KEY, None))
    try:
        token = await oauth.google.authorize_access_token(request)
        profile = google.GoogleProfile.from_userinfo(token.get("userinfo") or {})
        user = await google.sign_in_with_google(db, profile)
        tokens = await service.start_session(db, user, _client_info(request))
    except OAuthError as exc:
        logger.warning("Google sign-in failed: %s", exc.error)
        return _frontend_login_error("google_failed")
    except AppError as exc:
        await db.rollback()
        code = "account_blocked" if exc.status_code == 403 else "google_failed"
        if exc.status_code == 409:
            code = "google_account_conflict"
        logger.info("Google sign-in rejected: %s", exc.message)
        return _frontend_login_error(code)

    response = RedirectResponse(f"{settings.FRONTEND_URL}{next_path}", status_code=302)
    set_auth_cookies(response, access_token=tokens.access_token, refresh_token=tokens.refresh_token)
    return response


def _frontend_login_error(code: str) -> RedirectResponse:
    return RedirectResponse(
        f"{settings.FRONTEND_URL}/login?{urlencode({'error': code})}", status_code=302
    )


@router.delete("/google", response_model=CurrentUser)
async def unlink_google(user: CurrentUserModelDep, db: DbSession) -> CurrentUser:
    """Unlink Google from the account (only if a password is set)."""
    await google.unlink_google(db, user)
    return await service.build_current_user(db, user)
