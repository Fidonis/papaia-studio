"""The shared test vectors and the behaviour around them (replay, key handling)."""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from jwt.algorithms import ECAlgorithm

from papaia_studio_context_verifier import (
    ContextError,
    ContextVerifier,
    LruReplayCache,
    token_hash,
)

VECTORS: dict[str, Any] = json.loads(
    (Path(__file__).resolve().parents[1] / "vectors" / "v1.json").read_text(encoding="utf-8")
)
CASES: list[dict[str, Any]] = VECTORS["cases"]
VALID = CASES[0]


def _verifier(**kwargs: Any) -> ContextVerifier:
    return ContextVerifier(
        issuer=VECTORS["issuer"],
        audience=VECTORS["audience"],
        jwks=kwargs.pop("jwks", VECTORS["jwks"]),
        leeway_seconds=VECTORS["leeway_seconds"],
        **kwargs,
    )


def _verify(verifier: ContextVerifier, case: dict[str, Any]) -> Any:
    return verifier.verify(
        case["header_value"],
        bearer_token=case["bearer_token"],
        bearer_sub=case["bearer_sub"],
        tool=case.get("tool"),
        now=VECTORS["now"],
    )


def test_vector_file_shape() -> None:
    assert VECTORS["version"] == 1
    assert VECTORS["max_lifetime_seconds"] == 60
    assert len(CASES) >= 30
    for key in VECTORS["jwks"]["keys"]:
        assert "d" not in key  # only the public half is published
    codes = {case["expect"] for case in CASES}
    assert codes >= {
        "ok", "missing", "malformed", "signature", "issuer", "audience", "expired",
        "lifetime", "token_binding", "subject", "scope",
    }  # fmt: skip


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_vector(case: dict[str, Any]) -> None:
    verifier = _verifier()
    if case["expect"] == "ok":
        context = _verify(verifier, case)
        expected = case.get("app")
        if expected is not None:
            assert {
                "app_id": context.app_id,
                "release_id": context.release_id,
                "tenant": context.tenant,
                "scope": context.scope,
                "subject": context.subject,
                "jti": context.jti,
            } == expected
    else:
        with pytest.raises(ContextError) as info:
            _verify(verifier, case)
        assert info.value.code == case["expect"]


def test_replay_is_refused_and_only_after_success() -> None:
    verifier = _verifier()
    _verify(verifier, VALID)
    with pytest.raises(ContextError) as info:
        _verify(verifier, VALID)
    assert info.value.code == "replay"


def test_refused_assertion_does_not_burn_the_jti() -> None:
    verifier = _verifier()
    wrong_tool = {**VALID, "tool": "delete_document"}
    with pytest.raises(ContextError):
        _verify(verifier, wrong_tool)
    assert _verify(verifier, VALID).jti


def test_replay_cache_expiry_and_bound() -> None:
    cache = LruReplayCache(ttl_seconds=120, max_entries=2)
    cache.remember("a", 0)
    assert cache.seen("a", 119)
    assert not cache.seen("a", 121)
    cache.remember("b", 200)
    cache.remember("c", 200)
    cache.remember("d", 200)
    assert len(cache) == 2 and not cache.seen("b", 200)
    with pytest.raises(ValueError):
        LruReplayCache(ttl_seconds=0)


def test_token_hash_matches_the_vectors() -> None:
    claims = json.loads(base64.urlsafe_b64decode(VALID["header_value"].split(".")[1] + "=="))
    assert claims["ty_tok"] == token_hash(VALID["bearer_token"])


def test_unreachable_or_odd_key_sets_fail_as_signature() -> None:
    for jwks in ({}, {"keys": "x"}, {"keys": [{"kid": "vectors-key-1", "kty": "RSA"}]}):
        with pytest.raises(ContextError) as info:
            _verify(_verifier(jwks=jwks), VALID)
        assert info.value.code == "signature"


def test_private_key_in_jwks_is_refused() -> None:
    private = ec.generate_private_key(ec.SECP256R1())
    jwk = json.loads(ECAlgorithm.to_jwk(private))
    jwk["kid"] = "vectors-key-1"
    with pytest.raises(ContextError) as info:
        _verify(_verifier(jwks={"keys": [jwk]}), VALID)
    assert info.value.code == "signature"


@pytest.mark.parametrize(
    "kwargs",
    [{"issuer": ""}, {"audience": ""}, {"leeway_seconds": -1}, {"leeway_seconds": 61}],
)
def test_constructor_validation(kwargs: dict[str, Any]) -> None:
    params: dict[str, Any] = {
        "issuer": "https://i",
        "audience": "a",
        "jwks": {"keys": []},
        **kwargs,
    }
    with pytest.raises(ValueError):
        ContextVerifier(**params)


def test_whitespace_only_header_is_missing() -> None:
    with pytest.raises(ContextError) as info:
        _verifier().verify("  ", bearer_token="t", bearer_sub="s")
    assert info.value.code == "missing"


def test_non_ascii_subjects_are_refused_not_raised() -> None:
    """RT-15: ``compare_digest`` on non-ASCII ``str`` raises TypeError; bytes do not."""
    case = {**VALID, "bearer_sub": "müller"}
    with pytest.raises(ContextError) as info:
        _verify(_verifier(), case)
    assert info.value.code == "subject"


def test_verifying_without_a_tool_warns_once(caplog: pytest.LogCaptureFixture) -> None:
    """RT-15: an assertion checked without ``tool`` is not bound to the called tool."""
    verifier = _verifier()
    with caplog.at_level("WARNING", logger="papaia_studio_context_verifier"):
        _verify(verifier, {**VALID, "tool": None})
    assert [r.message for r in caplog.records] == [
        "context assertion verified without a tool name; pass tool="
    ]
