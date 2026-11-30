"""Catalog entries from the operator's read-only seed directory (B-4EYES, ADR-0035).

Creating a connector, data source or model alias needs a second person. A
small installation may have only one administrator; the operator who controls
the host (and therefore the secrets) can instead place documents in
``PAPAIA_STUDIO_CP_CATALOG_SEED_DIR``. They are applied at start-up with the
actor ``system:seed`` and the trail event ``catalog.seed_applied``. The
directory layout is ``<tenant>/<collection>/<name>.yaml`` with the collection
spec as the document body (the same fields as the typed routes).

The seed never overwrites: an entry that exists (active or waiting for
approval) is left alone, so a later change made through the API stays in
force and protected changes keep their four eyes. Every rule that applies to
API input applies here too (secret namespaces, endpoint allowlist, SQL guard);
an invalid document is logged and skipped, it never stops the start-up.

A connector's ``token_exchange.token_endpoint`` may name the platform issuer as
``${OIDC_ISSUER}`` (for example ``${OIDC_ISSUER}/protocol/openid-connect/token``).
It is expanded from ``PAPAIA_STUDIO_CP_OIDC_ISSUER``, so the shipped documents
need no hand edit. Only that one placeholder in that one field is expanded;
without a configured issuer the document is skipped.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError
from sqlalchemy import select

from papaia_studio_control_plane.api import catalog as catalog_api
from papaia_studio_control_plane.api.schemas import ConnectorIn, DataSourceIn, LlmModelIn, ViewIn
from papaia_studio_control_plane.auth import Actor
from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.errors import ProblemError
from papaia_studio_control_plane.models import Connector, DataSource, DataView, LlmModel
from papaia_studio_core.principal import Principal

__all__ = ["ISSUER_PLACEHOLDER", "SeedResult", "apply_seed_dir", "expand_issuer"]

_log = logging.getLogger(__name__)

#: Collections in dependency order (views need their source).
_ORDER = ("connectors", "data-sources", "views", "llm-models")
_MODELS: dict[str, tuple[type[Any], str, Any, Any]] = {
    "connectors": (ConnectorIn, "name", Connector, Connector.name),
    "data-sources": (DataSourceIn, "name", DataSource, DataSource.name),
    "views": (ViewIn, "name", DataView, DataView.name),
    "llm-models": (LlmModelIn, "alias", LlmModel, LlmModel.alias),
}
_APPLY: dict[str, Callable[..., Awaitable[Any]]] = {
    "connectors": catalog_api.apply_connector,
    "data-sources": catalog_api.apply_source,
    "views": catalog_api.apply_view,
    "llm-models": catalog_api.apply_model,
}
_MAX_BYTES = 256 * 1024
#: The only placeholder the seed expands, and only in the token endpoint.
ISSUER_PLACEHOLDER = "${OIDC_ISSUER}"


def expand_issuer(raw: dict[str, Any], issuer: str | None) -> dict[str, Any]:
    """Return ``raw`` with ``${OIDC_ISSUER}`` expanded in the token endpoint.

    Raises ``ValueError`` when the placeholder is used but no issuer is set,
    or when it appears anywhere else (it must never reach a stored entry).
    """
    exchange = raw.get("token_exchange")
    endpoint = exchange.get("token_endpoint") if isinstance(exchange, dict) else None
    rest = {k: v for k, v in raw.items() if k != "token_exchange"}
    others = (
        {k: v for k, v in exchange.items() if k != "token_endpoint"}
        if isinstance(exchange, dict)
        else {}
    )
    if ISSUER_PLACEHOLDER in repr(rest) or ISSUER_PLACEHOLDER in repr(others):
        raise ValueError("issuer placeholder outside token_exchange.token_endpoint")
    if not isinstance(endpoint, str) or ISSUER_PLACEHOLDER not in endpoint:
        return raw
    if not issuer:
        raise ValueError("token endpoint names the issuer but none is configured")
    if not endpoint.startswith(ISSUER_PLACEHOLDER):
        raise ValueError("issuer placeholder must start the token endpoint")
    expanded = issuer.rstrip("/") + endpoint[len(ISSUER_PLACEHOLDER) :]
    assert isinstance(exchange, dict)  # noqa: S101 - narrowed above
    return {**raw, "token_exchange": {**exchange, "token_endpoint": expanded}}


@dataclass(slots=True)
class SeedResult:
    """What a seed run did (for logs and tests)."""

    applied: list[str]
    skipped: list[str]
    failed: list[str]


class _SeedActor:
    """Builds the ``system:seed`` actor without an IdP assertion."""

    @staticmethod
    def for_tenant(tenant: str) -> Actor:
        from papaia_studio_control_plane.auth import PrincipalClaims  # noqa: PLC0415 - local use

        claims = PrincipalClaims.model_validate(
            {"sub": catalog_api.SEED_ACTOR, "ty_tenant": tenant, "iat": 0}
        )
        return Actor(principal=Principal(sub=catalog_api.SEED_ACTOR, tenant=tenant), claims=claims)


def _documents(root: Path) -> list[tuple[str, str, str, Path]]:
    found: list[tuple[str, str, str, Path]] = []
    for tenant_dir in sorted(p for p in root.iterdir() if p.is_dir() and not p.is_symlink()):
        for collection in _ORDER:
            folder = tenant_dir / collection
            if not folder.is_dir() or folder.is_symlink():
                continue
            for path in sorted(folder.glob("*.yaml")):
                if path.is_file() and not path.is_symlink():
                    found.append((tenant_dir.name, collection, path.stem, path))
    return found


async def apply_seed_dir(ctx: AppContext, root: Path | None = None) -> SeedResult:
    """Create missing catalog entries from the seed directory (never overwrites)."""
    result = SeedResult([], [], [])
    directory = root or ctx.settings.catalog_seed_dir
    if directory is None or not directory.is_dir():
        return result
    for tenant, collection, name, path in _documents(directory):
        label = f"{tenant}/{collection}/{name}"
        model, key, table, column = _MODELS[collection]
        try:
            if path.stat().st_size > _MAX_BYTES:
                raise ValueError("document too large")
            raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            if not isinstance(raw, dict):
                raise ValueError("document is not a mapping")
            raw = expand_issuer(raw, ctx.settings.oidc_issuer)
            body = model.model_validate({**raw, key: name})
        except (OSError, ValueError, ValidationError, yaml.YAMLError) as exc:
            _log.warning("catalog seed %s skipped: %s", label, type(exc).__name__)
            result.failed.append(label)
            continue
        try:
            async with ctx.db.session() as session:
                exists = (
                    await session.execute(
                        select(table.id).where(table.tenant_id == tenant, column == name)
                    )
                ).first()
                if exists is not None:
                    result.skipped.append(label)
                    continue
                actor = _SeedActor.for_tenant(tenant)
                await _APPLY[collection](name, body, ctx, session, actor, seed=True)
        except ProblemError as exc:
            _log.warning("catalog seed %s refused: %s", label, exc.code)
            result.failed.append(label)
            continue
        result.applied.append(label)
    return result
