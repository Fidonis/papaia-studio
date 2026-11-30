"""Sign-in channel ``assistant``: the person's token plus the assistant's signed context (ADR-0072).

An assistant of papaia-assist works for one person. Its gate exchanges the
person's offline grant at the identity provider for a token with exactly one
audience, Studio's assistant audience, and signs a short context assertion
that names the acting assistant and the room (Assist ADR 0006). Both are
checked here before anything else happens:

Token (``Authorization: Bearer``)
    signature against the issuer's JWKS with an asymmetric algorithm, ``iss``,
    exactly one audience equal to the configured one, ``azp`` among the
    authorized parties, ``sub`` present, ``exp`` in the future and a lifetime
    of at most 300 seconds. A token with ``client_id`` is a service account's
    token and is refused, also when it names a person: an assistant always
    acts for a person (CORE-P01). The claims are mapped with the gateway's
    claim mapping, so groups, attributes and ``person_id`` mean the same as
    in a console session.

Context (``X-Papaia-Assist-Context``)
    compact JWS, ``typ`` ``papaia-assist-context+jwt``, ES256 only (the
    algorithm is fixed here, never taken from the header), key by ``kid``,
    ``iss`` and ``aud`` as configured, ``iat``/``exp`` at most 60 seconds
    apart, ``jti`` used once (shared store), ``ty_tok`` the SHA-256 of the
    bearer (base64url without padding), ``sub`` equal to the token's subject,
    ``act.sub`` of the form ``assist:<id>`` and ``ty_room`` ``direct`` or
    ``group``. Without ``ty_room`` the room counts as a group room. Members
    are never part of the context (``ty_participants`` is refused).

Participants (``X-Papaia-Room-Participants``, group rooms only; S-20, ISB WS-14)
    compact JWS of the same signer (Assist's gate), ``typ``
    ``papaia-room-participants+jwt``, ES256 on P-256, header exactly ``alg``,
    ``kid`` and ``typ``. The claim set is closed: ``iss`` and ``aud`` as for
    the context, ``qid`` (the question the list belongs to), ``room_id``,
    ``participants`` (the ``sub`` of every member, distinct, at most
    :data:`MAX_PARTICIPANTS`, the caller among them), ``iat``/``exp`` at most
    60 seconds apart and ``jti``, accepted once within 120 seconds. Refusal
    codes start with ``participants_``. A group room without a list gets
    public content only; a direct conversation carries no list.

Both once-only ids are recorded after every other check passed, so a refused
call never burns the ids of a genuine one. Refusals carry a stable ``code``
that never contains token material.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Final, Literal, Protocol

import httpx
import jwt
from jwt.algorithms import ECAlgorithm

from papaia_studio_gateway.claims import ClaimMapping, ClaimMappingError, Identity, map_claims

__all__ = [
    "CONTEXT_HEADER",
    "CONTEXT_TYPE",
    "PARTICIPANTS_HEADER",
    "PARTICIPANTS_TYPE",
    "AssistantAuth",
    "AssistantAuthError",
    "AssistantCaller",
    "JtiStore",
    "JwksSource",
    "MAX_PARTICIPANTS",
    "MemoryJtiStore",
    "Participants",
    "RoomKind",
    "token_hash",
]

CONTEXT_HEADER: Final = "X-Papaia-Assist-Context"
CONTEXT_TYPE: Final = "papaia-assist-context+jwt"
PARTICIPANTS_HEADER: Final = "X-Papaia-Room-Participants"
PARTICIPANTS_TYPE: Final = "papaia-room-participants+jwt"
#: How long the id of a participant list stays recorded (ISB WS-14).
PARTICIPANTS_REPLAY_WINDOW: Final = 120
#: Longest lifetime of an exchanged token (Assist ADR 0006).
MAX_TOKEN_LIFETIME: Final = 300
#: Longest lifetime of a context assertion.
MAX_CONTEXT_LIFETIME: Final = 60
_LEEWAY: Final = 10
#: Largest group room whose members are evaluated one by one (owner decision,
#: ADR-0072): Assist sends no list for a larger room, which then receives
#: public content only.
MAX_PARTICIPANTS: Final = 100
_MAX_PARTICIPANTS_LENGTH: Final = 32 * 1024
_SUBJECT: Final = re.compile(r"[!#-~]{1,255}")
_ID: Final = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
_PARTICIPANTS_HEADER_KEYS: Final = frozenset({"alg", "kid", "typ"})
_PARTICIPANTS_CLAIMS: Final = frozenset(
    {"iss", "aud", "qid", "room_id", "participants", "iat", "exp", "jti"}
)
_TOKEN_ALGORITHMS: Final = frozenset(
    {"RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384", "ES512"}
)
_ASSISTANT: Final = re.compile(r"^assist:[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_JWKS_REFRESH: Final = 300.0
_REFETCH: Final = 30.0
_ES256: Final = ECAlgorithm(ECAlgorithm.SHA256)

RoomKind = Literal["direct", "group"]


class AssistantAuthError(Exception):
    """A refused call; ``code`` is stable and safe to log, ``status`` the HTTP status."""

    def __init__(self, code: str, status: int = 401) -> None:
        super().__init__(code)
        self.code = code
        self.status = status


@dataclass(frozen=True, slots=True)
class Participants:
    """The signed member list of a group room (``X-Papaia-Room-Participants``)."""

    #: The question the list was signed for (Assist's id, logged with the call).
    qid: str
    #: Subjects of every member, the caller included.
    subs: tuple[str, ...]
    jti: str
    expires_at: datetime

    @property
    def count(self) -> int:
        """Number of members of the room (including the caller)."""
        return len(self.subs)


@dataclass(frozen=True, slots=True)
class AssistantCaller:
    """A verified assistant call: who it is for, which assistant, which room."""

    identity: Identity
    assistant: str
    room: RoomKind
    jti: str
    bearer: str
    expires_at: datetime
    #: Members of a group room, when Assist sent them (``None`` otherwise).
    participants: Participants | None = None


class JtiStore(Protocol):
    """Once-only store of assertion ids (the revocation store fits)."""

    async def remember_jti(self, jti: str, expires_at: datetime) -> bool:
        """Record ``jti``; ``False`` when it was recorded before."""
        ...


class MemoryJtiStore:
    """Process-local once-only store (tests and single-process development)."""

    def __init__(self) -> None:
        self._seen: dict[str, datetime] = {}

    async def remember_jti(self, jti: str, expires_at: datetime) -> bool:
        """Record ``jti`` until ``expires_at``."""
        now = datetime.now(UTC)
        for key in [k for k, v in self._seen.items() if v <= now]:
            del self._seen[key]
        if jti in self._seen:
            return False
        self._seen[jti] = expires_at
        return True


def token_hash(bearer: str) -> str:
    """``ty_tok``: base64url (no padding) of SHA-256 over the bearer string."""
    digest = hashlib.sha256(bearer.encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


class JwksSource:
    """Public keys from a JWKS URL (refreshed, refetched once for an unknown ``kid``) or a document.

    ``discovery`` is an issuer whose ``.well-known/openid-configuration``
    names the JWKS URL; used when no URL is configured.
    """

    def __init__(
        self,
        http: httpx.AsyncClient | None,
        *,
        url: str | None = None,
        document: Mapping[str, Any] | None = None,
        discovery: str | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if sum(x is not None for x in (url, document, discovery)) != 1:
            raise ValueError("exactly one of url, document or discovery is required")
        if (url is not None or discovery is not None) and http is None:
            raise ValueError("a JWKS URL needs an HTTP client")
        self._http = http
        self._url = url
        self._discovery = discovery.rstrip("/") if discovery is not None else None
        self._clock = clock
        self._keys: dict[str, dict[str, Any]] = {}
        self._fetched_at: float | None = None
        if document is not None:
            self._keys = _index(document)

    async def _fetch_json(self, url: str) -> Any:
        assert self._http is not None  # noqa: S101 - checked in __init__
        try:
            response = await self._http.get(url, headers={"Accept": "application/json"})
        except httpx.HTTPError as exc:
            raise AssistantAuthError("keys_unavailable", 503) from exc
        if response.status_code != 200:  # noqa: PLR2004
            raise AssistantAuthError("keys_unavailable", 503)
        try:
            return response.json()
        except ValueError as exc:
            raise AssistantAuthError("keys_unavailable", 503) from exc

    async def _refresh(self) -> None:
        url = self._url
        if url is None and self._discovery is not None:
            meta = await self._fetch_json(f"{self._discovery}/.well-known/openid-configuration")
            found = meta.get("jwks_uri") if isinstance(meta, dict) else None
            if not isinstance(found, str):
                raise AssistantAuthError("keys_unavailable", 503)
            url = self._url = found
        if url is None:
            return
        document = await self._fetch_json(url)
        if not isinstance(document, dict):
            raise AssistantAuthError("keys_unavailable", 503)
        self._keys = _index(document)
        self._fetched_at = self._clock()

    async def key(self, kid: str | None) -> dict[str, Any]:
        """The JWK with ``kid`` (or the only key when the token names none)."""
        static = self._url is None and self._discovery is None
        stale = self._fetched_at is None or self._clock() - self._fetched_at >= _JWKS_REFRESH
        unknown = kid is not None and kid not in self._keys
        recent = self._fetched_at is not None and self._clock() - self._fetched_at < _REFETCH
        if not static and (stale or (unknown and not recent)):
            # An unknown kid refetches, but not more often than every 30 seconds.
            await self._refresh()
        if kid is None and len(self._keys) == 1:
            return next(iter(self._keys.values()))
        found = self._keys.get(kid or "")
        if found is None:
            raise AssistantAuthError("signature")
        return found


def _index(document: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    keys = document.get("keys")
    result: dict[str, dict[str, Any]] = {}
    if not isinstance(keys, list):
        return result
    for entry in keys:
        if not isinstance(entry, dict) or entry.get("use", "sig") != "sig" or "d" in entry:
            continue
        result[str(entry.get("kid", ""))] = entry
    return result


def _b64json(segment: str) -> dict[str, Any]:
    try:
        raw = base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4))
        value = json.loads(raw)
    except (ValueError, UnicodeDecodeError) as exc:
        raise AssistantAuthError("context_invalid") from exc
    if not isinstance(value, dict):
        raise AssistantAuthError("context_invalid")
    return value


def _audiences(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list) and all(isinstance(a, str) for a in value):
        return list(value)
    return []


class AssistantAuth:
    """Verifies the token and the context of one assistant call."""

    def __init__(  # noqa: PLR0913 - the configured contract of the channel
        self,
        *,
        issuer: str,
        audience: str,
        parties: frozenset[str],
        token_keys: JwksSource,
        context_issuer: str,
        context_keys: JwksSource,
        claims: ClaimMapping,
        jti_store: JtiStore,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._issuer = issuer.rstrip("/")
        self._audience = audience
        self._parties = parties
        self._token_keys = token_keys
        self._context_issuer = context_issuer
        self._context_keys = context_keys
        self._claims = claims
        self._jti = jti_store
        self._clock = clock

    @property
    def audience(self) -> str:
        """The one audience an assistant's token carries."""
        return self._audience

    async def authenticate(
        self, authorization: str | None, context: str | None, participants: str | None = None
    ) -> AssistantCaller:
        """Verify the parts of a call; raises :class:`AssistantAuthError`."""
        if not authorization or not authorization.startswith("Bearer "):
            raise AssistantAuthError("token_missing")
        bearer = authorization.removeprefix("Bearer ").strip()
        if not bearer:
            raise AssistantAuthError("token_missing")
        now = self._clock()
        claims = await self._verify_token(bearer, now)
        try:
            identity = map_claims(self._claims, claims)
        except ClaimMappingError as exc:
            raise AssistantAuthError("token_claims", 403) from exc
        subject = str(claims["sub"])
        assistant, room, jti, context_expires = await self._verify_context(
            context, bearer=bearer, subject=subject, now=now
        )
        members: Participants | None = None
        if participants is not None:
            if room != "group":
                raise AssistantAuthError("participants_invalid")
            members = await self._verify_participants(participants, subject=subject, now=now)
        # Recorded last, so a refused call never burns a genuine id.
        if not await self._jti.remember_jti(f"assist-ctx:{jti}", context_expires):
            raise AssistantAuthError("context_replay")
        if members is not None and not await self._jti.remember_jti(
            f"assist-room:{self._context_issuer} {members.jti}", members.expires_at
        ):
            raise AssistantAuthError("participants_replay")
        return AssistantCaller(
            identity=identity,
            assistant=assistant,
            room=room,
            jti=jti,
            bearer=bearer,
            expires_at=datetime.fromtimestamp(float(claims["exp"]), UTC),
            participants=members,
        )

    async def _verify_token(self, bearer: str, now: float) -> dict[str, Any]:  # noqa: PLR0912 - one refusal per rule
        try:
            header = jwt.get_unverified_header(bearer)
        except jwt.InvalidTokenError as exc:
            raise AssistantAuthError("token_invalid") from exc
        alg = header.get("alg")
        if alg not in _TOKEN_ALGORITHMS:
            raise AssistantAuthError("token_invalid")
        kid = header.get("kid")
        jwk = await self._token_keys.key(kid if isinstance(kid, str) else None)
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
            raise AssistantAuthError("token_expired") from exc
        except (jwt.InvalidTokenError, jwt.PyJWKError) as exc:
            raise AssistantAuthError("token_invalid") from exc
        if str(claims.get("iss", "")).rstrip("/") != self._issuer:
            raise AssistantAuthError("token_issuer")
        if _audiences(claims.get("aud")) != [self._audience]:
            # Keycloak issues several audiences when asked for several; one is the rule.
            raise AssistantAuthError("token_audience")
        if claims.get("azp") not in self._parties:
            raise AssistantAuthError("token_party", 403)
        if claims.get("client_id") is not None:
            raise AssistantAuthError("service_token", 403)
        exp, iat = claims.get("exp"), claims.get("iat")
        if (
            not isinstance(exp, int | float)
            or not isinstance(iat, int | float)
            or exp - iat > MAX_TOKEN_LIFETIME
            or exp - now > MAX_TOKEN_LIFETIME + _LEEWAY
        ):
            raise AssistantAuthError("token_lifetime")
        sub = claims.get("sub")
        if not isinstance(sub, str) or not sub:
            raise AssistantAuthError("token_invalid")
        return claims

    async def _verify_context(  # noqa: PLR0912, PLR0915 - one refusal per rule
        self,
        value: str | None,
        *,
        bearer: str,
        subject: str,
        now: float,
    ) -> tuple[str, RoomKind, str, datetime]:
        if not value or not value.strip():
            raise AssistantAuthError("context_missing")
        parts = value.strip().split(".")
        if len(parts) != 3:  # noqa: PLR2004
            raise AssistantAuthError("context_invalid")
        header = _b64json(parts[0])
        claims = _b64json(parts[1])
        if header.get("typ") != CONTEXT_TYPE or header.get("alg") != "ES256":
            raise AssistantAuthError("context_invalid")
        kid = header.get("kid")
        jwk = await self._context_keys.key(kid if isinstance(kid, str) else None)
        try:
            public = ECAlgorithm.from_jwk(json.dumps(jwk))
            signature = base64.urlsafe_b64decode(parts[2] + "=" * (-len(parts[2]) % 4))
        except (jwt.InvalidKeyError, ValueError) as exc:
            raise AssistantAuthError("context_signature") from exc
        if jwk.get("kty") != "EC" or jwk.get("crv") != "P-256":
            raise AssistantAuthError("context_signature")
        if not _ES256.verify(f"{parts[0]}.{parts[1]}".encode("ascii"), public, signature):
            raise AssistantAuthError("context_signature")
        if claims.get("iss") != self._context_issuer:
            raise AssistantAuthError("context_issuer")
        if claims.get("aud") != self._audience:
            raise AssistantAuthError("context_audience")
        iat, exp = claims.get("iat"), claims.get("exp")
        if (
            isinstance(iat, bool)
            or isinstance(exp, bool)
            or not isinstance(iat, int | float)
            or not isinstance(exp, int | float)
        ):
            raise AssistantAuthError("context_invalid")
        if now > exp + _LEEWAY:
            raise AssistantAuthError("context_expired")
        if exp <= iat or exp - iat > MAX_CONTEXT_LIFETIME or now + _LEEWAY < iat:
            raise AssistantAuthError("context_lifetime")
        tok = claims.get("ty_tok")
        if not isinstance(tok, str) or not hmac.compare_digest(
            tok.encode("utf-8"), token_hash(bearer).encode("utf-8")
        ):
            raise AssistantAuthError("context_binding")
        sub = claims.get("sub")
        if not isinstance(sub, str) or not hmac.compare_digest(
            sub.encode("utf-8"), subject.encode("utf-8")
        ):
            raise AssistantAuthError("context_subject")
        act = claims.get("act")
        actor = act.get("sub") if isinstance(act, dict) else None
        if not isinstance(actor, str) or not _ASSISTANT.fullmatch(actor):
            raise AssistantAuthError("context_actor")
        room_claim = claims.get("ty_room")
        if room_claim not in {None, "direct", "group"}:
            raise AssistantAuthError("context_invalid")
        room: RoomKind = "direct" if room_claim == "direct" else "group"
        if "ty_participants" in claims:
            # Members come only in the signed list bound to one question (S-20).
            raise AssistantAuthError("context_invalid")
        jti = claims.get("jti")
        if not isinstance(jti, str) or not 0 < len(jti) <= 200:  # noqa: PLR2004
            raise AssistantAuthError("context_invalid")
        expires = datetime.fromtimestamp(float(exp), UTC) + timedelta(seconds=2 * _LEEWAY)
        return actor, room, jti, expires

    async def _verify_participants(  # noqa: PLR0912 - one refusal per rule
        self, value: str, *, subject: str, now: float
    ) -> Participants:
        """Check the signed participant list (S-20); the once-only id is recorded later."""
        text = value.strip()
        parts = text.split(".")
        if not text or len(text) > _MAX_PARTICIPANTS_LENGTH or len(parts) != 3:  # noqa: PLR2004
            raise AssistantAuthError("participants_invalid")
        try:
            header = _b64json(parts[0])
            claims = _b64json(parts[1])
        except AssistantAuthError as exc:
            raise AssistantAuthError("participants_invalid") from exc
        kid = header.get("kid")
        if (
            set(header) != _PARTICIPANTS_HEADER_KEYS
            or header.get("alg") != "ES256"
            or header.get("typ") != PARTICIPANTS_TYPE
            or not isinstance(kid, str)
            or set(claims) != _PARTICIPANTS_CLAIMS
        ):
            raise AssistantAuthError("participants_invalid")
        jwk = await self._context_keys.key(kid)
        if jwk.get("kty") != "EC" or jwk.get("crv") != "P-256":
            raise AssistantAuthError("participants_signature")
        try:
            public = ECAlgorithm.from_jwk(json.dumps(jwk))
            signature = base64.urlsafe_b64decode(parts[2] + "=" * (-len(parts[2]) % 4))
        except (jwt.InvalidKeyError, ValueError) as exc:
            raise AssistantAuthError("participants_signature") from exc
        if not _ES256.verify(f"{parts[0]}.{parts[1]}".encode("ascii"), public, signature):
            raise AssistantAuthError("participants_signature")
        if claims["iss"] != self._context_issuer:
            raise AssistantAuthError("participants_issuer")
        if claims["aud"] != self._audience:
            raise AssistantAuthError("participants_audience")
        iat, exp = claims["iat"], claims["exp"]
        if not all(isinstance(t, int) and not isinstance(t, bool) for t in (iat, exp)):
            raise AssistantAuthError("participants_invalid")
        if now > exp + _LEEWAY:
            raise AssistantAuthError("participants_expired")
        if exp <= iat or exp - iat > MAX_CONTEXT_LIFETIME or now + _LEEWAY < iat:
            raise AssistantAuthError("participants_lifetime")
        qid, room_id, jti = claims["qid"], claims["room_id"], claims["jti"]
        if not all(isinstance(v, str) and _ID.fullmatch(v) for v in (qid, room_id, jti)):
            raise AssistantAuthError("participants_invalid")
        subs = claims["participants"]
        if (
            not isinstance(subs, list)
            or not 1 <= len(subs) <= MAX_PARTICIPANTS
            or not all(isinstance(s, str) and _SUBJECT.fullmatch(s) for s in subs)
            or len(set(subs)) != len(subs)
        ):
            raise AssistantAuthError("participants_invalid")
        if subject not in subs:
            # A list that leaves out the caller describes some other room.
            raise AssistantAuthError("participants_caller", 403)
        window = max(float(exp) + _LEEWAY, now + PARTICIPANTS_REPLAY_WINDOW)
        return Participants(
            qid=str(qid),
            subs=tuple(subs),
            jti=str(jti),
            expires_at=datetime.fromtimestamp(window, UTC),
        )
