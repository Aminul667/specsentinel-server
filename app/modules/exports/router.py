import uuid
from typing import Annotated

from fastapi import APIRouter, Path, Query, Request, Response

from app.api.deps import CurrentUserModelDep, DbSession
from app.core.rate_limit import EXPORT_LIMIT, limiter
from app.modules.exports import service
from app.modules.exports.schemas import MEDIA_TYPES, ExportFormat
from app.shared.schemas import ERROR_RESPONSES

router = APIRouter(tags=["exports"], responses=ERROR_RESPONSES)


@router.get(
    "/specs/{spec_id}/versions/{number}/export",
    response_class=Response,
    responses={
        200: {
            "description": "The file, as an attachment",
            "content": {media_type: {} for media_type in MEDIA_TYPES.values()},
        }
    },
)
@limiter.limit(EXPORT_LIMIT)
async def export_version(
    request: Request,
    spec_id: uuid.UUID,
    number: Annotated[int, Path(ge=1)],
    file_format: Annotated[ExportFormat, Query(alias="format")],
    user: CurrentUserModelDep,
    db: DbSession,
) -> Response:
    """Download a version as Excel (`xlsx`) or Word (`docx`); drafts are marked as not approved."""
    file = await service.export_version(db, user, spec_id, number, file_format)
    return Response(
        file.content,
        media_type=file.media_type,
        headers={"Content-Disposition": f'attachment; filename="{file.filename}"'},
    )
