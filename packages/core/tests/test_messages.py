"""Message catalog completeness and safety."""

from __future__ import annotations

import re

import pytest

from papaia_studio_core.checks.findings import CheckCode
from papaia_studio_core.decision import ReasonCode
from papaia_studio_core.messages import (
    CONFIG_MESSAGE_KEYS,
    FIX_CODES,
    MESSAGES,
    PRESET_FLOOR_FIELDS,
    PRESET_HELP_FIELDS,
    REVIEW_MESSAGE_KEYS,
    SUPPORTED_LOCALES,
    message,
    message_keys,
)
from papaia_studio_core.presets import FLOOR_FIELDS, field_metadata


def test_every_reason_code_and_check_code_has_a_message() -> None:
    expected = (
        {r.message_key for r in ReasonCode}
        | {c.message_key for c in CheckCode}
        | set(CONFIG_MESSAGE_KEYS)
        | set(REVIEW_MESSAGE_KEYS)
        | {f"preset.floor.{f}" for f in PRESET_FLOOR_FIELDS}
        | {f"preset.help.{f}" for f in PRESET_HELP_FIELDS}
        | {"preset.invalid"}
        | {f"builder_clients.{state}" for state in ("off", "client_off", "unknown")}
        | {f"fix.{c.value}.{part}" for c in FIX_CODES for part in ("title", "explain")}
    )
    assert message_keys() == expected


def test_every_floor_and_editor_field_has_its_message() -> None:
    assert set(FLOOR_FIELDS) == PRESET_FLOOR_FIELDS
    for meta in field_metadata():
        assert meta.help_key in MESSAGES
        assert meta.floor_key is None or meta.floor_key in MESSAGES


def test_new_check_codes_of_release_02_have_a_fix_hint() -> None:
    """Contract section 2.4: each new code has messages and a fix hint id."""
    new_codes = {
        CheckCode.JS_INNER_HTML,
        CheckCode.IMPORT_MANIFEST_GENERATED,
        CheckCode.IMPORT_SINGLE_HTML,
        CheckCode.DEPENDENCY_VETTED_LIBRARY,
        CheckCode.DEPENDENCY_VETTED_HASH_MISMATCH,
        CheckCode.RISK_TIER_BLOCKED,
        CheckCode.MANIFEST_OFFLINE_CLASS_TOO_HIGH,
        CheckCode.MANIFEST_MEDIA_CLASS_MISSING,
    }
    assert new_codes <= FIX_CODES


def test_collections_refusal_message_matches_the_contract() -> None:
    assert message("connector.collections_removed", "en").startswith(
        "`collections` is no longer supported: it never restricted anything."
    )
    assert "nie etwas eingeschränkt" in message("connector.collections_removed", "de")


@pytest.mark.parametrize("key", sorted(MESSAGES))
def test_every_message_exists_in_every_locale(key: str) -> None:
    entry = MESSAGES[key]
    assert set(entry) == set(SUPPORTED_LOCALES)
    for text in entry.values():
        assert text.strip() == text and len(text) > 5
        # No placeholders: messages must never interpolate resource names.
        assert not re.search(r"[{}%]|\$\{", text)


def test_policy_messages_do_not_name_resources() -> None:
    forbidden = ["paperless", "connector", "tool:", "view:", "scope"]
    for code in ReasonCode:
        for text in MESSAGES[code.message_key].values():
            assert not any(word in text.lower() for word in forbidden)


@pytest.mark.parametrize(
    ("locale", "expected"),
    [
        ("de", "de"),
        ("de-DE", "de"),
        ("de_AT", "de"),
        ("en-GB", "en"),
        ("fr", "en"),
        (None, "en"),
        ("", "en"),
    ],
)
def test_locale_resolution(locale: str | None, expected: str) -> None:
    assert message("policy.killed", locale) == MESSAGES["policy.killed"][expected]


def test_unknown_key_never_leaks_the_key() -> None:
    assert "internal.secret_key" not in message("internal.secret_key", "en")
    assert message("nope", "de").startswith("Die Anfrage")
