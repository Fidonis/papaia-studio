"""Submit-time rules for catalog entries that reach a new address or a secret.

Release 0.1 let one administrator register a ``token_exchange`` connector
whose token endpoint pointed to a host they controlled and whose client
secret reference named the gateway's own OIDC client secret: the first call
sent the secret and a person's IdP token there (B-4EYES, ADR-0035). Four eyes
on creation close the gap for people; the rules here close it for
references, so even an approved entry cannot name an arbitrary host
environment variable or file:

* secret references must live in the platform's namespaces
  (``env:PAPAIA_STUDIO_SECRET_*`` or ``file:/run/secrets/papaia-studio/*``);
* exactly one platform secret is allowed besides them, the gateway's OIDC
  client secret, and only together with a token endpoint on the operator's
  allowlist;
* token endpoints must be on the allowlist when the operator configured one
  here (the gateway enforces the same list before any network request).

The module also validates the kind-specific settings of data sources that
the gateway would otherwise only reject at call time (MS SQL connection
string, file paths).
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import PurePosixPath
from urllib.parse import parse_qsl, urlsplit

from papaia_studio_control_plane.errors import unprocessable
from papaia_studio_control_plane.settings import Settings

__all__ = [
    "PLATFORM_SECRET",
    "SECRET_PREFIXES",
    "check_file_path",
    "check_mssql_dsn",
    "check_secret_refs",
    "check_token_endpoint",
]

#: Namespaces every catalog secret reference must use.
SECRET_PREFIXES = ("env:PAPAIA_STUDIO_SECRET_", "file:/run/secrets/papaia-studio/")
#: The one platform secret a ``token_exchange`` block may name (the gateway's
#: own client at the IdP), only with an allowlisted token endpoint.
PLATFORM_SECRET = "env:PAPAIA_STUDIO_OIDC_CLIENT_SECRET"  # noqa: S105 - a reference, not a value

_MSSQL_PORT_MAX = 65535
_MSSQL_HOST = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$")
_MSSQL_NAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.$-]{0,127}$")


def _secret_forbidden(ref: str) -> None:
    raise unprocessable(
        "secret_ref_forbidden",
        "This secret reference is outside the namespaces the platform allows.",
        reference=ref,
    )


def check_token_endpoint(settings: Settings, endpoint: str | None) -> None:
    """Refuse a token endpoint that is not on the operator's allowlist (if configured)."""
    if endpoint is None or not settings.token_endpoint_allowlist:
        return
    if endpoint not in settings.token_endpoint_allowlist:
        raise unprocessable(
            "token_endpoint_not_allowed",
            "This token endpoint is not on the operator's allowlist.",
        )


def check_secret_refs(
    settings: Settings, refs: Iterable[str | None], *, token_endpoint: str | None = None
) -> None:
    """Refuse secret references outside the namespaces (see the module documentation).

    ``token_endpoint`` is the endpoint of the ``token_exchange`` block the
    references belong to; the platform secret is accepted only with it. Without
    an allowlist in the control plane the gateway's default list (the
    discovered endpoint of the configured issuer) is the enforcing check.
    """
    for ref in refs:
        if ref is None or ref.startswith(SECRET_PREFIXES):
            if ref is not None and ".." in PurePosixPath(ref.removeprefix("file:")).parts:
                _secret_forbidden(ref)
            continue
        if ref == PLATFORM_SECRET and token_endpoint is not None:
            if settings.token_endpoint_allowlist and (
                token_endpoint not in settings.token_endpoint_allowlist
            ):
                _secret_forbidden(ref)
            continue
        _secret_forbidden(ref)


def check_mssql_dsn(dsn: str) -> None:
    """Validate ``mssql://<user>@<host>:<port>/<database>?encrypt=on&...`` (M7).

    The connection string carries no password (that comes from
    ``credential_ref``) and must keep certificate validation on:
    ``encrypt=on`` together with ``trust_server_certificate=false``.
    Anything else would let a man-in-the-middle read every query result.
    ``encrypt=strict`` (TDS 8.0) is refused here as well: the gateway's
    driver speaks TDS 7.4 only (ADR-0051), and a source the gateway cannot
    open should fail when it is saved, not at the first query.
    """

    def invalid(reason: str) -> None:
        raise unprocessable(
            "data_source_dsn_invalid", f"The MS SQL connection string is invalid: {reason}."
        )

    try:
        parts = urlsplit(dsn)
        port = parts.port
    except ValueError:
        invalid("not a URL")
        return
    if parts.scheme != "mssql":
        invalid("the scheme must be mssql")
    if parts.password is not None:
        invalid("it must not contain a password (use credential_ref)")
    if not parts.username or not _MSSQL_NAME.match(parts.username):
        invalid("a user name is required")
    if not parts.hostname or not _MSSQL_HOST.match(parts.hostname):
        invalid("a host is required")
    if port is None or not 0 < port <= _MSSQL_PORT_MAX:
        invalid("a port is required")
    database = parts.path.removeprefix("/")
    if not database or not _MSSQL_NAME.match(database):
        invalid("a database is required")
    if parts.fragment:
        invalid("fragments are not allowed")
    query = dict(parse_qsl(parts.query, keep_blank_values=True))
    if set(query) - {"encrypt", "trust_server_certificate"}:
        invalid("only encrypt and trust_server_certificate are allowed")
    encrypt = query.get("encrypt")
    trust = query.get("trust_server_certificate")
    if encrypt == "strict":
        invalid(
            "encrypt=strict (TDS 8.0) is not supported by the gateway yet; "
            "use encrypt=on with trust_server_certificate=false"
        )
    if encrypt == "on" and trust == "false":
        return
    invalid("use encrypt=on with trust_server_certificate=false")


def check_file_path(path: str) -> None:
    """A file source path is relative to the operator's read-only mount (C3)."""
    pure = PurePosixPath(path)
    if (
        pure.is_absolute()
        or "\\" in path
        or ".." in pure.parts
        or re.match(r"^[A-Za-z]:", path)
        or any(part.startswith(".") for part in pure.parts)
    ):
        raise unprocessable(
            "file_path_invalid",
            "File sources need a path relative to the operator's file directory.",
        )
