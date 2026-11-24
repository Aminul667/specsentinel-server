import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions.app_error import AppError
from app.modules import access
from app.modules.auth.permissions import Permission
from app.modules.exports.document import build_document
from app.modules.exports.excel import build_xlsx
from app.modules.exports.models import SpecExport
from app.modules.exports.pdf import build_pdf
from app.modules.exports.schemas import MEDIA_TYPES, ExportFormat
from app.modules.exports.word import build_docx
from app.modules.reviews.models import SpecReview
from app.modules.specs.content import read_content
from app.modules.specs.models import spec_identifier, version_label
from app.modules.specs.service import DATASET_TYPE_NAMES, load_version
from app.modules.users.models import User
from app.shared.enums import ReviewOutcome

BUILDERS = {
    ExportFormat.XLSX: build_xlsx,
    ExportFormat.DOCX: build_docx,
    ExportFormat.PDF: build_pdf,
}


@dataclass(frozen=True)
class ExportFile:
    filename: str  # SPEC-1001-PPK-v2.xlsx
    media_type: str
    content: bytes


async def export_version(
    db: AsyncSession, user: User, spec_id: uuid.UUID, number: int, file_format: ExportFormat
) -> ExportFile:
    """One version as a file (drafts too, marked as not approved), recorded as exported."""
    spec, study, project, spec_access = await access.get_spec(db, user.id, spec_id)
    spec_access.require(Permission.EXPORT, "export this specification")
    version = await load_version(db, spec.id, number)
    label = version_label(spec_identifier(study.number, spec.dataset_type), number)
    content = read_content(version.content)
    if content is None:
        raise AppError(409, f"{label} has no content to export yet.")

    approval = (
        await db.execute(
            select(SpecReview.decided_at, User.name)
            .outerjoin(User, User.id == SpecReview.decided_by_id)
            .where(
                SpecReview.version_id == version.id,
                SpecReview.outcome == ReviewOutcome.APPROVED,
            )
        )
    ).first()
    approved_at, approved_by = approval if approval else (None, None)
    updated_by = (
        await db.scalar(select(User.name).where(User.id == version.updated_by_id))
        if version.updated_by_id
        else None
    )
    kind = spec.custom_name or f"{DATASET_TYPE_NAMES[spec.dataset_type.value]} specification"
    now = datetime.now(UTC)
    document = build_document(
        content=content,
        label=label,
        title=f"{kind}, study {study.number}",
        status=version.status,
        project=f"{project.code} · {project.title}" if project.title else project.code,
        study=study.number,
        updated=(version.updated_at, updated_by),
        exported=(now, user.name),
        approved=(approved_at, approved_by) if approved_at else None,
    )
    file = ExportFile(
        filename=f"{label}.{file_format.value}",
        media_type=MEDIA_TYPES[file_format],
        content=BUILDERS[file_format](document),
    )
    db.add(SpecExport(spec_id=spec.id, version_number=number, format=file_format, user_id=user.id))
    await db.commit()
    return file
