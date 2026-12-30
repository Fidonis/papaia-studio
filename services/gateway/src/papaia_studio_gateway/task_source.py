"""Channel ``tasks``: other modules read the person's tasks in Studio (security 1.4).

Studio is a task source of the list "Meine Aufgaben" like Data and Flow. The
personal area (``papaia-me``), the workplace (``papaia-work``), the workflow
module (``flow-console``) and Studio's own gateway exchange the person's token
for Studio's audience with the contract package's exchange client and call
``GET /api/v1/me/tasks`` and ``GET /api/v1/me/tasks/summary``. The token is
checked here before anything else happens:

* signature against the issuer's JWKS with an asymmetric algorithm (the
  algorithm must be one of :data:`_ALGORITHMS`; ``none`` and HMAC never pass);
* ``iss`` the configured issuer, exactly one audience equal to Studio's;
* ``azp`` in the allow list of callers, else 403 (``caller``);
* no ``client_id``: a service account's token is refused (``service_token``),
  a task list always belongs to a person;
* ``sub``, ``iat`` and ``exp`` present, not expired, and a lifetime of at most
  the configured maximum (exchanged tokens are short-lived).

The claims are mapped with the gateway's claim mapping, so groups, roles and
``person_id`` mean the same as in a console session. An exchange maps the claims
of the *exchanging* client, though, and that client may send no groups or full
paths: :meth:`TaskSourceAuth.complete` then takes the groups of the person's
last console sign-in, else shared apps would be missing without a word. Each caller reaches the
routes of the caller table (:data:`papaia_studio_core.channels.CALLER_RULES`):
the two task routes, and for ``flow-console`` also the list of the person's
apps, reduced by :func:`app_choices`. The API proxy answers every other route
with 403 and the control plane checks caller and channel again from the
principal assertion. Refusals carry a stable ``code``
that never contains token material.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final

import jwt

from papaia_studio_core.channels import CALLER_RULES
from papaia_studio_gateway.assistant_auth import AssistantAuthError, JwksSource
from papaia_studio_gateway.claims import (
    ClaimMapping,
    ClaimMappingError,
    Identity,
    complete_groups,
    map_claims,
)

__all__ = [
    "DEFAULT_CALLERS",
    "TaskCaller",
    "TaskSourceAuth",
    "TaskSourceError",
    "TaskSourceSurface",
    "app_choices",
    "looks_like_jwt",
]

#: Callers of the task routes (security 1.4): the personal area, the workplace,
#: the workflow module's console and Studio's own gateway.
DEFAULT_CALLERS: Final = frozenset(CALLER_RULES)
_ALGORITHMS: Final = frozenset(
    {"RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384", "ES512"}
)
_LEEWAY: Final = 10
#: Upper bound of a bearer the channel reads at all.
_MAX_TOKEN_BYTES: Final = 16 * 1024


class TaskSourceError(Exception):
    """A refused call; ``code`` is stable and safe to log, ``status`` the HTTP status."""

    def __init__(self, code: str, status: int = 401) -> None:
        super().__init__(code)
        self.code = code
        self.status = status


@dataclass(frozen=True, slots=True)
class TaskCaller:
    """A verified call of the channel ``tasks``: whose tasks, which module asks."""

    identity: Identity
    #: ``azp`` of the token: the module that reads the list.
    caller: str
    expires_at: datetime


def looks_like_jwt(value: str) -> bool:
    """A compact JWS (three segments); device-grant tokens of the CLI are opaque."""
    return 0 < len(value) <= _MAX_TOKEN_BYTES and value.count(".") == 2  # noqa: PLR2004


#: Bounds of the workflow module's reader: one item outside them and it drops
#: the whole answer, so every text is brought inside them here.
_MAX_CHOICES: Final = 200
_MAX_CHOICE_NAME: Final = 200
_MAX_CHOICE_TEXT: Final = 2000
_CHOICE_ID: Final = re.compile(r"[A-Za-z0-9._:-]{1,128}")
_NOT_TEXT: Final = re.compile(r"[\x00-\x20\x7f]+")


def _choice_text(value: Any, limit: int) -> str:
    return _NOT_TEXT.sub(" ", value).strip()[:limit] if isinstance(value, str) else ""


def app_choices(content: bytes) -> dict[str, list[dict[str, str]]] | None:
    """The control plane's app list as the workflow module may see it.

    Only what an author chooses an app by: id, name and description. An app
    that exists as a preview only cannot serve a step and is left out. ``None``
    for an answer that is no app list.
    """
    try:
        body = json.loads(content)
    except ValueError:
        return None
    items = body.get("items") if isinstance(body, dict) else None
    if not isinstance(items, list):
        return None
    chosen: dict[str, dict[str, str]] = {}
    for item in items[:_MAX_CHOICES]:
        if not isinstance(item, dict) or item.get("status") == "preview":
            continue
        app_id, name = item.get("id"), _choice_text(item.get("name"), _MAX_CHOICE_NAME)
        if isinstance(app_id, str) and _CHOICE_ID.fullmatch(app_id) and name:
            chosen.setdefault(
                app_id,
                {
                    "id": app_id,
                    "name": name,
                    "description": _choice_text(item.get("description"), _MAX_CHOICE_TEXT),
                },
            )
    return {"items": list(chosen.values())}


def _audiences(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list) and all(isinstance(a, str) for a in value):
        return list(value)
    return []


class TaskSourceAuth:
    """Verifies the person's exchanged token of a task-route call."""

    def __init__(  # noqa: PLR0913 - the configured contract of the channel
        self,
        *,
        issuer: str,
        audience: str,
        callers: frozenset[str],
        keys: JwksSource,
        claims: ClaimMapping,
        max_lifetime: int = 300,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._issuer = issuer.rstrip("/")
        self._audience = audience
        self._callers = callers
        self._keys = keys
        self._claims = claims
        self._max_lifetime = max_lifetime
        self._clock = clock

    async def authenticate(self, bearer: str) -> TaskCaller:
        """Verify ``bearer``; raises :class:`TaskSourceError`."""
        if not looks_like_jwt(bearer):
            raise TaskSourceError("invalid")
        claims = await self._verify(bearer)
        try:
            identity = map_claims(self._claims, claims)
        except ClaimMappingError as exc:
            raise TaskSourceError("claims", 403) from exc
        return TaskCaller(
            identity=identity,
            caller=str(claims["azp"]),
            expires_at=datetime.fromtimestamp(float(claims["exp"]), UTC),
        )

    def complete(self, identity: Identity, known: Iterable[str] = ()) -> Identity:
        """``identity`` with groups by name (:func:`complete_groups`)."""
        return complete_groups(self._claims, identity, known)

    async def _key(self, kid: str | None) -> dict[str, Any]:
        try:
            return await self._keys.key(kid)
        except AssistantAuthError as exc:
            if exc.status == 503:  # noqa: PLR2004
                raise TaskSourceError("keys_unavailable", 503) from exc
            raise TaskSourceError("signature") from exc

    async def _verify(self, bearer: str) -> dict[str, Any]:  # noqa: PLR0912 - one refusal per rule
        try:
            header = jwt.get_unverified_header(bearer)
        except jwt.InvalidTokenError as exc:
            raise TaskSourceError("invalid") from exc
        alg = header.get("alg")
        if alg not in _ALGORITHMS:
            raise TaskSourceError("invalid")
        kid = header.get("kid")
        jwk = await self._key(kid if isinstance(kid, str) else None)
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
            raise TaskSourceError("expired") from exc
        except jwt.InvalidSignatureError as exc:
            raise TaskSourceError("signature") from exc
        except (jwt.InvalidTokenError, jwt.PyJWKError) as exc:
            raise TaskSourceError("invalid") from exc
        if str(claims.get("iss", "")).rstrip("/") != self._issuer:
            raise TaskSourceError("issuer")
        if _audiences(claims.get("aud")) != [self._audience]:
            raise TaskSourceError("audience")
        if claims.get("azp") not in self._callers:
            raise TaskSourceError("caller", 403)
        if claims.get("client_id") is not None:
            raise TaskSourceError("service_token", 403)
        exp, iat = claims.get("exp"), claims.get("iat")
        now = self._clock()
        if (
            isinstance(exp, bool)
            or isinstance(iat, bool)
            or not isinstance(exp, int | float)
            or not isinstance(iat, int | float)
            or exp - iat > self._max_lifetime
            or exp - now > self._max_lifetime + _LEEWAY
        ):
            raise TaskSourceError("lifetime")
        sub = claims.get("sub")
        if not isinstance(sub, str) or not sub:
            raise TaskSourceError("invalid")
        return claims


@dataclass(frozen=True, slots=True)
class TaskSourceSurface:
    """What the API proxy needs for the channel: the verifier and the rate limit."""

    auth: TaskSourceAuth
    #: Calls per person and minute (a counter polls the summary).
    rate_per_minute: int = 120
    #: Groups of the person's last console sign-in, for a token without groups.
    known_groups: Callable[[str, str], Awaitable[Iterable[str]]] | None = None
    #: Verifier of the person's token of a papaia Flow run (ADR-0113): the same
    #: rules, the run client of Flow as the only caller.
    runs: TaskSourceAuth | None = None

    async def identity(self, caller: TaskCaller) -> Identity:
        """The caller's person with the groups Studio decides by."""
        known: Iterable[str] = ()
        if not caller.identity.groups and self.known_groups is not None:
            known = await self.known_groups(caller.identity.tenant, caller.identity.sub)
        return self.auth.complete(caller.identity, known)
