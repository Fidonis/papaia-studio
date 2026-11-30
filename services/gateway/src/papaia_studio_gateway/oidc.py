"""OpenID Connect relying party for the shell (Authorization Code + PKCE).

A deliberately small, explicit implementation on top of ``httpx`` and PyJWT,
so that every security check is visible and tested:

* discovery is fetched from ``<issuer>/.well-known/openid-configuration`` and
  its ``issuer`` must equal the configured issuer exactly (mix-up defence);
* PKCE with ``S256`` only; ``state`` and ``nonce`` are fresh per login;
* ID tokens are verified with the provider's JWKS (asymmetric algorithms only,
  never ``none`` or HMAC), ``iss``, ``aud``, ``exp``, ``iat``, ``nonce`` and,
  when several audiences are present, ``azp``;
* the JWKS is refetched at most once per minute when an unknown ``kid``
  appears (key rollover at the IdP) and never on every request.

Works with any compliant provider (Keycloak, Entra ID, Authentik, ZITADEL,
ADFS); provider specifics live in claim mapping, not here.
"""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import httpx
import jwt

from papaia_studio_gateway.crypto import b64url_encode, new_token

__all__ = [
    "ALLOWED_ID_TOKEN_ALGORITHMS",
    "BACKCHANNEL_EVENT",
    "AuthorizationRequest",
    "OidcClient",
    "OidcError",
    "OidcRefusedError",
    "ProviderMetadata",
    "TokenResponse",
    "pkce_challenge",
]

ALLOWED_ID_TOKEN_ALGORITHMS = frozenset(
    {"RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384", "ES512", "EdDSA"}
)
_JWKS_REFRESH_INTERVAL = 60.0
_CLOCK_SKEW = 60


#: Event type of OIDC Back-Channel Logout 1.0 logout tokens.
BACKCHANNEL_EVENT = "http://schemas.openid.net/event/backchannel-logout"


class OidcError(RuntimeError):
    """Login cannot proceed. Messages are for logs; users see a generic text."""


class OidcRefusedError(OidcError):
    """The token endpoint refused the grant (400/401, e.g. ``invalid_grant``).

    For a refresh this means the IdP session is over: the person signed out,
    was disabled, or an administrator revoked the session.
    """


def pkce_challenge(verifier: str) -> str:
    """``S256`` code challenge for ``verifier`` (RFC 7636)."""
    return b64url_encode(hashlib.sha256(verifier.encode("ascii")).digest())


@dataclass(frozen=True, slots=True)
class ProviderMetadata:
    """The discovery fields the gateway uses."""

    issuer: str
    authorization_endpoint: str
    token_endpoint: str
    jwks_uri: str
    userinfo_endpoint: str | None
    end_session_endpoint: str | None
    id_token_algorithms: frozenset[str]


@dataclass(frozen=True, slots=True)
class AuthorizationRequest:
    """State of one login attempt, kept in a sealed cookie until the callback."""

    url: str
    state: str
    nonce: str
    verifier: str


@dataclass(frozen=True, slots=True)
class TokenResponse:
    """Tokens from the token endpoint."""

    access_token: str
    id_token: str | None
    refresh_token: str | None
    expires_at: int | None

    def to_json(self) -> dict[str, Any]:
        """Serializable form (sealed before storage)."""
        return {
            "access_token": self.access_token,
            "id_token": self.id_token,
            "refresh_token": self.refresh_token,
            "expires_at": self.expires_at,
        }

    @classmethod
    def from_json(cls, data: Mapping[str, Any]) -> TokenResponse:
        """Inverse of :meth:`to_json`."""
        return cls(
            str(data["access_token"]),
            data.get("id_token"),
            data.get("refresh_token"),
            data.get("expires_at"),
        )


def _https_or_local(url: str) -> bool:
    """True for https endpoints and plain http on loopback development names.

    ``*.localhost`` names are reserved for loopback use (RFC 6761) and can
    never be public hosts, which is why browsers treat them as secure
    contexts. Development stacks use such a name for a local identity provider
    that must resolve identically for the browser and the gateway container.
    """
    parsed = httpx.URL(url)
    if parsed.scheme == "https":
        return True
    host = parsed.host.lower().rstrip(".")
    return parsed.scheme == "http" and (
        host in {"localhost", "127.0.0.1", "::1"} or host.endswith(".localhost")
    )


