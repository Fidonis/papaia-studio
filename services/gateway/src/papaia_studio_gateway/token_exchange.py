"""Token exchange for connectors with ``auth_mode: token_exchange`` (spec section 4).

Some downstream systems only accept tokens issued by the identity provider.
For them the gateway exchanges the user's IdP access token for a token meant
for that downstream:

* :class:`Rfc8693Exchanger` exchanges in the core realm through the platform
  kit (``papaia_kit.exchange``), the only builder of exchange requests: RFC
  8693 with ``audience=<a>`` and ``scope=aud-<a>``, exactly one audience per
  token. The kit refuses locally, without a request, a missing, removed or
  rule-breaking audience and a token the gateway did not obtain from its own
  sign-in (Studio declares no chain), and checks the issued token (``aud``
  exactly the audience, ``azp`` the client, ``sub``, ``sid`` and ``auth_time``
  kept, no refresh token). A refusal of the issuer for an inactive subject
  token is :class:`IdentityRevokedError`.
* :class:`EntraOboExchanger` implements the Microsoft Entra ID on-behalf-of
  flow: ``grant_type=urn:ietf:params:oauth:grant-type:jwt-bearer`` with
  ``requested_token_use=on_behalf_of`` and the downstream API's ``scope``.

Exchanged tokens are cached per session, person and connector until shortly
before they expire, at most :data:`MAX_CACHE_SECONDS` (60 s, spec S-04 no. 5),
and dropped when the session ends, a kill switch hits the app or the person is
deprovisioned (see :meth:`TokenExchangeCache.forget_session` and
:meth:`TokenExchangeCache.forget_subject`, which also purges the kit's cache).
No entry is ever served to another session or person, and answers of the
sources are never cached at all. A core-realm token that lives longer than
:data:`MAX_TOKEN_LIFETIME` (300 s, STU-02-A3) is not used. Client secrets come
from secret references, never from the policy bundle itself.

Before any request the token endpoint must be on the operator's allowlist
(B-4EYES, :mod:`papaia_studio_gateway.allowlist`); otherwise nothing is sent,
neither the person's token nor the client secret.
"""

from __future__ import annotations

import asyncio
import hashlib
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Protocol

import httpx
import jwt
from papaia_kit.errors import ErrorClass
from papaia_kit.exchange import ClientSecret, ExchangeClient, ExchangeError

from papaia_studio_gateway.allowlist import TokenEndpointAllowlist
from papaia_studio_gateway.controlplane import TokenExchangeConfig
from papaia_studio_gateway.correlation import current_correlation_id
from papaia_studio_gateway.secrets import SecretResolver

__all__ = [
    "MAX_CACHE_SECONDS",
    "MAX_TOKEN_LIFETIME",
    "EntraOboExchanger",
    "ExchangeNotAllowedError",
    "ExchangedToken",
    "IdentityRevokedError",
    "KitClients",
    "Rfc8693Exchanger",
    "SubjectTokenExpiredError",
    "TokenEndpointRefusedError",
    "TokenExchangeCache",
    "TokenExchangeError",
    "TokenExchanger",
    "exchanger_for",
]

_SAFETY_MARGIN = 30
#: Longest time an exchanged token is reused (spec S-04 no. 5: bound to the
#: person and the session, at most 60 s; well inside contract M2's five minutes).
MAX_CACHE_SECONDS = 60
#: Longest lifetime of a token the core realm issues for a source (STU-02-A3).
MAX_TOKEN_LIFETIME = 300


class TokenExchangeError(RuntimeError):
    """The identity provider refused or failed the exchange."""


class ExchangeNotAllowedError(TokenExchangeError):
    """The issuer gives this client no token for the audience (pairing not confirmed)."""


class TokenEndpointRefusedError(TokenExchangeError):
    """The token endpoint is not on the operator allowlist; nothing was sent."""


class IdentityRevokedError(TokenExchangeError):
    """The issuer no longer accepts the person's session token (account or session ended)."""


class SubjectTokenExpiredError(TokenExchangeError):
    """The session's IdP access token has expired; the person signs in again."""


#: Largest token endpoint answer read (the kit's own transport reads the same).
_MAX_RESPONSE = 64 * 1024


