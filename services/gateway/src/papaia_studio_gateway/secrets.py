"""Resolution of secret references named by the control plane.

Connector, data-source and LLM configuration in the policy bundle never
contains credentials, only references:

* ``env:NAME`` reads the gateway's environment variable ``NAME``;
* ``file:/path`` reads a mounted file (trailing newline stripped).

Only names starting with ``PAPAIA_STUDIO_SECRET_`` may be read from the environment
and only files below the configured secrets directory may be read, so a
manipulated bundle cannot make the gateway disclose arbitrary variables such
as its own session key, or files such as ``/etc/shadow``.

One platform secret is resolvable on top (B-4EYES, ADR-0035): the gateway's own
OIDC client secret, ``env:PAPAIA_STUDIO_OIDC_CLIENT_SECRET``. Papaia MCP servers
accept tokens exchanged by the gateway's client, so a ``token_exchange``
connector needs it. It resolves only when the caller states that the secret is
about to go to an allowlisted token endpoint (``platform=True``); every other
path (data sources, LLM backends, a non-allowlisted endpoint) gets
:class:`SecretResolutionError`, even if a pending catalog change slipped
through.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path

__all__ = [
    "ENV_SECRET_PREFIX",
    "PLATFORM_OIDC_SECRET_REF",
    "SecretResolutionError",
    "SecretResolver",
]

ENV_SECRET_PREFIX = "PAPAIA_STUDIO_SECRET_"  # noqa: S105 - a name prefix, not a secret
#: The only platform secret a catalog entry may name (contract B-4EYES).
PLATFORM_OIDC_SECRET_REF = "env:PAPAIA_STUDIO_OIDC_CLIENT_SECRET"  # noqa: S105 - a reference


class SecretResolutionError(RuntimeError):
    """A reference is malformed, outside the allowed namespace or missing."""


class SecretResolver:
    """Resolves ``env:`` and ``file:`` references within allowed namespaces."""

    def __init__(
        self,
        environ: Mapping[str, str] | None = None,
        secrets_dir: Path | None = None,
        *,
        oidc_client_secret: str | None = None,
    ) -> None:
        self._env = os.environ if environ is None else environ
        self._dir = secrets_dir.resolve() if secrets_dir is not None else None
        self._oidc_secret = oidc_client_secret

    def resolve(self, ref: str, *, platform: bool = False) -> str:
        """Value of ``ref``; raises :class:`SecretResolutionError` otherwise.

        ``platform=True`` is passed only by the token exchange after the
        endpoint passed the allowlist; it additionally resolves the gateway's
        OIDC client secret.
        """
        if ref == PLATFORM_OIDC_SECRET_REF:
            if not platform:
                raise SecretResolutionError("platform secret outside an allowlisted token exchange")
            if not self._oidc_secret:
                raise SecretResolutionError("platform secret is not configured")
            return self._oidc_secret
        kind, sep, name = ref.partition(":")
        if not sep or not name:
            raise SecretResolutionError("malformed secret reference")
        if kind == "env":
            if not name.startswith(ENV_SECRET_PREFIX):
                raise SecretResolutionError("environment secret outside the allowed namespace")
            value = self._env.get(name)
            if not value:
                raise SecretResolutionError("environment secret is not set")
            return value
        if kind == "file":
            if self._dir is None:
                raise SecretResolutionError("file secrets are disabled (no secrets directory)")
            path = Path(name).resolve()
            if not path.is_relative_to(self._dir):
                raise SecretResolutionError("file secret outside the secrets directory")
            try:
                return path.read_text(encoding="utf-8").removesuffix("\n")
            except OSError as exc:
                raise SecretResolutionError("file secret is not readable") from exc
        raise SecretResolutionError("unknown secret reference kind")
