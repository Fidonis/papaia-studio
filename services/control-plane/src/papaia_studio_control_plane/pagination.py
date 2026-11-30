"""Keyset pagination with opaque page tokens.

Lists are ordered by ``(created_at, id)``, oldest first by default or newest
first with ``order=desc``, and continue strictly after the last returned row
in that order, so pages stay stable while rows are inserted (unlike offset
pagination) and every page costs one index range scan. Histories (versions,
releases, events) are read newest first; queues keep the default. The page token
is an opaque, URL-safe encoding of that key; clients must not parse it. A
token only positions a query that is already tenant-filtered, so a forged
token cannot reach other tenants' rows. A token is only valid with the
filters and the ``order`` of the request that returned it.
"""

from __future__ import annotations

import base64
import binascii
import json
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Any, Literal, Protocol

from fastapi import Depends, Query
from pydantic import BaseModel
from sqlalchemy import Select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from papaia_studio_control_plane.errors import ProblemError

__all__ = ["Page", "PageDep", "PageOrder", "PageParams", "page_params", "paginate"]

#: Direction of a paginated list by creation time.
type PageOrder = Literal["asc", "desc"]


class _Keyed(Protocol):
    id: Any
    created_at: Any


class Page[T](BaseModel):
    """One page of results."""

    items: list[T]
    next_page_token: str | None = None


@dataclass(frozen=True, slots=True)
class PageParams:
    """Validated page request."""

    limit: int
    after: tuple[datetime, uuid.UUID] | None
    order: PageOrder = "asc"


def encode_token(created_at: datetime, row_id: uuid.UUID) -> str:
    """Opaque token for the position after ``(created_at, row_id)``."""
    raw = json.dumps([created_at.isoformat(), str(row_id)], separators=(",", ":"))
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def decode_token(token: str) -> tuple[datetime, uuid.UUID]:
    """Inverse of :func:`encode_token`; 400 on malformed tokens."""
    try:
        padded = token + "=" * (-len(token) % 4)
        created, row_id = json.loads(base64.urlsafe_b64decode(padded.encode()))
        return datetime.fromisoformat(created), uuid.UUID(row_id)
    except (ValueError, TypeError, binascii.Error) as exc:
        raise ProblemError(400, "invalid_page_token", "The page token is not valid.") from exc


def page_params(
    limit: int = Query(50, ge=1, le=200, description="Maximum number of items"),
    page_token: str | None = Query(
        None, max_length=200, description="Opaque token from a previous page"
    ),
    order: Annotated[
        PageOrder,
        Query(
            description=(
                "Oldest first (`asc`, default) or newest first (`desc`) by creation time; "
                "a page token is only valid with the order that produced it"
            ),
        ),
    ] = "asc",
) -> PageParams:
    """FastAPI dependency for paginated list endpoints."""
    return PageParams(
        limit=limit, after=decode_token(page_token) if page_token else None, order=order
    )


async def paginate[M: _Keyed](
    session: AsyncSession,
    query: Select[M],
    created_col: InstrumentedAttribute[datetime],
    id_col: InstrumentedAttribute[uuid.UUID],
    params: PageParams,
) -> tuple[Sequence[M], str | None]:
    """Run ``query`` for one page; returns rows and the next token (or ``None``)."""
    key = tuple_(created_col, id_col)
    if params.order == "desc":
        if params.after is not None:
            query = query.where(key < tuple_(*params.after))
        query = query.order_by(created_col.desc(), id_col.desc())
    else:
        if params.after is not None:
            query = query.where(key > tuple_(*params.after))
        query = query.order_by(created_col, id_col)
    query = query.limit(params.limit + 1)
    rows: list[M] = list((await session.execute(query)).scalars().all())
    if len(rows) <= params.limit:
        return rows, None
    rows = rows[: params.limit]
    last = rows[-1]
    return rows, encode_token(last.created_at, last.id)


#: Dependency alias for list endpoints.
PageDep = Annotated[PageParams, Depends(page_params)]
