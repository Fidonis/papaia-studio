"""Connectors from the platform services catalogue reach the policy engine (ADR-0070)."""

from __future__ import annotations

from gateway_testkit import bundle_doc

from papaia_studio_gateway.controlplane import PolicyBundle


def test_origin_and_missing_source_reach_the_catalog() -> None:
    doc = bundle_doc()
    doc["connectors"][0]["origin"] = "platform:paperless/paperless.docs@2.1.0"
    doc["connectors"][0]["source_missing"] = True
    catalog = PolicyBundle.model_validate(doc).catalog()
    entry = catalog.connectors[doc["connectors"][0]["id"]]
    assert entry.origin == "platform:paperless/paperless.docs@2.1.0"
    assert entry.source_missing is True


def test_connectors_without_origin_are_unchanged() -> None:
    doc = bundle_doc()
    entry = PolicyBundle.model_validate(doc).catalog().connectors[doc["connectors"][0]["id"]]
    assert entry.origin is None and entry.source_missing is False
