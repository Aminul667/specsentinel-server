"""Create the platform admin user (replaces the commented-out seedSuperAdmin).

Set SEED_ADMIN_EMAIL, SEED_ADMIN_PASSWORD (and optionally SEED_ADMIN_NAME) in .env, then:

    uv run poe seed

Safe to run more than once: an existing user with that email is promoted to admin.
"""

import asyncio
import os
import sys

from app.core.database import SessionLocal, engine
from app.core.security import hash_password
from app.modules.users import service as users_service
from app.shared.enums import PlatformRole


async def seed_admin() -> None:
    email = os.environ.get("SEED_ADMIN_EMAIL", "").strip()
    password = os.environ.get("SEED_ADMIN_PASSWORD", "")
    name = os.environ.get("SEED_ADMIN_NAME", "Platform Admin").strip() or "Platform Admin"
    if not email or len(password) < 10:
        sys.exit("Set SEED_ADMIN_EMAIL and SEED_ADMIN_PASSWORD (min 10 characters) in .env")

    async with SessionLocal() as db:
        user = await users_service.get_by_email(db, email)
        if user is None:
            user = await users_service.create_user(
                db,
                email=email,
                name=name,
                password_hash=hash_password(password),
                email_verified=True,
                platform_role=PlatformRole.ADMIN,
            )
            action = "created"
        else:
            user.platform_role = PlatformRole.ADMIN
            action = "promoted to admin"
        await db.commit()
    await engine.dispose()
    print(f"Admin {user.email} {action}.")


if __name__ == "__main__":
    from dotenv import load_dotenv

    load_dotenv()
    asyncio.run(seed_admin())