class OidcClient:
    """Relying-party operations against one issuer."""

    def __init__(
        self,
        http: httpx.AsyncClient,
        *,
        issuer: str,
        client_id: str,
        client_secret: str | None,
        redirect_uri: str,
        scopes: tuple[str, ...],
        clock: Callable[[], float] = time.time,
        allow_insecure_http: bool = False,
    ) -> None:
        self._http = http
        self._issuer = issuer.rstrip("/")
        self._client_id = client_id
        self._client_secret = client_secret
        self._redirect_uri = redirect_uri
        self._scopes = scopes
        self._clock = clock
        self._allow_http = allow_insecure_http
        self._metadata: ProviderMetadata | None = None
        self._jwks: dict[str, jwt.PyJWK] = {}
        self._jwks_fetched_at = 0.0

    @property
    def client_id(self) -> str:
        """The OAuth client id."""
        return self._client_id

    async def metadata(self) -> ProviderMetadata:
        """Discovery document (fetched once, then cached)."""
        if self._metadata is not None:
            return self._metadata
        url = f"{self._issuer}/.well-known/openid-configuration"
        data = await self._get_json(url)
        if data.get("issuer", "").rstrip("/") != self._issuer:
            raise OidcError("discovery issuer does not match the configured issuer")
        try:
            endpoints = {
                name: str(data[name])
                for name in ("authorization_endpoint", "token_endpoint", "jwks_uri")
            }
        except KeyError as exc:
            raise OidcError("discovery document is incomplete") from exc
        for value in endpoints.values():
            if not (self._allow_http or _https_or_local(value)):
                raise OidcError("provider endpoints must use https")
        algorithms = frozenset(data.get("id_token_signing_alg_values_supported", ["RS256"]))
        usable = algorithms & ALLOWED_ID_TOKEN_ALGORITHMS
        if not usable:
            raise OidcError("provider offers no acceptable ID token algorithm")
        self._metadata = ProviderMetadata(
            issuer=str(data["issuer"]),
            authorization_endpoint=endpoints["authorization_endpoint"],
            token_endpoint=endpoints["token_endpoint"],
            jwks_uri=endpoints["jwks_uri"],
            userinfo_endpoint=data.get("userinfo_endpoint"),
            end_session_endpoint=data.get("end_session_endpoint"),
            id_token_algorithms=usable,
        )
        return self._metadata

    async def _get_json(self, url: str) -> dict[str, Any]:
        try:
            response = await self._http.get(url, headers={"Accept": "application/json"})
        except httpx.HTTPError as exc:
            raise OidcError(f"identity provider unreachable: {type(exc).__name__}") from exc
        if response.status_code != 200:  # noqa: PLR2004
            raise OidcError(f"identity provider answered {response.status_code}")
        try:
            data = response.json()
        except ValueError as exc:
            raise OidcError("identity provider sent invalid JSON") from exc
        if not isinstance(data, dict):
            raise OidcError("identity provider sent an unexpected document")
        return data

    async def authorization_request(
        self, *, step_up: bool = False, acr_values: str | None = None
    ) -> AuthorizationRequest:
        """Build the redirect to the provider with fresh state, nonce and PKCE verifier.

        ``step_up`` asks the provider for a fresh interactive sign-in
        (``prompt=login``, ``max_age=0``): publishing and approving need proof
        that the person is at the keyboard now, not just a long-lived session.
        Kiosk sign-ins always use it and may ask for an authentication class
        (``acr_values``, for example a badge or smart-card flow, S9).
        """
        meta = await self.metadata()
        state, nonce, verifier = new_token(), new_token(), new_token(48)
        extra = {"prompt": "login", "max_age": "0"} if step_up else {}
        if acr_values:
            extra["acr_values"] = acr_values
        query = urlencode(
            {
                **extra,
                "response_type": "code",
                "client_id": self._client_id,
                "redirect_uri": self._redirect_uri,
                "scope": " ".join(self._scopes),
                "state": state,
                "nonce": nonce,
                "code_challenge": pkce_challenge(verifier),
                "code_challenge_method": "S256",
            }
        )
        separator = "&" if "?" in meta.authorization_endpoint else "?"
        return AuthorizationRequest(
            f"{meta.authorization_endpoint}{separator}{query}", state, nonce, verifier
        )

    async def _token_request(self, form: dict[str, str]) -> TokenResponse:
        meta = await self.metadata()
        try:
            if self._client_secret is not None:
                response = await self._http.post(
                    meta.token_endpoint,
                    data=form,
                    auth=httpx.BasicAuth(self._client_id, self._client_secret),
                    headers={"Accept": "application/json"},
                )
            else:
                # Public client: PKCE alone, client id in the form.
                response = await self._http.post(
                    meta.token_endpoint,
                    data={**form, "client_id": self._client_id},
                    headers={"Accept": "application/json"},
                )
        except httpx.HTTPError as exc:
            raise OidcError(f"token endpoint unreachable: {type(exc).__name__}") from exc
        if response.status_code in {400, 401}:
            raise OidcRefusedError(f"token endpoint refused the grant ({response.status_code})")
        if response.status_code != 200:  # noqa: PLR2004
            raise OidcError(f"token endpoint answered {response.status_code}")
        try:
            data = response.json()
        except ValueError as exc:
            raise OidcError("token endpoint sent invalid JSON") from exc
        access = data.get("access_token") if isinstance(data, dict) else None
        if not isinstance(access, str) or not access:
            raise OidcError("token response has no access token")
        if str(data.get("token_type", "")).lower() != "bearer":
            raise OidcError("token response has an unsupported token type")
        expires_in = data.get("expires_in")
        expires_at = (
            int(self._clock()) + int(expires_in)
            if isinstance(expires_in, int) and not isinstance(expires_in, bool)
            else None
        )
        id_token = data.get("id_token")
        refresh = data.get("refresh_token")
        return TokenResponse(
            access,
            id_token if isinstance(id_token, str) else None,
            refresh if isinstance(refresh, str) else None,
            expires_at,
        )

    async def exchange_code(self, code: str, verifier: str) -> TokenResponse:
        """Redeem an authorization code with its PKCE verifier."""
        return await self._token_request(
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": self._redirect_uri,
                "code_verifier": verifier,
            }
        )

    async def refresh(self, refresh_token: str) -> TokenResponse:
        """Refresh the IdP tokens (used for token exchange and passthrough)."""
        return await self._token_request(
            {"grant_type": "refresh_token", "refresh_token": refresh_token}
        )

    async def _signing_key(self, kid: str | None, alg: str) -> jwt.PyJWK:
        meta = await self.metadata()
        now = self._clock()
        if kid not in self._jwks and now - self._jwks_fetched_at >= _JWKS_REFRESH_INTERVAL:
            document = await self._get_json(meta.jwks_uri)
            keys: dict[str, jwt.PyJWK] = {}
            for entry in document.get("keys", []):
                if not isinstance(entry, dict) or entry.get("use", "sig") != "sig":
                    continue
                try:
                    parsed = jwt.PyJWK.from_dict(entry)
                except (jwt.PyJWKError, jwt.InvalidKeyError):
                    continue
                keys[str(entry.get("kid", ""))] = parsed
            self._jwks = keys
            self._jwks_fetched_at = now
        key = self._jwks.get(kid or "")
        if key is None and kid is None and len(self._jwks) == 1:
            key = next(iter(self._jwks.values()))
        if key is None:
            raise OidcError("ID token is signed with an unknown key")
        # The algorithm itself is pinned by the caller (discovery allowlist);
        # PyJWT rejects a key whose type does not fit that algorithm.
        return key

    async def verify_id_token(self, id_token: str, *, nonce: str | None) -> dict[str, Any]:
        """Verify an ID token and return its claims.

        ``nonce`` is required for the token of a sign-in. ``None`` is only for
        an ID token from a refresh, which carries the original sign-in's nonce
        or none (OIDC Core 12.2); its subject is compared by the caller.
        """
        meta = await self.metadata()
        try:
            header = jwt.get_unverified_header(id_token)
        except jwt.InvalidTokenError as exc:
            raise OidcError("ID token is malformed") from exc
        alg = str(header.get("alg", ""))
        if alg not in meta.id_token_algorithms:
            raise OidcError("ID token uses a disallowed algorithm")
        kid = header.get("kid")
        key = await self._signing_key(kid if isinstance(kid, str) else None, alg)
        try:
            claims: dict[str, Any] = jwt.decode(
                id_token,
                key.key,
                algorithms=[alg],
                audience=self._client_id,
                issuer=meta.issuer,
                leeway=_CLOCK_SKEW,
                options={"require": ["iss", "sub", "aud", "exp", "iat"]},
            )
        except jwt.InvalidTokenError as exc:
            raise OidcError(f"ID token rejected: {type(exc).__name__}") from exc
        token_nonce = claims.get("nonce")
        if nonce is not None and (not isinstance(token_nonce, str) or token_nonce != nonce):
            raise OidcError("ID token nonce mismatch")
        audiences = claims["aud"] if isinstance(claims["aud"], list) else [claims["aud"]]
        if len(audiences) > 1 and claims.get("azp") != self._client_id:
            raise OidcError("ID token azp does not name this client")
        return claims

    async def verify_logout_token(
        self, logout_token: str, *, now: float, max_age_seconds: int = 300
    ) -> dict[str, Any]:
        """Verify an OIDC Back-Channel Logout 1.0 logout token (section 2.6).

        Signature against the IdP's JWKS with an allowed algorithm, ``iss``,
        ``aud`` = this client, ``iat`` no older than ``max_age_seconds``, the
        back-channel logout event, ``sub`` and/or ``sid``, and **no** ``nonce``
        (which keeps an ID token from being replayed as a logout token).
        Replay (``jti``) is checked by the caller, which owns the storage.
        """
        meta = await self.metadata()
        try:
            header = jwt.get_unverified_header(logout_token)
        except jwt.InvalidTokenError as exc:
            raise OidcError("logout token is malformed") from exc
        alg = str(header.get("alg", ""))
        if alg not in meta.id_token_algorithms:
            raise OidcError("logout token uses a disallowed algorithm")
        kid = header.get("kid")
        key = await self._signing_key(kid if isinstance(kid, str) else None, alg)
        try:
            claims: dict[str, Any] = jwt.decode(
                logout_token,
                key.key,
                algorithms=[alg],
                audience=self._client_id,
                issuer=meta.issuer,
                leeway=_CLOCK_SKEW,
                options={"require": ["iss", "aud", "iat", "jti"], "verify_exp": True},
            )
        except jwt.InvalidTokenError as exc:
            raise OidcError(f"logout token rejected: {type(exc).__name__}") from exc
        iat = claims.get("iat")
        if not isinstance(iat, int | float) or abs(now - float(iat)) > max_age_seconds:
            raise OidcError("logout token is too old")
        events = claims.get("events")
        if not isinstance(events, dict) or not isinstance(events.get(BACKCHANNEL_EVENT), dict):
            raise OidcError("logout token lacks the back-channel logout event")
        if "nonce" in claims:
            raise OidcError("logout token must not carry a nonce")
        sub, sid = claims.get("sub"), claims.get("sid")
        if not (isinstance(sub, str) and sub) and not (isinstance(sid, str) and sid):
            raise OidcError("logout token names neither subject nor session")
        if not isinstance(claims.get("jti"), str) or not claims["jti"]:
            raise OidcError("logout token has no jti")
        return claims

    async def end_session(self, id_token: str) -> bool:
        """End the IdP session server-side (kiosk idle expiry, S9); best effort.

        RP-initiated logout with ``id_token_hint`` and no redirect: providers
        such as Keycloak end the session named by the token's ``sid``. Returns
        whether the provider accepted the request.
        """
        url = await self.logout_url(id_token=id_token, post_logout_redirect=None)
        if url is None:
            return False
        try:
            response = await self._http.get(url, follow_redirects=False, timeout=5.0)
        except httpx.HTTPError:
            return False
        return response.status_code < 400  # noqa: PLR2004

    async def userinfo(self, access_token: str) -> dict[str, Any]:
        """Userinfo claims (empty when the provider has no userinfo endpoint)."""
        meta = await self.metadata()
        if meta.userinfo_endpoint is None:
            return {}
        try:
            response = await self._http.get(
                meta.userinfo_endpoint,
                headers={"Authorization": f"Bearer {access_token}", "Accept": "application/json"},
            )
        except httpx.HTTPError as exc:
            raise OidcError(f"userinfo endpoint unreachable: {type(exc).__name__}") from exc
        if response.status_code != 200:  # noqa: PLR2004
            raise OidcError(f"userinfo endpoint answered {response.status_code}")
        content_type = response.headers.get("content-type", "")
        if not content_type.startswith("application/json"):
            # Signed/encrypted userinfo is not supported; claims from the ID
            # token are used alone.
            return {}
        try:
            data = json.loads(response.content)
        except ValueError as exc:
            raise OidcError("userinfo is not JSON") from exc
        return data if isinstance(data, dict) else {}

    async def logout_url(
        self, *, id_token: str | None, post_logout_redirect: str | None
    ) -> str | None:
        """RP-initiated logout URL, when the provider supports it."""
        meta = await self.metadata()
        if meta.end_session_endpoint is None:
            return None
        params: dict[str, str] = {"client_id": self._client_id}
        if id_token:
            params["id_token_hint"] = id_token
        if post_logout_redirect:
            params["post_logout_redirect_uri"] = post_logout_redirect
        separator = "&" if "?" in meta.end_session_endpoint else "?"
        return f"{meta.end_session_endpoint}{separator}{urlencode(params)}"
