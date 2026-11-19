"""Auth cookies (replaces utils/token.ts + utils/cookie.ts).

- accessToken:  sent to every API route; domain COOKIE_DOMAIN (e.g. .specsentinel.com) so
                the Next.js server can read it too. Lives 15 minutes.
- refreshToken: only sent to /v1/auth/* on the API host. Lives as long as the session.
- signedIn:     "1" while a session exists (same lifetime as the refresh token), domain
                COOKIE_DOMAIN. Holds no credentials: it only lets the frontend's server
                know someone is probably signed in, to redirect between auth and app
                pages. The API never trusts it.

All are HttpOnly + SameSite=Lax (+ Secure).
"""

from starlette.responses import Response

from app.core.config import settings

ACCESS_TOKEN_COOKIE = "accessToken"
REFRESH_TOKEN_COOKIE = "refreshToken"
REFRESH_TOKEN_COOKIE_PATH = "/v1/auth"
SESSION_HINT_COOKIE = "signedIn"


def set_auth_cookies(response: Response, *, access_token: str, refresh_token: str) -> None:
    session_seconds = settings.REFRESH_TOKEN_EXPIRE_DAYS * 24 * 60 * 60
    response.set_cookie(
        ACCESS_TOKEN_COOKIE,
        access_token,
        max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        path="/",
        domain=settings.COOKIE_DOMAIN,
        secure=settings.COOKIE_SECURE,
        httponly=True,
        samesite="lax",
    )
    response.set_cookie(
        REFRESH_TOKEN_COOKIE,
        refresh_token,
        max_age=session_seconds,
        path=REFRESH_TOKEN_COOKIE_PATH,
        domain=None,  # host-only: the API host
        secure=settings.COOKIE_SECURE,
        httponly=True,
        samesite="lax",
    )
    set_session_hint(response)


def set_session_hint(response: Response) -> None:
    """(Re)set the `signedIn` hint. Also called by /auth/me, so a live session always
    has it (e.g. sessions created before the hint existed)."""
    response.set_cookie(
        SESSION_HINT_COOKIE,
        "1",
        max_age=settings.REFRESH_TOKEN_EXPIRE_DAYS * 24 * 60 * 60,
        path="/",
        domain=settings.COOKIE_DOMAIN,
        secure=settings.COOKIE_SECURE,
        httponly=True,
        samesite="lax",
    )


def clear_auth_cookies(response: Response) -> None:
    for name in (ACCESS_TOKEN_COOKIE, SESSION_HINT_COOKIE):
        response.delete_cookie(
            name,
            path="/",
            domain=settings.COOKIE_DOMAIN,
            secure=settings.COOKIE_SECURE,
            httponly=True,
            samesite="lax",
        )
    response.delete_cookie(
        REFRESH_TOKEN_COOKIE,
        path=REFRESH_TOKEN_COOKIE_PATH,
        secure=settings.COOKIE_SECURE,
        httponly=True,
        samesite="lax",
    )
