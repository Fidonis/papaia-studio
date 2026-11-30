"""Keyed pseudonymisation for access logs (spec section 7).

``pseudonym = HMAC-SHA256(k_pseudo, tenant || "|" || sub)``, hex encoded.

A keyed hash (not a plain hash) is required: subject identifiers have little
entropy and a plain hash could be reversed by hashing a staff directory. The
key lives outside the log store; destroying it makes the pseudonyms
unlinkable (crypto-shredding). Tenant ids may not contain ``|`` so the input
encoding is unambiguous.

:func:`argument_hash` provides the keyed "argument hash" the access log keeps
instead of call arguments, for the same reason: arguments such as an
employee number are guessable.
"""

from __future__ import annotations

import hashlib
import hmac
from collections.abc import Mapping
from typing import Any

from papaia_studio_core.trail import canonical_json

__all__ = ["MIN_KEY_BYTES", "Pseudonymizer", "argument_hash", "pseudonymize"]

MIN_KEY_BYTES = 32


def _check_key(key: bytes) -> None:
    if len(key) < MIN_KEY_BYTES:
        raise ValueError(f"pseudonymisation key must be at least {MIN_KEY_BYTES} bytes")


def pseudonymize(key: bytes, tenant: str, sub: str) -> str:
    """Pseudonym of ``sub`` in ``tenant`` (64 lowercase hex characters)."""
    _check_key(key)
    if not tenant or "|" in tenant:
        raise ValueError("tenant must be non-empty and must not contain '|'")
    if not sub:
        raise ValueError("sub must be non-empty")
    message = f"{tenant}|{sub}".encode()
    return hmac.new(key, message, hashlib.sha256).hexdigest()


def argument_hash(key: bytes, arguments: Mapping[str, Any]) -> str:
    """Keyed hash of call arguments (canonical JSON), for correlation only."""
    _check_key(key)
    return hmac.new(key, b"args|" + canonical_json(arguments), hashlib.sha256).hexdigest()


class Pseudonymizer:
    """Pseudonymiser bound to one key with an identifier for key rotation.

    The key id is not part of the pseudonym (that would change every value on
    rotation); it is exposed so that log records can store which key was used.
    """

    __slots__ = ("_key", "key_id")

    def __init__(self, key: bytes, key_id: str) -> None:
        _check_key(key)
        if not key_id:
            raise ValueError("key_id must be non-empty")
        self._key = key
        self.key_id = key_id

    def __repr__(self) -> str:  # never print key material
        return f"Pseudonymizer(key_id={self.key_id!r})"

    def pseudonym(self, tenant: str, sub: str) -> str:
        """Pseudonym of ``sub`` in ``tenant``."""
        return pseudonymize(self._key, tenant, sub)

    def argument_hash(self, arguments: Mapping[str, Any]) -> str:
        """Keyed argument hash."""
        return argument_hash(self._key, arguments)
