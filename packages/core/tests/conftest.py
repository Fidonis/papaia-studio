"""Shared fixtures: manifests, catalog, principals and a fixed clock."""

from __future__ import annotations

import copy
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

import pytest

from papaia_studio_core.catalog import (
    AuthMode,
    CatalogView,
    ConnectorEntry,
    LlmLocation,
    LlmModelEntry,
    ToolEntry,
    ViewEntry,
)
from papaia_studio_core.classes import DataClass
from papaia_studio_core.manifest import Access, Manifest, manifest_from_mapping
from papaia_studio_core.presets import Preset, load_preset
from papaia_studio_core.principal import AccountType, Principal
from papaia_studio_core.qualification import Evidence, EvidenceSource, QualificationLevel

NOW = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)

BASE_MANIFEST: dict[str, Any] = {
    "apiVersion": "papaia-studio/v1",
    "kind": "App",
    "metadata": {
        "slug": "purchase-requests",
        "name": "Purchase requests",
        "team": "purchasing",
        "purpose": "Internal purchase approvals",
    },
    "spec": {"visibility": {"reach": "private"}, "permissions": []},
}


class ManifestFactory(Protocol):
    def __call__(
        self,
        permissions: list[dict[str, Any]] | None = None,
        *,
        reach: str = "private",
        metadata: dict[str, Any] | None = None,
        spec: dict[str, Any] | None = None,
    ) -> Manifest: ...


def build_manifest(
    permissions: list[dict[str, Any]] | None = None,
    *,
    reach: str = "private",
    metadata: dict[str, Any] | None = None,
    spec: dict[str, Any] | None = None,
) -> Manifest:
    data = copy.deepcopy(BASE_MANIFEST)
    data["spec"]["permissions"] = permissions or []
    data["spec"]["visibility"] = {"reach": reach}
    data["metadata"].update(metadata or {})
    data["spec"].update(spec or {})
    return manifest_from_mapping(data)


@pytest.fixture
def make_manifest() -> ManifestFactory:
    return build_manifest


@pytest.fixture
def now() -> datetime:
    return NOW


def evidence(
    level: QualificationLevel,
    *,
    source: EvidenceSource = EvidenceSource.LMS,
    months_valid: int | None = 24,
    achieved: datetime | None = None,
) -> Evidence:
    achieved_at = achieved or NOW - timedelta(days=30)
    valid_until = None if months_valid is None else achieved_at + timedelta(days=30 * months_valid)
    return Evidence(level=level, source=source, achieved_at=achieved_at, valid_until=valid_until)


class PrincipalFactory(Protocol):
    def __call__(
        self,
        sub: str = "u-alice",
        *,
        level: QualificationLevel | None = None,
        groups: frozenset[str] = frozenset(),
        attributes: dict[str, str] | None = None,
        person_id: str | None = None,
        account_type: AccountType = AccountType.PERSONAL,
        tenant: str = "acme",
    ) -> Principal: ...


def build_principal(
    sub: str = "u-alice",
    *,
    level: QualificationLevel | None = None,
    groups: frozenset[str] = frozenset(),
    attributes: dict[str, str] | None = None,
    person_id: str | None = None,
    account_type: AccountType = AccountType.PERSONAL,
    tenant: str = "acme",
) -> Principal:
    quals = (evidence(level),) if level is not None else ()
    return Principal(
        sub=sub,
        tenant=tenant,
        groups=groups,
        qualifications=quals,
        attributes=attributes or {},
        person_id=person_id,
        account_type=account_type,
    )


@pytest.fixture
def make_principal() -> PrincipalFactory:
    return build_principal


@pytest.fixture
def evidence_factory() -> Callable[..., Evidence]:
    return evidence


def build_catalog() -> CatalogView:
    """A catalog covering every data class and auth mode used in the tests."""
    docs = ConnectorEntry.of(
        "paperless",
        [
            ToolEntry("search_documents", DataClass.INTERNAL),
            ToolEntry("get_document", DataClass.INTERNAL),
            ToolEntry("tag_document", DataClass.INTERNAL, Access.WRITE),
            ToolEntry("delete_document", DataClass.INTERNAL, Access.DELETE),
        ],
    )
    crm = ConnectorEntry.of(
        "crm",
        [
            ToolEntry("contacts", DataClass.PARTNER_CONTACT),
            ToolEntry("customers", DataClass.PERSONAL, required_groups=frozenset({"sales"})),
            ToolEntry("update_customer", DataClass.PERSONAL, Access.WRITE, frozenset({"sales"})),
            ToolEntry("contracts", DataClass.CONFIDENTIAL, required_groups=frozenset({"legal"})),
        ],
    )
    hr = ConnectorEntry.of(
        "hr",
        [
            ToolEntry("employees", DataClass.EMPLOYEE, required_groups=frozenset({"hr"})),
            ToolEntry("health", DataClass.SPECIAL, required_groups=frozenset({"hr"})),
        ],
    )
    legal = ConnectorEntry.of(
        "casefiles",
        [ToolEntry("cases", DataClass.PROFESSIONAL_SECRET, required_groups=frozenset({"legal"}))],
    )
    legacy = ConnectorEntry.of(
        "legacy",
        [
            ToolEntry("orders", DataClass.INTERNAL),
            ToolEntry("customers", DataClass.PERSONAL),
        ],
        auth_mode=AuthMode.LEGACY_PASSTHROUGH,
    )
    views = [
        ViewEntry("open-orders", DataClass.INTERNAL),
        ViewEntry("absence-stats", DataClass.EMPLOYEE, aggregating=True, k_min=10),
        ViewEntry("salary-list", DataClass.EMPLOYEE, aggregating=False),
        ViewEntry("board-minutes", DataClass.CONFIDENTIAL, required_groups=frozenset({"board"})),
    ]
    models = [
        LlmModelEntry("default", LlmLocation.EU, DataClass.CONFIDENTIAL),
        LlmModelEntry("local", LlmLocation.LOCAL, DataClass.PROFESSIONAL_SECRET),
        LlmModelEntry("frontier", LlmLocation.THIRD_COUNTRY, DataClass.INTERNAL),
        LlmModelEntry(
            "restricted", LlmLocation.LOCAL, DataClass.PROFESSIONAL_SECRET, frozenset({"lab"})
        ),
    ]
    return CatalogView.of([docs, crm, hr, legal, legacy], views, models)


@pytest.fixture
def catalog() -> CatalogView:
    return build_catalog()


@pytest.fixture
def preset() -> Preset:
    return load_preset("midsize")
