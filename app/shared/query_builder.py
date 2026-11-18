"""Apply search, filters, sorting and pagination to a SQLAlchemy query.

    stmt = select(User).where(User.deleted_at.is_(None))
    rows, total = await paginate(
        db, stmt, params,
        searchable=[User.name, User.email],
        sortable={"createdAt": User.created_at, "name": User.name},
        filters={User.status: status},   # only non-None values are applied
    )
    return Page.create(rows, total=total, params=params)

Only columns you list are searchable/sortable, so clients can't sort or filter on
arbitrary columns.
"""

from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy import Select, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from app.core.exceptions.app_error import AppError
from app.shared.pagination import QueryParams

Column = InstrumentedAttribute[Any]


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def apply_query(
    stmt: Select[Any],
    params: QueryParams,
    *,
    searchable: Sequence[Column] = (),
    sortable: Mapping[str, Column] | None = None,
    default_sort: Column | None = None,
    filters: Mapping[Column, Any] | None = None,
) -> Select[Any]:
    if params.search_term and searchable:
        pattern = f"%{_escape_like(params.search_term)}%"
        stmt = stmt.where(or_(*(column.ilike(pattern, escape="\\") for column in searchable)))

    for column, value in (filters or {}).items():
        if value is not None:
            stmt = stmt.where(column == value)

    sort_column = default_sort
    if params.sort_by:
        if not sortable or params.sort_by not in sortable:
            allowed = ", ".join(sortable or {}) or "none"
            raise AppError(400, f"Cannot sort by '{params.sort_by}'. Allowed: {allowed}.")
        sort_column = sortable[params.sort_by]
    if sort_column is not None:
        stmt = stmt.order_by(
            sort_column.asc() if params.sort_order == "asc" else sort_column.desc()
        )

    return stmt


async def paginate(
    db: AsyncSession,
    stmt: Select[Any],
    params: QueryParams,
    *,
    searchable: Sequence[Column] = (),
    sortable: Mapping[str, Column] | None = None,
    default_sort: Column | None = None,
    filters: Mapping[Column, Any] | None = None,
) -> tuple[list[Any], int]:
    """Returns (rows for the requested page, total matching rows)."""
    stmt = apply_query(
        stmt,
        params,
        searchable=searchable,
        sortable=sortable,
        default_sort=default_sort,
        filters=filters,
    )
    count_stmt = select(func.count()).select_from(stmt.order_by(None).subquery())
    total = (await db.execute(count_stmt)).scalar_one()
    rows = (await db.execute(stmt.offset(params.offset).limit(params.limit))).scalars().all()
    return list(rows), total
