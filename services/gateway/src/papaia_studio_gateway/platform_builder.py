"""The platform's person token at the builder MCP server (ADR-0094).

The add-on offers the builder server to the suite as the entry
``studio.builder`` with the audience ``papaia-studio-builder-mcp``. The
workplace (``papaia-work``) calls it with a token of the platform's identity
provider, exchanged for the person who looks at the page. The builder server
itself trusts only Studio's gateway: it introspects every bearer there and
exchanges it for a short API token. This module is what lets the gateway answer
for such a token.

The rules are those of the channel ``tasks``
(:class:`~papaia_studio_gateway.task_source.TaskSourceAuth`): signature against
the sign-in issuer's keys with an asymmetric algorithm, exactly one audience,
``azp`` exactly :data:`WORKPLACE_CLIENT_ID`, a person (``sub``, no
``client_id``) and a lifetime of at most :data:`MAX_LIFETIME` seconds. The
claims are mapped with the gateway's claim mapping, so groups and roles mean
the same as in a console session; where the token carries no groups, those of the
person's last console sign-in count (:meth:`PlatformBuilderTokens.complete`).

A verified token opens one internal grant of the channel ``builder``. Its id is
derived from the token, so asking again finds the same grant; it ends with the
token and never yields a refresh token
(:meth:`papaia_studio_gateway.oauth.OAuthServer.token_exchange`).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final

import httpx
import jwt

from papaia_studio_core.channels import WORKPLACE_CALLER
from papaia_studio_gateway.assistant_auth import JwksSource
from papaia_studio_gateway.claims import ClaimMapping, Identity
from papaia_studio_gateway.config import Settings
from papaia_studio_gateway.crypto import token_digest
from papaia_studio_gateway.task_source import TaskSourceAuth, TaskSourceError, looks_like_jwt

__all__ = [
    "BUILDER_AUDIENCE",
    "MAX_LIFETIME",
    "WORKPLACE_CLIENT_ID",
    "PlatformBuilderTokens",
    "PlatformPerson",
    "PlatformTokenError",
    "looks_like_jwt",
    "platform_builder_tokens",
]

#: Audience of the builder server in the platform's realm, and the client id
#: under which it authenticates at the gateway.
BUILDER_AUDIENCE: Final = "papaia-studio-builder-mcp"
#: The one platform client that may call the builder server for a person. A
#: constant on purpose: another caller is a decision, not a setting.
WORKPLACE_CLIENT_ID: Final = WORKPLACE_CALLER
#: Longest lifetime of an accepted token, in seconds.
MAX_LIFETIME: Final = 300


class PlatformTokenError(Exception):
    """A refused platform token; ``code`` is stable and safe to log."""

    def __init__(self, code: str, status: int = 401) -> None:
        super().__init__(code)
        self.code = code
        self.status = status


@dataclass(frozen=True, slots=True)
class PlatformPerson:
    """The person of a verified token and how long it speaks for them."""

    #: Id of the internal grant; the same for every use of one token.
    grant_id: str
    identity: Identity
    issued_at: datetime
    expires_at: datetime


def _grant_id(bearer: str) -> str:
    """Id from the signed part only.

    The signature's encoding is not covered by the signature: with it in the
    id, a re-encoded copy of a token would open a second grant after the first
    one was revoked.
    """
    return "platform-" + token_digest(bearer.rpartition(".")[0]).hex()


class PlatformBuilderTokens:
    """Verifies the person tokens the workplace sends to the builder server."""

    def __init__(self, auth: TaskSourceAuth) -> None:
        self._auth = auth

    def complete(self, identity: Identity, known: Iterable[str]) -> Identity:
        """``identity`` with groups by name (:meth:`TaskSourceAuth.complete`)."""
        return self._auth.complete(identity, known)

    async def verify(self, bearer: str) -> PlatformPerson:
        """The person of ``bearer``; raises :class:`PlatformTokenError`."""
        try:
            caller = await self._auth.authenticate(bearer)
        except TaskSourceError as exc:
            raise PlatformTokenError(exc.code, exc.status) from exc
        # Verified above; only the claim the verifier does not hand out is read again.
        issued = jwt.decode(bearer, options={"verify_signature": False})["iat"]
        return PlatformPerson(
            grant_id=_grant_id(bearer),
            identity=caller.identity,
            issued_at=datetime.fromtimestamp(float(issued), UTC),
            expires_at=caller.expires_at,
        )


def platform_builder_tokens(
    settings: Settings, http: httpx.AsyncClient, claims: ClaimMapping
) -> PlatformBuilderTokens | None:
    """The verifier in the papaia stack with a builder server, else ``None``.

    Stand-alone there is no workplace, and without the builder server's client
    nobody could ask.
    """
    if settings.mode != "suite" or settings.builder_mcp_client_secret is None:
        return None
    issuer = settings.oidc_issuer
    return PlatformBuilderTokens(
        TaskSourceAuth(
            issuer=issuer,
            audience=BUILDER_AUDIENCE,
            callers=frozenset({WORKPLACE_CLIENT_ID}),
            keys=JwksSource(http, discovery=issuer),
            claims=claims,
            max_lifetime=MAX_LIFETIME,
        )
    )
