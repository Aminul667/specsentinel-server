import uuid
from datetime import datetime
from typing import Annotated

from pydantic import Field, StringConstraints

from app.modules.reviews.schemas import PersonRead
from app.modules.specs.content import RowId
from app.shared.schemas import ApiModel

CommentText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=5000)
]
ColumnId = Annotated[str, StringConstraints(pattern=r"^[a-z0-9]{1,32}$")]


MAX_MENTIONS = 20


class CommentBody(ApiModel):
    body: CommentText
    # People @mentioned (the text shows "@Name"); they must be able to see the specification
    mention_ids: Annotated[
        list[uuid.UUID], Field(default_factory=list[uuid.UUID], max_length=MAX_MENTIONS)
    ]


class ThreadCreate(CommentBody):
    """Start a thread on a cell (`column_id` given) or on a whole row."""

    row_id: RowId
    column_id: ColumnId | None = None


class CommentRead(ApiModel):
    id: uuid.UUID
    author: PersonRead | None  # None if their account is gone
    body: str
    created_at: datetime
    edited_at: datetime | None
    mentions: Annotated[list[PersonRead], Field(default_factory=list[PersonRead])]


class ThreadRead(ApiModel):
    id: uuid.UUID
    row_id: str
    column_id: str | None  # None: about the whole row
    created_at: datetime
    resolved_at: datetime | None  # None: open
    resolved_by: PersonRead | None
    comments: list[CommentRead]  # oldest first; the first one started the thread
