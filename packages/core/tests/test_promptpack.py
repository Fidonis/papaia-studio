"""Prompt pack served from package data (S3)."""

from __future__ import annotations

from pathlib import Path

import pytest

from papaia_studio_core.promptpack import PROMPT_PACK_LOCALES, prompt_pack, rules_markdown

SOURCE = Path(__file__).resolve().parents[3] / "templates" / "prompt-pack"


@pytest.mark.parametrize("locale", PROMPT_PACK_LOCALES)
def test_packaged_copy_equals_source(locale: str) -> None:
    source = SOURCE / f"rules.{locale}.md"
    if not source.is_file():
        pytest.skip("templates/prompt-pack is not part of this checkout")
    assert rules_markdown(locale) == source.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("asked", "served"), [("de", "de"), ("de-AT", "de"), ("en", "en"), ("fr", "en"), (None, "en")]
)
def test_locale_fallback(asked: str | None, served: str) -> None:
    pack = prompt_pack(asked)
    assert pack["locale"] == served
    assert pack["markdown"].startswith("#")
    assert {lib["name"] for lib in pack["libraries"]} >= {"chart.js", "preact"}
    assert all(f["path"].startswith("vendor/") for lib in pack["libraries"] for f in lib["files"])
