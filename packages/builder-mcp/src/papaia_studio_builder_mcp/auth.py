"""Authentication of builder clients against the papaia Studio gateway (ADR-0008, ADR-0012).

The gateway is the OAuth authorization server. A chat client obtains an
access token for this server's resource URL; every MCP request carries it as
a bearer token. This module

* **verifies** the token by RFC 7662 introspection at the gateway (opaque,
  revocable tokens; a revoked builder session stops working immediately).
  Accepted only when the token is active, unexpired, issued by the gateway,
  has this server in its audience, names a client and a subject, and carries
  the ``ty_class_ceiling`` the gateway copies from the client's
  ``BuilderClient`` registration. A token without that claim was not issued
  to a registered builder client and is rejected. The gateway also marks
  every token with the channel it was issued for (``ty_channel``); only
  ``builder`` is accepted here, so a CLI or browser session token can never
  be replayed against the builder server, and vice versa (ADR-0022).
  In the papaia stack the incoming token may also be the platform's person
  token of the workplace (ADR-0094): the gateway verifies it and answers in
  the same shape. It also says whether this program may build
  (``ty_builder_clients``: the tenant's switch, then the registration of the
  client, ADR-0099); an answer without a known value counts as unread, and an
  unread state refuses (:meth:`BuilderIdentity.refusal`);
* derives the **data ceiling**: at most ``internal`` (ADR-0008); an unknown
  ceiling value maps to ``public``, the most restrictive class;
* **exchanges** the verified token (RFC 8693) for a short-lived token whose
  audience is the control-plane API, so the incoming token is never passed
  through to another service. Exchanged tokens are cached until shortly
  before they expire, keyed by a hash of the incoming token.
"""

from __future__ import annotations

import hashlib
import logging
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Final
from urllib.parse import urlsplit

import httpx
from mcp.server.auth.provider import AccessToken

from papaia_studio_builder_mcp.settings import BuilderSettings
from papaia_studio_core.channels import WORKPLACE_CALLER, BuilderClients
from papaia_studio_core.classes import DataClass

__all__ = [
    "BUILDER_CHANNEL",
    "BUILDER_CLIENTS_CLAIM",
    "CEILING_CLAIM",
    "CHANNEL_CLAIM",
    "LOCALE_CLAIM",
    "MAX_CEILING",
    "AuthError",
    "BuilderIdentity",
    "GatewayAuth",
    "ceiling_from_claim",
    "identity_from_token",
]

logger = logging.getLogger(__name__)

CEILING_CLAIM: Final = "ty_class_ceiling"
CHANNEL_CLAIM: Final = "ty_channel"
BUILDER_CLIENTS_CLAIM: Final = "ty_builder_clients"
LOCALE_CLAIM: Final = "locale"
BUILDER_CHANNEL: Final = "builder"
MAX_CEILING: Final = DataClass.INTERNAL
TOKEN_EXCHANGE_GRANT: Final = "urn:ietf:params:oauth:grant-type:token-exchange"  # noqa: S105
ACCESS_TOKEN_TYPE: Final = "urn:ietf:params:oauth:token-type:access_token"  # noqa: S105 - URN
_EXCHANGE_MARGIN_SECONDS: Final = 30
_CACHE_SIZE: Final = 1024
_HTTP_OK: Final = 200


class AuthError(Exception):
    """Authentication infrastructure failed (not: the token was invalid)."""


@dataclass(frozen=True, slots=True)
class BuilderIdentity:
    """Who is calling, through which registered client, with which data ceiling."""

    subject: str
    client_id: str
    ceiling: DataClass
    token: str
    #: The person's language as the identity provider names it; empty when unknown.
    locale: str = ""
    #: Whether this client may build at this request (tenant's switch and registration).
    builder_clients: BuilderClients = BuilderClients.UNKNOWN

    def refusal(self, *, reads: bool = False) -> str | None:
        """Message key when a switch refuses this call, else ``None``.

        ``reads`` marks a tool that only reads the person's lists and existing
        apps: the workplace keeps those, a chat client gets nothing. The gateway
        enforces the same on the routes behind the tools.
        """
        if self.builder_clients is BuilderClients.ON or (
            reads and self.client_id == WORKPLACE_CALLER
        ):
            return None
        return self.builder_clients.message_key


def ceiling_from_claim(value: Any) -> DataClass:
    """Ceiling of a registered client: never above ``internal``; unknown is ``public``."""
    if isinstance(value, str):
        for member in DataClass:
            if member.value == value.strip().lower():
                return min(member, MAX_CEILING)
    return DataClass.PUBLIC


def _builder_clients(value: Any) -> BuilderClients:
    try:
        return BuilderClients(value)
    except ValueError:
        return BuilderClients.UNKNOWN


def identity_from_token(token: AccessToken | None) -> BuilderIdentity | None:
    """Builder identity from a verified access token (``None`` if absent or malformed)."""
    if token is None or not token.subject or not token.claims:
        return None
    locale = token.claims.get(LOCALE_CLAIM)
    return BuilderIdentity(
        subject=token.subject,
        client_id=token.client_id,
        ceiling=ceiling_from_claim(token.claims.get(CEILING_CLAIM)),
        token=token.token,
        locale=locale if isinstance(locale, str) else "",
        builder_clients=_builder_clients(token.claims.get(BUILDER_CLIENTS_CLAIM)),
    )


def _audiences(value: Any) -> set[str]:
    if isinstance(value, str):
        return {value}
    if isinstance(value, list):
        return {v for v in value if isinstance(v, str)}
    return set()


