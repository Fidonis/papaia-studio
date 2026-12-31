"""``/internal/v1/app-catalog-fetch``: the gateway fetches remote app catalogs (ADR-0119).

The control plane has no route out. A gateway replica claims due sources
(each leased for ten minutes, ``SKIP LOCKED``), fetches index, signature and
the bundles not stored yet under its outbound rules, hands every bundle over
and reports the outcome. The control plane verifies everything again before
the copy in force changes. Only the gateway's credential opens these routes.

=========================================================  ==========================
``POST /app-catalog-fetch:claim``                          ``{items: [job]}``
``PUT  /app-catalog-fetch/{tenant}/{source}/bundles/{sha}``  ``{stored: bool}`` (raw body)
``POST /app-catalog-fetch/{tenant}/{source}:result``       ``{recorded, problem}``
=========================================================  ==========================
"""

from __future__ import annotations

import base64
import binascii
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Path, Request
from pydantic import BaseModel, ConfigDict, Field

from papaia_studio_control_plane.context import ContextDep, SessionDep, internal_caller
from papaia_studio_control_plane.errors import ProblemError
from papaia_studio_control_plane.services import app_catalog as service
from papaia_studio_core.app_catalog import CatalogLimits
from papaia_studio_core.app_catalog.signing import MAX_SIGNATURE_BYTES

__all__ = ["internal_router"]

internal_router = APIRouter(
    prefix="/internal/v1", tags=["internal"], dependencies=[Depends(internal_caller)]
)

Tenant = Annotated[str, Path(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")]
Source = Annotated[str, Path(pattern=r"^[a-z0-9][a-z0-9._-]{0,127}$")]
Sha = Annotated[str, Path(pattern=r"^[0-9a-f]{64}$")]
_LIMITS = CatalogLimits()


class ClaimIn(BaseModel):
    """How many sources the caller fetches now."""

    model_config = ConfigDict(extra="forbid")

    limit: Annotated[int, Field(ge=1, le=20)] = 5


class FetchJobOut(BaseModel):
    """A source to fetch: address, trust and what is stored already."""

    tenant: str
    source: str
    url: str
    etag: str | None
    publisher: str
    keys: list[dict[str, Any]]
    license_key_ref: str | None
    private_network: bool
    known: list[str]
    max_bytes: int


class ClaimOut(BaseModel):
    """Sources leased to the caller."""

    items: list[FetchJobOut]


class StoredOut(BaseModel):
    """``stored`` is false for a refused bundle (hash, size, lease, budget)."""

    stored: bool


class ResultIn(BaseModel):
    """What the gateway fetched (index and signature base64) or why it failed."""

    model_config = ConfigDict(extra="forbid")

    outcome: Literal["fetched", "not_modified", "failed"]
    problem: Annotated[str, Field(pattern=r"^[a-z_]{1,64}$")] | None = None
    index: Annotated[str, Field(max_length=(_LIMITS.max_index_bytes * 4) // 3 + 8)] | None = None
    signature: Annotated[str, Field(max_length=(MAX_SIGNATURE_BYTES * 4) // 3 + 8)] | None = None
    etag: Annotated[str, Field(max_length=256)] | None = None


class ResultOut(BaseModel):
    """``recorded`` false: unknown or not leased; ``problem``: what was stored as refusal."""

    recorded: bool
    problem: str | None


def _b64(value: str | None) -> bytes | None:
    if value is None:
        return None
    try:
        return base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ProblemError(422, "invalid_body", "index and signature must be base64.") from exc


@internal_router.post("/app-catalog-fetch:claim", response_model=ClaimOut)
async def claim(body: ClaimIn, ctx: ContextDep, session: SessionDep) -> ClaimOut:
    """Lease up to ``limit`` due sources."""
    jobs = await service.claim_fetches(ctx, session, body.limit, ctx.clock())
    return ClaimOut(
        items=[
            FetchJobOut(
                tenant=j.tenant,
                source=j.source,
                url=j.url,
                etag=j.etag,
                publisher=j.publisher,
                keys=list(service.job_keys(j)),
                license_key_ref=j.license_key_ref,
                private_network=j.private_network,
                known=list(j.known),
                max_bytes=j.max_bytes,
            )
            for j in jobs
        ]
    )


@internal_router.put(
    "/app-catalog-fetch/{tenant}/{source}/bundles/{sha256}", response_model=StoredOut
)
async def put_bundle(  # noqa: PLR0913 - path and request
    tenant: Tenant,
    source: Source,
    sha256: Sha,
    request: Request,
    ctx: ContextDep,
    session: SessionDep,
) -> StoredOut:
    """Keep one bundle of a leased source; its bytes must have the named SHA-256."""
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > _LIMITS.max_bundle_bytes:
            return StoredOut(stored=False)
    stored = await service.store_bundle(
        ctx, session, tenant, source, sha256, bytes(body), ctx.clock()
    )
    return StoredOut(stored=stored)


@internal_router.post("/app-catalog-fetch/{tenant}/{source}:result", response_model=ResultOut)
async def result(
    tenant: Tenant, source: Source, body: ResultIn, ctx: ContextDep, session: SessionDep
) -> ResultOut:
    """Verify and record what was fetched; the last good copy stays on any refusal."""
    try:
        problem = await service.record_fetch(
            ctx,
            session,
            tenant,
            source,
            outcome=body.outcome,
            problem=body.problem,
            index_bytes=_b64(body.index),
            signature=_b64(body.signature),
            etag=body.etag,
            now=ctx.clock(),
        )
    except KeyError:
        return ResultOut(recorded=False, problem=None)
    return ResultOut(recorded=True, problem=problem)