class _LoopTransport:
    """The kit's transport over the gateway's HTTP client.

    The kit client is synchronous and runs in a worker thread; each request is
    sent on the event loop through the shared ``httpx.AsyncClient`` (TLS trust,
    connection pool), without redirects. Failures below the HTTP status code
    are ``OSError`` as the kit expects: an unreachable endpoint, a closed event
    loop and a wait that ran out (the request is then cancelled, not left
    running on the loop).
    """

    def __init__(
        self, http: httpx.AsyncClient, loop: asyncio.AbstractEventLoop, *, grace: float = 1.0
    ) -> None:
        self._http = http
        self._loop = loop
        self._grace = grace

    def post_form(
        self, url: str, form: Mapping[str, str], headers: Mapping[str, str], timeout: float
    ) -> tuple[int, bytes]:
        request = self._post(url, dict(form), dict(headers), httpx.Timeout(timeout))
        try:
            future = asyncio.run_coroutine_threadsafe(request, self._loop)
        except RuntimeError:
            request.close()
            raise OSError("token endpoint not reachable: event loop closed") from None
        try:
            return future.result(timeout + self._grace)
        except TimeoutError:
            future.cancel()
            raise OSError("token endpoint timed out") from None

    async def _post(
        self, url: str, form: dict[str, str], headers: dict[str, str], limit: httpx.Timeout
    ) -> tuple[int, bytes]:
        try:
            response = await self._http.post(
                url, data=form, headers=headers, timeout=limit, follow_redirects=False
            )
        except httpx.HTTPError as exc:
            raise OSError(f"token endpoint unreachable: {type(exc).__name__}") from None
        body = response.content
        if len(body) > _MAX_RESPONSE:
            raise OSError("token endpoint answer too large")
        return response.status_code, body


@dataclass(frozen=True, slots=True)
class _KitEntry:
    """One kit client and what it is bound to (compared by identity, never by id())."""

    digest: str
    http: httpx.AsyncClient
    loop: asyncio.AbstractEventLoop
    client: ExchangeClient


class KitClients:
    """The kit's exchange clients of this process, one per endpoint and client.

    Kept so that the kit's per-person cache lives as long as the process and
    can be purged: :meth:`forget` on deprovisioning, :meth:`clear` on a kill
    switch. A rotated secret, another HTTP client or another event loop
    replaces the entry, so no client keeps an old secret or a closed loop.
    """

    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self._clock = clock
        self._clients: dict[tuple[str, str], _KitEntry] = {}

    def client(
        self, http: httpx.AsyncClient, endpoint: str, client_id: str, secret: str
    ) -> ExchangeClient:
        """The exchange client for these parameters (created once per binding)."""
        loop = asyncio.get_running_loop()
        digest = hashlib.sha256(secret.encode("utf-8")).hexdigest()
        key = (endpoint, client_id)
        entry = self._clients.get(key)
        if (
            entry is not None
            and entry.digest == digest
            and entry.http is http
            and entry.loop is loop
        ):
            return entry.client
        client = ExchangeClient(
            token_endpoint=endpoint,
            client_id=client_id,
            auth=ClientSecret(secret),
            transport=_LoopTransport(http, loop),
            clock=self._clock,
        )
        self._clients[key] = _KitEntry(digest, http, loop, client)
        return client

    def size(self) -> int:
        """Number of kit clients held."""
        return len(self._clients)

    def forget(self, sub: str) -> None:
        """Drop every cached token of one person in every client."""
        for entry in self._clients.values():
            entry.client.forget(sub)

    def clear(self) -> None:
        """Drop every client and with it every cached token."""
        self._clients.clear()


@dataclass(frozen=True, slots=True)
class ExchangedToken:
    """A downstream token and its absolute expiry (epoch seconds)."""

    access_token: str
    expires_at: float


class TokenExchanger(Protocol):
    """Exchanges a user access token for a downstream token."""

    async def exchange(self, subject_token: str) -> ExchangedToken:
        """Perform the exchange."""
        ...


