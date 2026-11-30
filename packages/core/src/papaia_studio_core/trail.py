"""Governance trail hash chaining (spec section 7).

``hash = sha256(prev_hash || canonical_json(event))`` per tenant, where
``prev_hash`` is the raw 32-byte digest of the previous event (all zero bytes
for the first event) and the resulting hash is stored as lowercase hex.

Canonical JSON (a strict subset of RFC 8785 that needs no number
serialisation rules): UTF-8, object keys sorted by code point, no
insignificant whitespace, no ASCII escaping of non-ASCII characters. Floats
are rejected rather than formatted, because different runtimes print floats
differently and a hash chain must be reproducible everywhere; use integers or
decimal strings. Timezone-aware datetimes are accepted and normalised to UTC
RFC 3339 strings with microseconds and a ``Z`` suffix.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

__all__ = [
    "GENESIS_HASH",
    "CanonicalJsonError",
    "ChainVerification",
    "ChainedEvent",
    "canonical_json",
    "chain_events",
    "compute_event_hash",
    "verify_chain",
]

GENESIS_HASH = "0" * 64
_HASH_HEX_LENGTH = 64
_MAX_DEPTH = 64


class CanonicalJsonError(ValueError):
    """Raised for values that have no canonical JSON form."""


def _normalise(value: Any, depth: int = 0) -> Any:
    if depth > _MAX_DEPTH:
        raise CanonicalJsonError("structure nested too deeply")
    if value is None or isinstance(value, bool | str):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if math.isfinite(value):
            raise CanonicalJsonError("floats are not allowed; use integers or decimal strings")
        raise CanonicalJsonError("non-finite numbers are not allowed")
    if isinstance(value, datetime):
        if value.tzinfo is None:
            raise CanonicalJsonError("datetimes must be timezone aware")
        return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    if isinstance(value, Mapping):
        result: dict[str, Any] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise CanonicalJsonError("object keys must be strings")
            result[key] = _normalise(item, depth + 1)
        return result
    if isinstance(value, list | tuple):
        return [_normalise(item, depth + 1) for item in value]
    raise CanonicalJsonError(f"unsupported type {type(value).__name__}")


def canonical_json(value: Any) -> bytes:
    """Canonical UTF-8 JSON bytes of ``value``."""
    normalised = _normalise(value)
    return json.dumps(
        normalised, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode("utf-8")


def _hash_bytes(prev_hash: str) -> bytes:
    if len(prev_hash) != _HASH_HEX_LENGTH:
        raise ValueError("previous hash must be 64 lowercase hex characters")
    try:
        raw = bytes.fromhex(prev_hash)
    except ValueError as exc:
        raise ValueError("previous hash must be 64 lowercase hex characters") from exc
    if raw.hex() != prev_hash:
        raise ValueError("previous hash must be 64 lowercase hex characters")
    return raw


def compute_event_hash(prev_hash: str | None, event: Mapping[str, Any]) -> str:
    """Hash of ``event`` chained to ``prev_hash`` (``None`` = genesis)."""
    previous = _hash_bytes(prev_hash if prev_hash is not None else GENESIS_HASH)
    return hashlib.sha256(previous + canonical_json(event)).hexdigest()


@dataclass(frozen=True, slots=True)
class ChainedEvent:
    """An event as stored: the event body and its chained hash."""

    event: Mapping[str, Any]
    hash: str


def chain_events(
    events: Iterable[Mapping[str, Any]], prev_hash: str | None = None
) -> list[ChainedEvent]:
    """Chain a sequence of events, starting after ``prev_hash``."""
    result: list[ChainedEvent] = []
    current = prev_hash
    for event in events:
        current = compute_event_hash(current, event)
        result.append(ChainedEvent(event, current))
    return result


@dataclass(frozen=True, slots=True)
class ChainVerification:
    """Result of :func:`verify_chain`. ``first_invalid`` is a 0-based index."""

    ok: bool
    first_invalid: int | None = None
    last_hash: str | None = None


def verify_chain(events: Iterable[ChainedEvent], prev_hash: str | None = None) -> ChainVerification:
    """Recompute the chain and report the first event whose hash does not match.

    ``prev_hash`` lets a verifier start from a trusted anchor (e.g. the daily
    anchor exported to the SIEM) instead of the genesis.
    """
    current = prev_hash
    for index, item in enumerate(events):
        try:
            expected = compute_event_hash(current, item.event)
        except (CanonicalJsonError, ValueError):
            return ChainVerification(ok=False, first_invalid=index, last_hash=current)
        if not hmac.compare_digest(expected, item.hash):
            return ChainVerification(ok=False, first_invalid=index, last_hash=current)
        current = item.hash
    return ChainVerification(ok=True, last_hash=current)
