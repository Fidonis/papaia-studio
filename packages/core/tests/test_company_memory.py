"""``company_memory`` of an ``llm`` permission (ADR-0102)."""

from __future__ import annotations

from typing import Any

import pytest

from papaia_studio_core.catalog import CatalogView
from papaia_studio_core.diff import ChangeKind, ReleaseSnapshot, capability_diff
from papaia_studio_core.manifest import LlmPermission, ManifestError
from papaia_studio_core.risk import RiskTier

LLM = {"kind": "llm", "models": ["default"]}
MEMORY = {**LLM, "company_memory": True}


def test_it_is_off_unless_the_manifest_says_so(make_manifest: Any) -> None:
    (plain,) = make_manifest([LLM]).permissions_of(LlmPermission)
    (asks,) = make_manifest([MEMORY]).permissions_of(LlmPermission)
    assert (plain.company_memory, asks.company_memory) == (False, True)


@pytest.mark.parametrize(
    ("channel", "target"),
    [("mail", "customers"), ("workflow", "n8n:order"), ("web_search", "search"), ("flow", "f")],
)
def test_an_app_that_passes_data_on_cannot_have_it(
    make_manifest: Any, channel: str, target: str
) -> None:
    egress = {"kind": "egress", "channel": channel, "targets": [target]}
    make_manifest([LLM, egress])
    with pytest.raises(ManifestError, match="company_memory is not possible"):
        make_manifest([MEMORY, egress])


def test_switching_it_on_needs_a_review(make_manifest: Any, catalog: CatalogView) -> None:
    old, new = (ReleaseSnapshot(manifest=make_manifest([p])) for p in (LLM, MEMORY))
    (on,) = capability_diff(old, new, catalog=catalog).changes
    assert (on.kind, on.tier, on.after) == (ChangeKind.LLM_COMPANY_MEMORY, RiskTier.T, "true")
    (off,) = capability_diff(new, old, catalog=catalog).changes
    assert off.tier is RiskTier.G


def test_a_further_model_needs_a_review_of_its_own(
    make_manifest: Any, catalog: CatalogView
) -> None:
    other = {"kind": "llm", "models": ["other"]}
    old, new = (
        ReleaseSnapshot(manifest=make_manifest([MEMORY, p]))
        for p in (other, {**other, "company_memory": True})
    )
    (on,) = capability_diff(old, new, catalog=catalog).changes
    assert (on.kind, on.subject, on.tier) == (ChangeKind.LLM_COMPANY_MEMORY, "other", RiskTier.T)