async def _post_token(
    http: httpx.AsyncClient,
    config: TokenExchangeConfig,
    secrets: SecretResolver,
    form: dict[str, str],
    *,
    clock: Callable[[], float],
    allowlist: TokenEndpointAllowlist | None,
) -> ExchangedToken:
    # The allowlist check comes before the secret is even resolved: a
    # connector pointing at a foreign endpoint must not cause any request.
    if allowlist is None or not await allowlist.allows(config.token_endpoint):
        raise TokenEndpointRefusedError("token endpoint is not on the allowlist")
    secret = secrets.resolve(config.client_secret_ref, platform=True)
    try:
        response = await http.post(
            config.token_endpoint,
            data=form,
            auth=httpx.BasicAuth(config.client_id, secret),
            headers={"Accept": "application/json"},
        )
    except httpx.HTTPError as exc:
        raise TokenExchangeError(f"token endpoint unreachable: {type(exc).__name__}") from exc
    if response.status_code != 200:  # noqa: PLR2004
        raise TokenExchangeError(f"token exchange refused with status {response.status_code}")
    try:
        data = response.json()
    except ValueError as exc:
        raise TokenExchangeError("token exchange answer is not JSON") from exc
    token = data.get("access_token") if isinstance(data, dict) else None
    if not isinstance(token, str) or not token:
        raise TokenExchangeError("token exchange answer has no access token")
    expires_in = data.get("expires_in", 300)
    if not isinstance(expires_in, int) or isinstance(expires_in, bool) or expires_in <= 0:
        expires_in = 300
    return ExchangedToken(token, clock() + expires_in)


def _unverified_sub(token: str) -> str | None:
    """``sub`` of a JWT without verification (only to address the kit's cache)."""
    try:
        claims = jwt.decode(token, options={"verify_signature": False})
    except jwt.InvalidTokenError:
        return None
    sub = claims.get("sub")
    return sub if isinstance(sub, str) else None


def _lifetime(token: str, now: float) -> float:
    """Seconds between ``iat`` (or ``now``) and ``exp`` of a JWT; infinite when unknown."""
    try:
        claims = jwt.decode(token, options={"verify_signature": False})
    except jwt.InvalidTokenError:
        return float("inf")
    exp, iat = claims.get("exp"), claims.get("iat")
    if not isinstance(exp, int | float) or isinstance(exp, bool):
        return float("inf")
    start = iat if isinstance(iat, int | float) and not isinstance(iat, bool) else now
    return float(exp) - float(start)


class Rfc8693Exchanger:
    """RFC 8693 token exchange in the core realm, through the platform kit."""

    def __init__(  # noqa: PLR0913 - collaborators of one exchange
        self,
        http: httpx.AsyncClient,
        config: TokenExchangeConfig,
        secrets: SecretResolver,
        clock: Callable[[], float] = time.time,
        *,
        allowlist: TokenEndpointAllowlist | None = None,
        clients: KitClients | None = None,
    ) -> None:
        self._http = http
        self._config = config
        self._secrets = secrets
        self._clock = clock
        self._allowlist = allowlist
        self._clients = clients if clients is not None else KitClients(clock)

    async def exchange(self, subject_token: str) -> ExchangedToken:
        """Exchange ``subject_token`` for a token with exactly the configured audience."""
        config = self._config
        # Allowlist first: a connector pointing at a foreign endpoint must not
        # cause any request, and its secret is not even resolved.
        if self._allowlist is None or not await self._allowlist.allows(config.token_endpoint):
            raise TokenEndpointRefusedError("token endpoint is not on the allowlist")
        if config.audience is None:
            raise TokenExchangeError("token exchange needs exactly one audience")
        if config.scope is not None:
            # The kit derives scope=aud-<a>; any other scope could widen the
            # token or ask for a delegation (offline_access).
            raise TokenExchangeError("token exchange takes no scope of its own")
        secret = self._secrets.resolve(config.client_secret_ref, platform=True)
        try:
            client = self._clients.client(
                self._http, str(config.token_endpoint), config.client_id, secret
            )
        except (TypeError, ValueError) as exc:
            raise TokenExchangeError(f"client cannot exchange tokens: {exc}") from None
        # The session cache (TokenExchangeCache) is the only cache that decides:
        # it caps reuse at MAX_CACHE_SECONDS. When it misses, the kit must ask
        # the issuer again instead of handing out its own, possibly older
        # entry, so a revoked person is refused once that cap has passed.
        sub = _unverified_sub(subject_token)
        if sub is not None:
            client.forget(sub)
        try:
            token = await asyncio.to_thread(
                client.exchange,
                subject_token,
                config.audience,
                correlation_id=current_correlation_id(),
            )
        except ExchangeError as exc:
            detail = f"token exchange refused: {exc.error_class} ({exc.reason})"
            if exc.error_class is ErrorClass.IDENTITY_REVOKED:
                raise IdentityRevokedError(detail) from None
            if exc.error_class is ErrorClass.UNAUTHENTICATED:
                raise SubjectTokenExpiredError(detail) from None
            if exc.error_class is ErrorClass.FORBIDDEN_OR_NOT_FOUND:
                raise ExchangeNotAllowedError(detail) from None
            raise TokenExchangeError(detail) from None
        if _lifetime(token.access_token, self._clock()) > MAX_TOKEN_LIFETIME:
            # The kit checked audience, client and person; the lifetime is the
            # realm's setting (240 s). A longer-lived token would outlast the
            # revocation bound at the source, so it is not sent at all.
            raise TokenExchangeError("issued token lives longer than 300 s")
        return ExchangedToken(token.access_token, token.expires_at)


