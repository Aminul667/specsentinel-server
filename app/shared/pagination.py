"""List query parameters and the paginated response shape
(replaces `interfaces/query.interface.ts`).

    GET /v1/users?searchTerm=ann&page=2&limit=20&sortBy=createdAt&sortOrder=desc

    {"data": [...], "meta": {"page": 2, "limit": 20, "total": 57, "totalPages": 3}}
"""

from typing import Annotated, Literal

from fastapi import Query

from app.shared.schemas import ApiModel

MAX_PAGE_SIZE = 100


class QueryParams(ApiModel):
    search_term: str | None = None
    page: int = 1
    limit: int = 20
    sort_by: str | None = None
    sort_order: Literal["asc", "desc"] = "desc"

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.limit


def query_params(
    search_term: Annotated[str | None, Query(alias="searchTerm", max_length=200)] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 20,
    sort_by: Annotated[str | None, Query(alias="sortBy", max_length=64)] = None,
    sort_order: Annotated[Literal["asc", "desc"], Query(alias="sortOrder")] = "desc",
) -> QueryParams:
    """FastAPI dependency: `params: Annotated[QueryParams, Depends(query_params)]`."""
    return QueryParams(
        search_term=search_term.strip() if search_term else None,
        page=page,
        limit=limit,
        sort_by=sort_by,
        sort_order=sort_order,
    )


class PageMeta(ApiModel):
    page: int
    limit: int
    total: int
    total_pages: int


class Page[T](ApiModel):
    data: list[T]
    meta: PageMeta

    @classmethod
    def create(cls, items: list[T], *, total: int, params: QueryParams) -> "Page[T]":
        total_pages = (total + params.limit - 1) // params.limit if total else 0
        return cls(
            data=items,
            meta=PageMeta(
                page=params.page, limit=params.limit, total=total, total_pages=total_pages
            ),
        )
