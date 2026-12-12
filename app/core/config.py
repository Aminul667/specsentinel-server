"""Application settings, loaded and validated from environment variables / `.env`.

Add a new setting here (with a type and, if optional, a default) and to `.env.example`.
A missing or invalid required setting stops the app at startup with a clear error.
"""

import re
from functools import lru_cache
from typing import Literal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

AppEnv = Literal["development", "test", "staging", "production"]

_MIN_SECRET_LENGTH = 32

_MAILBOX = r"[^@\s<>\"',]+@[^@\s<>\"',]+\.[^@\s<>\"',]+"
_SENDER = re.compile(rf"(?:[^<>]*<{_MAILBOX}>|{_MAILBOX})")


def sender_address(value: str) -> str:
    """SMTP_FROM, checked: `address` or `Name <address>`. Quotes around the whole value are
    dropped (a .env file strips them, but hosts' settings pages such as Vercel's keep them,
    and the mail library then refuses the address)."""
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        value = value[1:-1].strip()
    if not _SENDER.fullmatch(value):
        raise ValueError(
            f"SMTP_FROM must be an address or Name <address> (the address in < >), not {value!r}"
        )
    return value


def asyncpg_url(url: str) -> str:
    """A PostgreSQL address as SQLAlchemy's asyncpg driver takes it, so a host's own format can be
    pasted as it is (Neon: `postgresql://…?sslmode=require&channel_binding=require`): the
    `+asyncpg` driver, and `ssl=` for `sslmode=` (asyncpg has no channel_binding: it's dropped).
    Anything else is left as it is."""
    parts = urlsplit(url)
    scheme = {"postgres": "postgresql+asyncpg", "postgresql": "postgresql+asyncpg"}.get(
        parts.scheme, parts.scheme
    )
    query = [
        ("ssl" if key == "sslmode" else key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if key != "channel_binding"
    ]
    return urlunsplit(parts._replace(scheme=scheme, query=urlencode(query)))


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # --- App ---
    APP_ENV: AppEnv = "development"
    APP_NAME: str = "SpecSentinel"
    API_URL: str
    FRONTEND_URL: str
    COOKIE_DOMAIN: str | None = None
    COOKIE_SECURE: bool = True
    # Serverless (Vercel): read the visitor's IP from X-Forwarded-For in the app (a normal
    # server gets it from `uvicorn --proxy-headers`). See docs/deployment.md.
    TRUST_PROXY_HEADERS: bool = False

    # --- Database / Redis ---
    DATABASE_URL: str
    # DATABASE_URL is a transaction pooler (Neon's "-pooler" host, PgBouncer), as on Vercel:
    # no pool of our own and no named prepared statements. See docs/deployment.md.
    DATABASE_POOLER: bool = False
    REDIS_URL: str
    RATE_LIMIT_ENABLED: bool = True
    RATE_LIMIT_DEFAULT: str = "100/minute"
    RATE_LIMIT_STORAGE_URI: str | None = None  # defaults to REDIS_URL

    # --- Tokens ---
    ACCESS_TOKEN_SECRET: SecretStr
    REFRESH_TOKEN_SECRET: SecretStr
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 15
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    # A refresh token reused within this window (e.g. two tabs refreshing at once)
    # is rejected without being treated as theft.
    REFRESH_REUSE_GRACE_SECONDS: int = 10
    EMAIL_VERIFY_TOKEN_EXPIRE_HOURS: int = 24
    PASSWORD_RESET_TOKEN_EXPIRE_MINUTES: int = 60
    # How long an invitation link works (accepting also needs the invited, verified email)
    INVITATION_EXPIRE_HOURS: int = 72
    # When False, users can sign in before verifying their email (a verification email is
    # still sent). Defaults to True so a missing setting is the safe choice.
    REQUIRE_EMAIL_VERIFICATION: bool = True
    SESSION_SECRET: SecretStr
    JWT_ALGORITHM: str = "HS256"

    # --- Email ---
    SMTP_HOST: str
    SMTP_PORT: int = 587
    SMTP_USER: str | None = None
    SMTP_PASSWORD: SecretStr | None = None
    SMTP_FROM: str
    SMTP_USE_TLS: bool = False
    SMTP_START_TLS: bool = False
    # Shown in every email's footer when set
    SUPPORT_EMAIL: str | None = None
    COMPANY_ADDRESS: str | None = None

    # --- Google ---
    GOOGLE_CLIENT_ID: str
    GOOGLE_CLIENT_SECRET: SecretStr
    GOOGLE_REDIRECT_URI: str

    # --- File storage: Cloudflare R2 (S3-compatible) for profile images ---
    # Unset: uploads answer 503.
    R2_ACCOUNT_ID: str | None = None
    R2_ACCESS_KEY_ID: str | None = None
    R2_SECRET_ACCESS_KEY: SecretStr | None = None
    R2_BUCKET: str | None = None
    R2_PUBLIC_URL: str | None = None  # where the bucket's files are public, no trailing /

    @field_validator(
        "COOKIE_DOMAIN",
        "SMTP_USER",
        "RATE_LIMIT_STORAGE_URI",
        "SUPPORT_EMAIL",
        "COMPANY_ADDRESS",
        "R2_ACCOUNT_ID",
        "R2_ACCESS_KEY_ID",
        "R2_BUCKET",
        "R2_PUBLIC_URL",
        mode="before",
    )
    @classmethod
    def _empty_string_to_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("SMTP_PASSWORD", "R2_SECRET_ACCESS_KEY", mode="before")
    @classmethod
    def _empty_secret_to_none(cls, value: object) -> object:
        if isinstance(value, str) and not value:
            return None
        return value

    @field_validator("API_URL", "FRONTEND_URL", "R2_PUBLIC_URL")
    @classmethod
    def _strip_trailing_slash(cls, value: str | None) -> str | None:
        return value.rstrip("/") if value else value

    @field_validator("SMTP_FROM")
    @classmethod
    def _sender_address(cls, value: str) -> str:
        return sender_address(value)

    @field_validator("DATABASE_URL")
    @classmethod
    def _asyncpg_url(cls, value: str) -> str:
        return asyncpg_url(value)

    @model_validator(mode="after")
    def _check_production_secrets(self) -> "Settings":
        if self.APP_ENV in ("staging", "production"):
            for name in ("ACCESS_TOKEN_SECRET", "REFRESH_TOKEN_SECRET", "SESSION_SECRET"):
                secret: SecretStr = getattr(self, name)
                value = secret.get_secret_value()
                if len(value) < _MIN_SECRET_LENGTH or value.startswith("change-me"):
                    raise ValueError(f"{name} must be a random value of at least 32 characters")
            if self.ACCESS_TOKEN_SECRET == self.REFRESH_TOKEN_SECRET:
                raise ValueError("ACCESS_TOKEN_SECRET and REFRESH_TOKEN_SECRET must differ")
        return self

    @property
    def is_development(self) -> bool:
        return self.APP_ENV == "development"

    @property
    def is_production(self) -> bool:
        return self.APP_ENV == "production"

    @property
    def r2_endpoint(self) -> str | None:
        """Where to send uploads: the account's R2 endpoint."""
        return (
            f"https://{self.R2_ACCOUNT_ID}.r2.cloudflarestorage.com" if self.R2_ACCOUNT_ID else None
        )

    @property
    def rate_limit_storage_uri(self) -> str:
        return self.RATE_LIMIT_STORAGE_URI or self.REDIS_URL

    @property
    def allowed_origins(self) -> list[str]:
        """Origins allowed to make credentialed requests (CORS + CSRF origin check)."""
        return [self.FRONTEND_URL]


@lru_cache
def get_settings() -> Settings:
    return Settings()  # pyright: ignore[reportCallIssue]  # values come from the environment


settings = get_settings()