class EntraOboExchanger:
    """Microsoft Entra ID on-behalf-of flow."""

    def __init__(
        self,
        http: httpx.AsyncClient,
        config: TokenExchangeConfig,
        secrets: SecretResolver,
        clock: Callable[[], float] = time.time,
        *,
        allowlist: TokenEndpointAllowlist | None = None,
    ) -> None:
        if not config.scope:
            raise ValueError("the on-behalf-of flow needs the downstream API scope")
        self._http = http
        self._config = config
        self._secrets = secrets
        self._clock = clock
        self._allowlist = allowlist

    async def exchange(self, subject_token: str) -> ExchangedToken:
        """Obtain a token for the configured scope on behalf of the user."""
        form = {
            "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
            "assertion": subject_token,
            "requested_token_use": "on_behalf_of",
            "scope": self._config.scope or "",
        }
        return await _post_token(
            self._http,
            self._config,
            self._secrets,
            form,
            clock=self._clock,
            allowlist=self._allowlist,
        )


def exchanger_for(
    http: httpx.AsyncClient,
    config: TokenExchangeConfig,
    secrets: SecretResolver,
    *,
    allowlist: TokenEndpointAllowlist | None,
    clients: KitClients | None = None,
) -> TokenExchanger:
    """The adapter for a connector's exchange configuration.

    ``allowlist=None`` refuses every exchange; production wiring always
    passes the operator's list. ``clients`` is the process's kit clients
    (:attr:`TokenExchangeCache.clients`) so that their cache can be purged.
    """
    if config.kind == "entra_obo":
        return EntraOboExchanger(http, config, secrets, allowlist=allowlist)
    return Rfc8693Exchanger(http, config, secrets, allowlist=allowlist, clients=clients)


class TokenExchangeCache:
    """Cache of exchanged tokens, bound to session and person (never shared)."""

    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self._clock = clock
        self._tokens: dict[tuple[bytes, str, str, str], ExchangedToken] = {}
        #: The kit's exchange clients; their cache is purged with this one.
        self.clients = KitClients(clock)

    @staticmethod
    def _subject_key(subject_token: str) -> str:
        # Keyed by the subject token's digest so that a refreshed IdP token
        # never reuses a downstream token issued for the previous one.
        return hashlib.sha256(subject_token.encode("utf-8")).hexdigest()

    async def get(  # noqa: PLR0913 - the parts of the cache key
        self,
        session_hash: bytes,
        connector_id: str,
        subject_token: str,
        exchanger: TokenExchanger,
        *,
        person: str,
    ) -> str:
        """Cached token of this session and ``person``, or a fresh exchange."""
        key = (session_hash, person, connector_id, self._subject_key(subject_token))
        cached = self._tokens.get(key)
        if cached is not None and cached.expires_at - _SAFETY_MARGIN > self._clock():
            return cached.access_token
        token = await exchanger.exchange(subject_token)
        capped = ExchangedToken(
            token.access_token,
            min(token.expires_at, self._clock() + MAX_CACHE_SECONDS + _SAFETY_MARGIN),
        )
        self._tokens[key] = capped
        if len(self._tokens) > 50_000:  # noqa: PLR2004 - memory bound
            now = self._clock()
            self._tokens = {k: v for k, v in self._tokens.items() if v.expires_at > now}
        return token.access_token

    def size(self) -> int:
        """Number of cached tokens (all sessions)."""
        return len(self._tokens)

    def forget_session(self, session_hash: bytes) -> None:
        """Drop every cached token of one session."""
        for key in [k for k in self._tokens if k[0] == session_hash]:
            del self._tokens[key]

    def forget_subject(self, sub: str) -> None:
        """Drop the kit's cached tokens of one person (deprovisioning, logout of all)."""
        self.clients.forget(sub)

    def clear(self) -> None:
        """Drop everything (kill switch at tenant or connector level)."""
        self._tokens.clear()
        self.clients.clear()
