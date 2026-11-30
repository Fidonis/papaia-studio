"""Governance trail hash chain and pseudonymisation."""

from __future__ import annotations

import hashlib
import hmac
from datetime import datetime, timedelta, timezone

import pytest

from papaia_studio_core.pseudonym import MIN_KEY_BYTES, Pseudonymizer, argument_hash, pseudonymize
from papaia_studio_core.trail import (
    GENESIS_HASH,
    CanonicalJsonError,
    ChainedEvent,
    canonical_json,
    chain_events,
    compute_event_hash,
    verify_chain,
)

KEY = b"k" * MIN_KEY_BYTES


def test_canonical_json_is_stable() -> None:
    a = canonical_json({"b": 1, "a": ["x", {"d": None, "c": True}], "ü": "ä"})
    b = canonical_json({"ü": "ä", "a": ["x", {"c": True, "d": None}], "b": 1})
    assert a == b == '{"a":["x",{"c":true,"d":null}],"b":1,"ü":"ä"}'.encode()


def test_canonical_json_datetimes_are_utc() -> None:
    cet = timezone(timedelta(hours=1))
    assert (
        canonical_json({"t": datetime(2026, 1, 1, 13, 0, tzinfo=cet)})
        == b'{"t":"2026-01-01T12:00:00.000000Z"}'
    )
    assert canonical_json((1, 2)) == b"[1,2]"


@pytest.mark.parametrize(
    "value",
    [
        {"x": 1.5},
        {"x": float("nan")},
        {"x": float("inf")},
        {1: "a"},
        {"x": b"bytes"},
        {"x": {1, 2}},
        {"x": datetime(2026, 1, 1)},  # noqa: DTZ001
    ],
)
def test_canonical_json_rejects_ambiguous_values(value: object) -> None:
    with pytest.raises(CanonicalJsonError):
        canonical_json(value)


def test_canonical_json_depth_limit() -> None:
    nested: object = "x"
    for _ in range(70):
        nested = [nested]
    with pytest.raises(CanonicalJsonError, match="deeply"):
        canonical_json(nested)


def test_hash_definition_matches_spec() -> None:
    event = {"type": "publish", "app": "a1"}
    expected = hashlib.sha256(bytes(32) + canonical_json(event)).hexdigest()
    assert compute_event_hash(None, event) == expected
    assert compute_event_hash(GENESIS_HASH, event) == expected
    nxt = compute_event_hash(expected, {"type": "kill"})
    assert (
        nxt
        == hashlib.sha256(bytes.fromhex(expected) + canonical_json({"type": "kill"})).hexdigest()
    )


@pytest.mark.parametrize("bad", ["abc", "G" * 64, "A" * 64])
def test_previous_hash_format(bad: str) -> None:
    with pytest.raises(ValueError, match="previous hash"):
        compute_event_hash(bad, {})


def test_chain_and_verify() -> None:
    events = [{"seq": i, "type": "update"} for i in range(5)]
    chain = chain_events(events)
    result = verify_chain(chain)
    assert result.ok and result.first_invalid is None and result.last_hash == chain[-1].hash
    # Continue from an anchor.
    tail = chain_events([{"seq": 5}], prev_hash=chain[-1].hash)
    assert verify_chain(tail, prev_hash=chain[-1].hash).ok
    assert not verify_chain(tail).ok


def test_tampering_is_located() -> None:
    chain = chain_events([{"seq": i} for i in range(4)])
    modified = list(chain)
    modified[2] = ChainedEvent({"seq": 99}, chain[2].hash)
    assert verify_chain(modified).first_invalid == 2
    removed = [chain[0], chain[2], chain[3]]
    assert verify_chain(removed).first_invalid == 1
    reordered = [chain[1], chain[0]]
    assert verify_chain(reordered).first_invalid == 0
    poisoned = [chain[0], ChainedEvent({"x": 1.5}, chain[1].hash)]
    assert verify_chain(poisoned).first_invalid == 1


def test_pseudonym_matches_spec_and_is_keyed() -> None:
    expected = hmac.new(KEY, b"acme|user-1", hashlib.sha256).hexdigest()
    assert pseudonymize(KEY, "acme", "user-1") == expected
    assert pseudonymize(b"j" * MIN_KEY_BYTES, "acme", "user-1") != expected
    assert pseudonymize(KEY, "other", "user-1") != expected
    # Tenants cannot contain '|', so "a" + "b|c" has exactly one encoding.
    assert pseudonymize(KEY, "a", "b|c") == hmac.new(KEY, b"a|b|c", hashlib.sha256).hexdigest()


@pytest.mark.parametrize(
    ("key", "tenant", "sub"),
    [(b"short", "acme", "u"), (KEY, "", "u"), (KEY, "a|b", "u"), (KEY, "acme", "")],
)
def test_pseudonym_input_validation(key: bytes, tenant: str, sub: str) -> None:
    with pytest.raises(ValueError):
        pseudonymize(key, tenant, sub)


def test_argument_hash_and_pseudonymizer() -> None:
    assert argument_hash(KEY, {"b": 1, "a": 2}) == argument_hash(KEY, {"a": 2, "b": 1})
    assert argument_hash(KEY, {"a": 1}) != argument_hash(KEY, {"a": 2})
    p = Pseudonymizer(KEY, "k1")
    assert p.pseudonym("acme", "u") == pseudonymize(KEY, "acme", "u")
    assert p.argument_hash({"a": 1}) == argument_hash(KEY, {"a": 1})
    assert "kkk" not in repr(p) and "k1" in repr(p)
    with pytest.raises(ValueError):
        Pseudonymizer(KEY, "")
    with pytest.raises(ValueError):
        Pseudonymizer(b"x", "k1")
