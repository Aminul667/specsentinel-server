"""Where the tests' database is, worked out before the app reads its settings."""

import os

from dotenv import dotenv_values


def test_database_url() -> str:
    """TEST_DATABASE_URL, else the specsentinel_test database on DATABASE_URL's server (.env)."""
    if url := os.environ.get("TEST_DATABASE_URL"):
        return url
    base = os.environ.get("DATABASE_URL") or dotenv_values(".env").get("DATABASE_URL") or ""
    if "/" not in base:
        raise RuntimeError("Set DATABASE_URL in .env (or TEST_DATABASE_URL) to run the tests.")
    return f"{base.rsplit('/', 1)[0]}/specsentinel_test"
