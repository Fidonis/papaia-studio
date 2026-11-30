"""Symmetric cryptography helpers: AES-256-GCM sealing and opaque tokens.

The gateway encrypts two kinds of data with the session key
(``PAPAIA_STUDIO_SESSION_ENCRYPTION_KEY``):

* IdP tokens stored in the session table (spec section 4, "encrypted at rest");
* the short-lived login state cookie (PKCE verifier, nonce, state).

Every sealed value is bound to a *purpose* string through the AES-GCM
associated data. A value sealed for one purpose (for example a login cookie)
can therefore never be replayed as another (for example a stored token blob),
even though both use the same key.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

__all__ = [
    "CryptoError",
    "SealedBox",
    "b64url_decode",
    "b64url_encode",
    "constant_time_equals",
    "new_token",
    "token_digest",
]

_NONCE_BYTES = 12
_VERSION = b"\x01"
KEY_BYTES = 32


class CryptoError(ValueError):
    """Raised when sealed data cannot be opened (tampered, wrong key or purpose)."""


_B64URL = re.compile(r"[A-Za-z0-9_-]*")


def b64url_encode(data: bytes) -> str:
    """Unpadded base64url (RFC 4648 section 5)."""
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def b64url_decode(text: str) -> bytes:
    """Decode unpadded base64url; raise :class:`CryptoError` on malformed input."""
    # The stdlib decoder silently drops characters outside the alphabet;
    # tampered cookies must fail instead of decoding to something shorter.
    if not _B64URL.fullmatch(text):
        raise CryptoError("malformed base64url")
    try:
        return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except (ValueError, TypeError) as exc:
        raise CryptoError("malformed base64url") from exc


def new_token(nbytes: int = 32) -> str:
    """A fresh random opaque token (session ids, CSRF tokens, PKCE verifiers)."""
    return secrets.token_urlsafe(nbytes)


def token_digest(token: str) -> bytes:
    """SHA-256 of an opaque token.

    Session ids and CSRF tokens are stored only as digests: a copy of the
    session table (backup, replica, SQL injection elsewhere) then yields no
    usable cookie.
    """
    return hashlib.sha256(token.encode("utf-8")).digest()


def constant_time_equals(left: str, right: str) -> bool:
    """Timing-safe string comparison."""
    return hmac.compare_digest(left.encode("utf-8"), right.encode("utf-8"))


class SealedBox:
    """AES-256-GCM with a random 96-bit nonce and a purpose bound as AAD.

    Format: ``version (1 byte) || nonce (12 bytes) || ciphertext+tag``. The
    version byte allows a future algorithm change without ambiguity.
    """

    __slots__ = ("_aead",)

    def __init__(self, key: bytes) -> None:
        if len(key) != KEY_BYTES:
            raise ValueError("AES-256-GCM needs a 32-byte key")
        self._aead = AESGCM(key)

    def __repr__(self) -> str:  # never print key material
        return "SealedBox(<key>)"

    def seal(self, plaintext: bytes, *, purpose: str) -> bytes:
        """Encrypt and authenticate ``plaintext`` for ``purpose``."""
        nonce = os.urandom(_NONCE_BYTES)
        aad = _VERSION + purpose.encode("utf-8")
        return _VERSION + nonce + self._aead.encrypt(nonce, plaintext, aad)

    def open(self, sealed: bytes, *, purpose: str) -> bytes:
        """Decrypt ``sealed``; raise :class:`CryptoError` if it was not sealed for ``purpose``."""
        if len(sealed) < 1 + _NONCE_BYTES + 16 or sealed[:1] != _VERSION:
            raise CryptoError("sealed data has an unknown format")
        nonce = sealed[1 : 1 + _NONCE_BYTES]
        aad = _VERSION + purpose.encode("utf-8")
        try:
            return self._aead.decrypt(nonce, sealed[1 + _NONCE_BYTES :], aad)
        except InvalidTag as exc:
            raise CryptoError("sealed data failed authentication") from exc

    def seal_json(self, value: Any, *, purpose: str) -> str:
        """Seal a JSON value into a base64url string (for cookies)."""
        payload = json.dumps(value, separators=(",", ":"), sort_keys=True).encode("utf-8")
        return b64url_encode(self.seal(payload, purpose=purpose))

    def open_json(self, text: str, *, purpose: str) -> Any:
        """Inverse of :meth:`seal_json`."""
        raw = self.open(b64url_decode(text), purpose=purpose)
        try:
            return json.loads(raw)
        except ValueError as exc:  # pragma: no cover - only reachable with a forged key
            raise CryptoError("sealed payload is not JSON") from exc
