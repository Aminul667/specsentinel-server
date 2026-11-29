"""Test setup.

- Settings are forced to test values BEFORE the app is imported.
- Tests that use the `db` fixture need Postgres (`docker compose up -d`), its
  `specsentinel_test` database (on DATABASE_URL's server, or TEST_DATABASE_URL). The schema is
  created once per run and every table is emptied after each test. Without a database
  those tests are skipped, unless REQUIRE_DB=1 (CI) makes that an error.
- `outbox` captures emails instead of sending them.
"""

import os

from tests.database_url import test_database_url

os.environ.update(
    {
        "APP_ENV": "test",
        "DATABASE_URL": test_database_url(),
        "RATE_LIMIT_ENABLED": "false",
        "REQUIRE_EMAIL_VERIFICATION": "true",
        "RATE_LIMIT_STORAGE_URI": "memory://",
        "COOKIE_DOMAIN": "",
        "COOKIE_SECURE": "false",
        "API_URL": "http://testserver",
        "FRONTEND_URL": "http://frontend.test",
        "ACCESS_TOKEN_SECRET": "test-access-secret-0123456789abcdefghijkl",
        "REFRESH_TOKEN_SECRET": "test-refresh-secret-0123456789abcdefghijk",
        "SESSION_SECRET": "test-session-secret-0123456789abcdefghijk",
    }
)

from collections.abc import AsyncIterator, Callable, Coroutine
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import settings
from app.core.security import hash_password
from app.main import app
from app.models import Base
from app.modules.notifications.email import (
    EmailSender,
    OutgoingEmail,
    get_email_sender,
)
from app.modules.users import service as users_service
from app.modules.users.models import User
from app.shared.enums import PlatformRole

TEST_PASSWORD = "correct-horse-battery"


# --- Database ----------------------------------------------------------------------------


@pytest.fixture(scope="session")
async def db_engine() -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(settings.DATABASE_URL, poolclass=NullPool)
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.drop_all)
            await connection.run_sync(Base.metadata.create_all)
    except (OSError, SQLAlchemyError) as exc:
        await engine.dispose()
        if os.environ.get("REQUIRE_DB"):
            raise
        pytest.skip(
            f"Test database not reachable ({type(exc).__name__}). "
            "Start it with `docker compose up -d`."
        )
    yield engine
    await engine.dispose()


@pytest.fixture
async def db(db_engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    async with AsyncSession(db_engine, expire_on_commit=False) as session:
        yield session
    tables = ", ".join(table.name for table in Base.metadata.sorted_tables)
    async with db_engine.begin() as connection:
        await connection.execute(text(f"TRUNCATE {tables} CASCADE"))


# --- HTTP client -----------------------------------------------------------------------


@pytest.fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c


# --- Email -------------------------------------------------------------------------------


class FakeEmailSender(EmailSender):
    """Records emails instead of sending them (still renders templates, to catch errors)."""

    def __init__(self) -> None:
        super().__init__(settings)
        self.sent: list[OutgoingEmail] = []

    async def send(self, email: OutgoingEmail) -> None:
        self.build_message(email)
        self.sent.append(email)


@pytest.fixture
def outbox() -> Any:
    sender = FakeEmailSender()
    app.dependency_overrides[get_email_sender] = lambda: sender
    yield sender.sent
    app.dependency_overrides.pop(get_email_sender, None)


def token_from_email(email: OutgoingEmail) -> str:
    link = str(email.context["link"])
    return parse_qs(urlparse(link).query)["token"][0]


# --- Users -----------------------------------------------------------------------------


UserFactory = Callable[..., Coroutine[Any, Any, User]]


@pytest.fixture
def make_user(db: AsyncSession) -> UserFactory:
    async def factory(
        email: str = "ann@example.com",
        *,
        password: str | None = TEST_PASSWORD,
        verified: bool = True,
        role: PlatformRole = PlatformRole.USER,
        name: str = "Ann Example",
    ) -> User:
        user = await users_service.create_user(
            db,
            email=email,
            name=name,
            password_hash=hash_password(password) if password else None,
            email_verified=verified,
            platform_role=role,
        )
        await db.commit()
        return user

    return factory


async def login(client: httpx.AsyncClient, email: str, password: str = TEST_PASSWORD) -> None:
    response = await client.post("/v1/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
