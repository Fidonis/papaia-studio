"""Verifier for the papaia Studio app context assertion (S1, ADR-0034, ADR-0046).

With ``token_exchange`` an MCP server receives the person's own token and
enforces that person's rights, but it cannot tell which app asked. The
gateway therefore adds a short signed header to each tool call::

    X-Papaia-Studio-Context: <compact JWS, ES256, typ papaia-studio-context+jwt>

The assertion grants nothing. It is bound to the exact bearer token
(``ty_tok``), to the same subject and to one tool (``ty_scope``), lives at most
60 seconds and is single use (``jti``), so it cannot be moved to another
request, person or tool.

The checks run in the fixed order of ADR-0046 so that every implementation
reports the same code for the same input; ``vectors/v1.json`` is the shared
truth. Only ES256 over P-256 is accepted. The algorithm is fixed here and never
taken from the token header, which closes the classic ``alg`` confusion
attacks (``none``, HMAC with the public key).
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import logging
import re
import time
from collections import OrderedDict
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final, Literal, Protocol

from cryptography.hazmat.primitives.asymmetric.ec import EllipticCurvePublicKey
from jwt.algorithms import ECAlgorithm
from jwt.exceptions import InvalidKeyError

__all__ = [
    "ASSERTION_TYPE",
    "HEADER_NAME",
    "MAX_LIFETIME_SECONDS",
    "AppContext",
    "ContextError",
    "ContextErrorCode",
    "ContextVerifier",
    "LruReplayCache",
    "ReplayCache",
    "token_hash",
]

logger = logging.getLogger(__name__)

HEADER_NAME: Final = "X-Papaia-Studio-Context"
ASSERTION_TYPE: Final = "papaia-studio-context+jwt"
#: The gateway never issues longer-lived assertions (``exp - iat``).
MAX_LIFETIME_SECONDS: Final = 60
#: Replay memory: longer than lifetime plus leeway on both sides, so an id
#: cannot come back while its assertion would still be accepted.
REPLAY_TTL_SECONDS: Final = 120.0

ContextErrorCode = Literal[
    "missing",
    "malformed",
    "signature",
    "issuer",
    "audience",
    "expired",
    "lifetime",
    "replay",
    "token_binding",
    "subject",
    "scope",
]

_B64URL: Final = re.compile(r"^[A-Za-z0-9_-]*$")
_SCOPE: Final = re.compile(r"^tool:(?P<connector>[^/:\s]+)/(?P<tool>[^/:\s]+):(?P<access>[a-z_]+)$")
_TEXT_CLAIMS: Final = ("ty_app", "ty_ver", "ty_tenant", "ty_scope", "ty_tok", "jti")
_TIME_CLAIMS: Final = ("iat", "nbf", "exp")
_P256_COORDINATE_BYTES: Final = 32
_ES256_SIGNATURE_BYTES: Final = 64
_SEGMENTS: Final = 3
_ES256: Final = ECAlgorithm(ECAlgorithm.SHA256)


class ContextError(Exception):
    """The assertion is absent or failed a check.

    ``code`` is stable (see the module docstring) and safe to log: it never
    contains token material.
    """

    def __init__(self, code: ContextErrorCode) -> None:
        super().__init__(code)
        self.code: ContextErrorCode = code


@dataclass(frozen=True, slots=True)
class AppContext:
    """Verified app attribution of one tool call."""

    app_id: str
    release_id: str
    tenant: str
    scope: str
    subject: str
    jti: str


class ReplayCache(Protocol):
    """Single-use store for assertion ids. Pluggable for multi-worker servers."""

    def seen(self, jti: str, now: float) -> bool:
        """Whether ``jti`` was accepted before and is still remembered."""
        ...

    def remember(self, jti: str, now: float) -> None:
        """Record an accepted ``jti``."""
        ...


class LruReplayCache:
    """In-memory replay cache (default).

    Per process: with several workers a replay to another worker is not
    detected. That is acceptable because the assertion grants nothing on its
    own and expires within a minute; servers that need more plug in a shared
    store. When full, the oldest ids (closest to expiry) are dropped first.
    """

    def __init__(self, ttl_seconds: float = REPLAY_TTL_SECONDS, max_entries: int = 100_000) -> None:
        if ttl_seconds <= 0 or max_entries <= 0:
            raise ValueError("ttl_seconds and max_entries must be positive")
        self._ttl = ttl_seconds
        self._max = max_entries
        self._entries: OrderedDict[str, float] = OrderedDict()

    def _purge(self, now: float) -> None:
        while self._entries:
            jti, expires = next(iter(self._entries.items()))
            if expires > now:
                return
            del self._entries[jti]

    def seen(self, jti: str, now: float) -> bool:
        """Whether ``jti`` is remembered at ``now``."""
        self._purge(now)
        return jti in self._entries

    def remember(self, jti: str, now: float) -> None:
        """Remember ``jti`` for the configured time."""
        self._purge(now)
        self._entries[jti] = now + self._ttl
        self._entries.move_to_end(jti)
        while len(self._entries) > self._max:
            self._entries.popitem(last=False)

    def __len__(self) -> int:
        return len(self._entries)


def token_hash(bearer_token: str) -> str:
    """``ty_tok``: base64url without padding of SHA-256 over the bearer string."""
    digest = hashlib.sha256(bearer_token.encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def _b64decode(segment: str) -> bytes:
    if not _B64URL.fullmatch(segment):
        raise ContextError("malformed")
    try:
        return base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4))
    except (binascii.Error, ValueError) as exc:
        raise ContextError("malformed") from exc


def _json_object(segment: str) -> dict[str, Any]:
    try:
        value = json.loads(_b64decode(segment))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ContextError("malformed") from exc
    if not isinstance(value, dict):
        raise ContextError("malformed")
    return value


@dataclass(frozen=True, slots=True)
class _Parsed:
    header: dict[str, Any]
    claims: dict[str, Any]
    signing_input: bytes
    signature: bytes


def _parse(value: str) -> _Parsed:
    """Step 1: structure, ``typ`` and the types of the required claims."""
    parts = value.strip().split(".")
    if len(parts) != _SEGMENTS:
        raise ContextError("malformed")
    header = _json_object(parts[0])
    if header.get("typ") != ASSERTION_TYPE:
        raise ContextError("malformed")
    claims = _json_object(parts[1])
    for name in _TEXT_CLAIMS:
        claim = claims.get(name)
        if not isinstance(claim, str) or not claim:
            raise ContextError("malformed")
    for name in _TIME_CLAIMS:
        claim = claims.get(name)
        # bool is an int subclass; a boolean timestamp is a broken token.
        if isinstance(claim, bool) or not isinstance(claim, int | float):
            raise ContextError("malformed")
    signature = _b64decode(parts[2])
    return _Parsed(header, claims, f"{parts[0]}.{parts[1]}".encode("ascii"), signature)


def _signing_key(jwks: Mapping[str, Any], kid: Any) -> EllipticCurvePublicKey:
    """The P-256 signing key with ``kid``; anything else is a signature failure."""
    if not isinstance(kid, str) or not kid:
        raise ContextError("signature")
    keys = jwks.get("keys")
    if not isinstance(keys, list):
        raise ContextError("signature")
    jwk = next((k for k in keys if isinstance(k, dict) and k.get("kid") == kid), None)
    if (
        jwk is None
        or jwk.get("kty") != "EC"
        or jwk.get("crv") != "P-256"
        or jwk.get("alg") not in {None, "ES256"}
        or jwk.get("use") not in {None, "sig"}
        or "d" in jwk  # a private key in a public key set is a configuration error
    ):
        raise ContextError("signature")
    for coordinate in ("x", "y"):
        raw = jwk.get(coordinate)
        if not isinstance(raw, str) or len(_b64decode(raw)) != _P256_COORDINATE_BYTES:
            raise ContextError("signature")
    try:
        key = ECAlgorithm.from_jwk(jwk)
    except (InvalidKeyError, ValueError) as exc:
        raise ContextError("signature") from exc
    if not isinstance(key, EllipticCurvePublicKey):  # pragma: no cover - "d" refused above
        raise ContextError("signature")
    return key


def _verify_signature(parsed: _Parsed, jwks: Mapping[str, Any]) -> None:
    """Step 2: ES256 only, the key by ``kid``, a raw 64-byte signature."""
    if parsed.header.get("alg") != "ES256":
        raise ContextError("signature")
    key = _signing_key(jwks, parsed.header.get("kid"))
    if len(parsed.signature) != _ES256_SIGNATURE_BYTES:
        raise ContextError("signature")
    if not _ES256.verify(parsed.signing_input, key, parsed.signature):
        raise ContextError("signature")


class ContextVerifier:
    """Verifies assertions for one MCP server (one issuer, one audience).

    ``jwks`` is the gateway's JWKS document (``{"keys": [...]}``). Fetching
    and refreshing it is left to the server, which knows its HTTP stack; when
    the keys cannot be fetched the server must refuse with ``signature``.
    """

    def __init__(
        self,
        *,
        issuer: str,
        audience: str,
        jwks: Mapping[str, Any],
        leeway_seconds: int = 10,
        replay_cache: ReplayCache | None = None,
    ) -> None:
        if not issuer or not audience:
            raise ValueError("issuer and audience are required")
        if not 0 <= leeway_seconds <= MAX_LIFETIME_SECONDS:
            raise ValueError("leeway_seconds must be between 0 and 60")
        self._issuer = issuer
        self._audience = audience
        self._jwks = jwks
        self._leeway = leeway_seconds
        self._replay: ReplayCache = replay_cache if replay_cache is not None else LruReplayCache()
        self._warned_unbound = False

    def verify(  # noqa: PLR0912 - one branch per numbered check
        self,
        header_value: str,
        *,
        bearer_token: str,
        bearer_sub: str,
        tool: str | None = None,
        now: float | None = None,
    ) -> AppContext:
        """Verify one assertion and return the app attribution.

        The ``jti`` is recorded only after every check passed, so a refused
        assertion can never burn the id of a genuine one.
        """
        if not header_value or not header_value.strip():
            raise ContextError("missing")
        current = time.time() if now is None else now
        parsed = _parse(header_value)
        _verify_signature(parsed, self._jwks)
        claims = parsed.claims
        if claims.get("iss") != self._issuer:
            raise ContextError("issuer")
        audience = claims.get("aud")
        if not isinstance(audience, str) or audience != self._audience:
            raise ContextError("audience")
        iat, nbf, exp = (float(claims[name]) for name in _TIME_CLAIMS)
        if current > exp + self._leeway or current + self._leeway < nbf:
            raise ContextError("expired")
        if exp <= iat or exp - iat > MAX_LIFETIME_SECONDS or current + self._leeway < iat:
            raise ContextError("lifetime")
        jti: str = claims["jti"]
        if self._replay.seen(jti, current):
            raise ContextError("replay")
        if not hmac.compare_digest(
            str(claims["ty_tok"]).encode("utf-8"), token_hash(bearer_token).encode("utf-8")
        ):
            raise ContextError("token_binding")
        subject = claims.get("sub")
        # Compared as UTF-8 bytes: ``compare_digest`` refuses ``str`` with
        # non-ASCII characters with a ``TypeError``, which a server would turn
        # into a 500 instead of a refusal (RT-15, third review round).
        if not isinstance(subject, str) or not hmac.compare_digest(
            subject.encode("utf-8"), bearer_sub.encode("utf-8")
        ):
            raise ContextError("subject")
        if tool is None and not self._warned_unbound:
            # Without ``tool`` the assertion is not bound to the called tool,
            # only its scope syntax is checked. Kept for compatibility; servers
            # should always pass the tool name.
            self._warned_unbound = True
            logger.warning("context assertion verified without a tool name; pass tool=")
        scope: str = claims["ty_scope"]
        match = _SCOPE.fullmatch(scope)
        if match is None or (tool is not None and match["tool"] != tool):
            raise ContextError("scope")
        self._replay.remember(jti, current)
        return AppContext(
            app_id=claims["ty_app"],
            release_id=claims["ty_ver"],
            tenant=claims["ty_tenant"],
            scope=scope,
            subject=subject,
            jti=jti,
        )