def _same_origin(url: str, other: str) -> bool:
    a, b = urlsplit(url), urlsplit(other)
    return (a.scheme, a.hostname, a.port) == (b.scheme, b.hostname, b.port)


@dataclass(frozen=True, slots=True)
class _Endpoints:
    issuer: str
    introspection: str
    token: str


class GatewayAuth:
    """Token verifier (MCP ``TokenVerifier`` protocol) and token exchanger."""

    def __init__(
        self,
        settings: BuilderSettings,
        http: httpx.AsyncClient,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._settings = settings
        self._http = http
        self._clock = clock
        self._endpoints: _Endpoints | None = None
        self._cache: OrderedDict[str, tuple[str, float]] = OrderedDict()

    @property
    def _client_auth(self) -> httpx.BasicAuth:
        return httpx.BasicAuth(self._settings.client_id, self._settings.client_secret)

    async def _discover(self) -> _Endpoints:
        if self._endpoints is not None:
            return self._endpoints
        url = self._settings.public_url + "/.well-known/oauth-authorization-server"
        try:
            response = await self._http.get(url)
            data = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise AuthError("authorization server metadata unavailable") from exc
        if response.status_code != _HTTP_OK or not isinstance(data, dict):
            raise AuthError("authorization server metadata unavailable")
        issuer, introspection, token = (
            data.get("issuer"),
            data.get("introspection_endpoint"),
            data.get("token_endpoint"),
        )
        if not all(isinstance(v, str) for v in (issuer, introspection, token)):
            raise AuthError("authorization server metadata incomplete")
        endpoints = _Endpoints(str(issuer), str(introspection), str(token))
        if not (
            _same_origin(endpoints.introspection, self._settings.public_url)
            and _same_origin(endpoints.token, self._settings.public_url)
        ):
            raise AuthError("authorization server endpoints on a foreign origin")
        self._endpoints = endpoints
        return endpoints

    async def verify_token(self, token: str) -> AccessToken | None:
        """Introspect ``token``; ``None`` rejects the request with 401."""
        endpoints = await self._discover()
        try:
            response = await self._http.post(
                endpoints.introspection,
                data={"token": token, "token_type_hint": "access_token"},
                auth=self._client_auth,
            )
            data = response.json()
        except (httpx.HTTPError, ValueError):
            logger.warning("token introspection failed")
            return None
        if response.status_code != _HTTP_OK or not isinstance(data, dict):
            logger.warning("token introspection refused with status %s", response.status_code)
            return None
        return self._accept(token, data, endpoints)

    def _accept(
        self, token: str, data: dict[str, Any], endpoints: _Endpoints
    ) -> AccessToken | None:
        exp = data.get("exp")
        checks = (
            data.get("active") is True,
            isinstance(exp, int) and not isinstance(exp, bool) and exp > self._clock(),
            data.get("iss", endpoints.issuer) == endpoints.issuer,
            self._settings.resource_url in _audiences(data.get("aud")),
            isinstance(data.get("client_id"), str) and bool(data.get("client_id")),
            isinstance(data.get("sub"), str) and bool(data.get("sub")),
            CEILING_CLAIM in data,
            data.get(CHANNEL_CLAIM) == BUILDER_CHANNEL,
        )
        if not all(checks):
            return None
        scope, locale = data.get("scope"), data.get(LOCALE_CLAIM)
        return AccessToken(
            token=token,
            client_id=str(data["client_id"]),
            scopes=scope.split() if isinstance(scope, str) else [],
            expires_at=int(exp) if isinstance(exp, int) else None,
            resource=self._settings.resource_url,
            subject=str(data["sub"]),
            claims={
                CEILING_CLAIM: data.get(CEILING_CLAIM),
                CHANNEL_CLAIM: BUILDER_CHANNEL,
                BUILDER_CLIENTS_CLAIM: data.get(BUILDER_CLIENTS_CLAIM),
                "iss": endpoints.issuer,
                **({LOCALE_CLAIM: locale} if isinstance(locale, str) else {}),
            },
        )

    async def api_token(self, identity: BuilderIdentity) -> str:
        """Token for the control-plane API on behalf of ``identity`` (RFC 8693)."""
        key = hashlib.sha256(identity.token.encode("utf-8")).hexdigest()
        now = self._clock()
        cached = self._cache.get(key)
        if cached is not None and cached[1] > now:
            self._cache.move_to_end(key)
            return cached[0]
        endpoints = await self._discover()
        try:
            response = await self._http.post(
                endpoints.token,
                data={
                    "grant_type": TOKEN_EXCHANGE_GRANT,
                    "subject_token": identity.token,
                    "subject_token_type": ACCESS_TOKEN_TYPE,
                    "requested_token_type": ACCESS_TOKEN_TYPE,
                    "audience": self._settings.api_audience,
                },
                auth=self._client_auth,
            )
            data = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise AuthError("token exchange failed") from exc
        access = data.get("access_token") if isinstance(data, dict) else None
        if response.status_code != _HTTP_OK or not isinstance(access, str) or not access:
            raise AuthError("token exchange refused")
        expires_in = data.get("expires_in")
        lifetime = float(expires_in) if isinstance(expires_in, int | float) else 60.0
        self._cache[key] = (access, now + max(0.0, lifetime - _EXCHANGE_MARGIN_SECONDS))
        while len(self._cache) > _CACHE_SIZE:
            self._cache.popitem(last=False)
        return access
