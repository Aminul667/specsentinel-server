"""Giving someone access directly in the database, for tests (the app does it through sharing).
The caller commits."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.specs.models import SpecMember
from app.modules.studies.models import StudyMember
from app.shared.enums import MemberRole


async def add_study_member(
    db: AsyncSession,
    study_id: uuid.UUID,
    user_id: uuid.UUID,
    role: MemberRole,
    added_by_id: uuid.UUID,
) -> None:
    db.add(StudyMember(study_id=study_id, user_id=user_id, role=role, added_by_id=added_by_id))


async def add_spec_member(
    db: AsyncSession,
    spec_id: uuid.UUID,
    user_id: uuid.UUID,
    role: MemberRole,
    added_by_id: uuid.UUID,
) -> None:
    db.add(SpecMember(spec_id=spec_id, user_id=user_id, role=role, added_by_id=added_by_id))
