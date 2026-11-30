"""Person tokens of the personal area for Studio's module API (S-23, PLT-57-A3).

The personal area ("Mein Bereich") exchanges the person's token for one with
exactly one audience, Studio's own ``papaia-studio-me``, and calls the module
API with it. This module accepts such a token and nothing else:

* signature against the issuer's JWKS with an asymmetric algorithm, ``iss``
  as configured, ``exp`` in the future, a lifetime of at most 300 seconds;
* exactly one audience, the configured one (two audiences or another
  module's audience: ``401 unauthorized``);
* a person: a token with ``client_id`` or a service account's user name is
  refused (``403 forbidden``), also when it names a person;
* ``azp`` among the configured parties (the personal area's client,
  ``papaia-me``), else ``403 forbidden``.

``auth_time`` is passed on as it is; the control plane answers
``step_up_required`` where the contract needs a fresh sign-in. Refusals carry
a stable reason that never contains token material.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Final

import jwt

from papaia_studio_gateway.assistant_auth import AssistantAuthError, JwksSource
from papaia_studio_gateway.claims import ClaimMapping, ClaimMappingError, Identity, map_claims

__all__ = ["MeAuth", "MeAuthError", "MeCaller"]

#: Longest lifetime of a token for the module API (exchanged tokens, D-09).
MAX_TOKEN_LIFETIME: Final = 300
_LEEWAY: Final = 10
_ALGORITHMS: Final = frozenset(
    {"RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384", "ES512"}
)
#: Keycloak names the user behind a client's service account like this.
_SERVICE_ACCOUNT_PREFIX: Final = "service-account-"
_MAX_BEARER: Final = 8192


class MeAuthError(Exception):
    """A refused call: ``status`` 401 (``unauthorized``) or 403 (``forbidden``), 503 for keys."""

    def __init__(self, reason: str, status: int = 401) -> None:
        super().__init__(reason)
        self.reason = reason
        self.status = status


@dataclass(frozen=True, slots=True)
class MeCaller:
    """A verified call of the personal area for one person."""

    identity: Identity
    #: Time of the person's last interactive sign-in, when the token names it.
    auth_time: int | None


def _audiences(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list) and all(isinstance(a, str) for a in value):
        return list(value)
    return []


class MeAuth:
    """Verifies the bearer token of a module-API call."""

    def __init__(  # noqa: PLR0913 - the configured contract of the route
        self,
        *,
        issuer: str,
        audience: str,
        parties: frozenset[str],
        token_keys: JwksSource,
        claims: ClaimMapping,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._issuer = issuer.rstrip("/")
        self._audience = audience
        self._parties = parties
        self._keys = token_keys
        self._claims = claims
        self._clock = clock

    @property
    def audience(self) -> str:
        """The one audience a token for the module API carries."""
        return self._audience

    async def authenticate(self, authorization: str | None) -> MeCaller:
        """Verify the ``Authorization`` header; raises :class:`MeAuthError`."""
        if not authorization or authorization[:7].lower() != "bearer ":
            raise MeAuthError("token_missing")
        bearer = authorization[7:].strip()
        if not bearer or len(bearer) > _MAX_BEARER:
            raise MeAuthError("token_missing")
        claims = await self._verify(bearer)
        try:
            identity = map_claims(self._claims, claims)
        except ClaimMappingError as exc:
            raise MeAuthError("token_claims", 403) from exc
        auth_time = claims.get("auth_time")
        signed_in = (
            int(auth_time)
            if isinstance(auth_time, int | float) and not isinstance(auth_time, bool)
            else None
        )
        return MeCaller(identity=identity, auth_time=signed_in)

    async def _verify(self, bearer: str) -> dict[str, Any]:  # noqa: PLR0912 - one refusal per rule
        try:
            header = jwt.get_unverified_header(bearer)
        except jwt.InvalidTokenError as exc:
            raise MeAuthError("token_invalid") from exc
        alg = header.get("alg")
        if alg not in _ALGORITHMS:
            raise MeAuthError("token_invalid")
        kid = header.get("kid")
        try:
            jwk = await self._keys.key(kid if isinstance(kid, str) else None)
        except AssistantAuthError as exc:
            if exc.status == 503:  # noqa: PLR2004
                raise MeAuthError("keys_unavailable", 503) from exc
            raise MeAuthError("token_invalid") from exc
        try:
            key = jwt.PyJWK.from_dict(jwk, algorithm=str(alg))
            claims: dict[str, Any] = jwt.decode(
                bearer,
                key.key,
                algorithms=[str(alg)],
                options={"verify_aud": False, "require": ["iss", "sub", "exp", "iat"]},
                leeway=_LEEWAY,
            )
        except jwt.ExpiredSignatureError as exc:
            raise MeAuthError("token_expired") from exc
        except (jwt.InvalidTokenError, jwt.PyJWKError) as exc:
            raise MeAuthError("token_invalid") from exc
        if str(claims.get("iss", "")).rstrip("/") != self._issuer:
            raise MeAuthError("token_issuer")
        if _audiences(claims.get("aud")) != [self._audience]:
            raise MeAuthError("token_audience")
        exp, iat = claims.get("exp"), claims.get("iat")
        now = self._clock()
        if (
            not isinstance(exp, int | float)
            or not isinstance(iat, int | float)
            or exp - iat > MAX_TOKEN_LIFETIME
            or exp - now > MAX_TOKEN_LIFETIME + _LEEWAY
        ):
            raise MeAuthError("token_lifetime")
        sub = claims.get("sub")
        if not isinstance(sub, str) or not sub:
            raise MeAuthError("token_invalid")
        username = claims.get("preferred_username")
        if claims.get("client_id") is not None or (
            isinstance(username, str) and username.startswith(_SERVICE_ACCOUNT_PREFIX)
        ):
            # A service account never stands in for a person (PLT-57-A3).
            raise MeAuthError("service_token", 403)
        party = claims.get("azp")
        if not isinstance(party, str) or party not in self._parties:
            raise MeAuthError("token_party", 403)
        return claims
