"""Deterministic OpenAPI export (no database, no real keys).

``services/control-plane/openapi.json`` is generated from this function by
``scripts/export_openapi.py``; a test fails when the file is out of date so
the published contract never drifts from the code.
"""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Any

from pydantic import SecretStr

__all__ = ["openapi_document"]


def _placeholder_key(index: int) -> str:
    return base64.b64encode(bytes([index]) * 32).decode()


def openapi_document() -> dict[str, Any]:
    """Return the OpenAPI document of the control plane."""
    from papaia_studio_control_plane.app import create_app  # noqa: PLC0415 - avoid import cycle
    from papaia_studio_control_plane.settings import Settings  # noqa: PLC0415

    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url=SecretStr("postgresql+asyncpg://openapi:openapi@localhost/openapi"),
        principal_issuer="https://gateway.invalid",
        principal_jwks_file=Path("/nonexistent/jwks.json"),
        internal_secret=SecretStr("o" * 32),
        trail_pseudonym_key=SecretStr(_placeholder_key(1)),
        trail_mapping_key=SecretStr(_placeholder_key(2)),
        attribute_signing_key=SecretStr(_placeholder_key(3)),
        data_encryption_key=SecretStr(_placeholder_key(4)),
        scheduler_enabled=False,
    )
    return create_app(settings).openapi()
