"""Small, explicit cryptographic helpers.

* :class:`Sealer` encrypts short values with AES-256-GCM. The associated data
  binds a ciphertext to its tenant and purpose, so a ciphertext copied into
  another row or tenant fails to decrypt instead of revealing data there.
* :class:`AttributeSigner` signs qualification evidence (the "signed
  attribute store" of spec section 6.1): an HMAC over the canonical JSON of
  exactly the stored fields. A row edited directly in the database no longer
  verifies and is ignored, which turns a database write into a detectable
  event instead of a silent privilege escalation. The same key also mints
  :meth:`AttributeSigner.opaque_handle` values, domain-separated by a prefix
  that canonical JSON (always starting with ``{``) can never produce.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
from collections.abc import Mapping
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from papaia_studio_core.trail import canonical_json

__all__ = ["AttributeSigner", "DecryptionError", "Sealer", "sha256_hex"]

_NONCE_BYTES = 12
_HANDLE_BYTES = 16


class DecryptionError(ValueError):
    """Ciphertext could not be authenticated (wrong key, tenant or purpose)."""


def sha256_hex(data: bytes) -> str:
    """Lowercase hex SHA-256."""
    return hashlib.sha256(data).hexdigest()


class Sealer:
    """AES-256-GCM with a random 96-bit nonce per message."""

    __slots__ = ("_aead", "key_id")

    def __init__(self, key: bytes, key_id: str = "k1") -> None:
        if len(key) != 32:  # noqa: PLR2004 - AES-256
            raise ValueError("AES-256-GCM needs a 32-byte key")
        self._aead = AESGCM(key)
        self.key_id = key_id

    def __repr__(self) -> str:
        return f"Sealer(key_id={self.key_id!r})"

    def seal(self, plaintext: bytes, *, tenant: str, purpose: str) -> tuple[bytes, bytes]:
        """Encrypt; returns ``(nonce, ciphertext)``."""
        nonce = os.urandom(_NONCE_BYTES)
        aad = f"{purpose}|{tenant}|{self.key_id}".encode()
        return nonce, self._aead.encrypt(nonce, plaintext, aad)

    def open(self, nonce: bytes, ciphertext: bytes, *, tenant: str, purpose: str) -> bytes:
        """Decrypt or raise :class:`DecryptionError`."""
        aad = f"{purpose}|{tenant}|{self.key_id}".encode()
        try:
            return self._aead.decrypt(nonce, ciphertext, aad)
        except InvalidTag as exc:
            raise DecryptionError("ciphertext could not be authenticated") from exc


class AttributeSigner:
    """HMAC-SHA256 signatures over canonical JSON."""

    __slots__ = ("_key",)

    def __init__(self, key: bytes) -> None:
        if len(key) < 32:  # noqa: PLR2004 - minimum HMAC key length
            raise ValueError("signing key must be at least 32 bytes")
        self._key = key

    def __repr__(self) -> str:
        return "AttributeSigner()"

    def sign(self, fields: Mapping[str, Any]) -> str:
        """Signature of ``fields`` (hex)."""
        return hmac.new(self._key, canonical_json(dict(fields)), hashlib.sha256).hexdigest()

    def verify(self, fields: Mapping[str, Any], signature: str) -> bool:
        """Constant-time verification."""
        return hmac.compare_digest(self.sign(fields), signature)

    def opaque_handle(self, purpose: str, *parts: str) -> str:
        """An unguessable, non-reversible reference bound to ``purpose`` and ``parts``.

        Used where the console must point at a person without learning who it
        is (ADR-0060): the server recomputes the handle for each candidate and
        compares, so the handle is meaningless outside the binding it was
        minted for (another app, another requester, another purpose).
        """
        message = "\x1f".join(("handle", purpose, *parts)).encode("utf-8")
        digest = hmac.new(self._key, message, hashlib.sha256).digest()[:_HANDLE_BYTES]
        return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")
