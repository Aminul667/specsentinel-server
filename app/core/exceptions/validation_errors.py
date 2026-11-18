"""Turn request validation errors into `errorSources` (replaces `handleZodError.ts`)."""

from collections.abc import Sequence
from typing import Any

from app.shared.schemas import ErrorSource

# FastAPI prefixes each error location with where the value came from
_LOCATION_PREFIXES = {"body", "query", "path", "header", "cookie"}


def validation_error_sources(errors: Sequence[Any]) -> list[ErrorSource]:
    sources: list[ErrorSource] = []
    for error in errors:
        loc = [str(part) for part in error.get("loc", ())]
        if loc and loc[0] in _LOCATION_PREFIXES:
            loc = loc[1:]
        sources.append(ErrorSource(path=" => ".join(loc), message=str(error.get("msg", ""))))
    return sources
