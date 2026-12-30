"""The app catalog that ships with Studio (ADR-0116): pinned, honest and passing the checks.

``templates/scripts/app_catalog.py`` writes the catalog and ``check_templates.py``
fails when it is outdated; these tests check what the control plane relies on
when a person takes an app over.
"""

from __future__ import annotations

import io
import zipfile

import pytest
import yaml

from papaia_studio_core.app_catalog import (
    BUILTIN_CATALOG_ID,
    AppEntry,
    builtin_bundle,
    builtin_index,
    requirements_of,
    verify_bundle,
)
from papaia_studio_core.catalog import CatalogView, ConnectorEntry, ToolEntry
from papaia_studio_core.checks import Bundle, CheckConfig, run_checks
from papaia_studio_core.classes import DataClass
from papaia_studio_core.importing import read_archive
from papaia_studio_core.manifest import MANIFEST_FILENAME

#: What the catalog apps use of a typical installation (as check_templates.py).
CATALOG = CatalogView.of(
    connectors=[
        ConnectorEntry.of(
            "demo",
            [
                ToolEntry(
                    "list_invoices",
                    DataClass.INTERNAL,
                    input_properties=frozenset(
                        {"customer_id", "status", "issued_from", "issued_to", "page_token", "limit"}
                    ),
                ),
                ToolEntry(
                    "search_customers",
                    DataClass.INTERNAL,
                    input_properties=frozenset(
                        {"query", "industry", "city", "page_token", "limit"}
                    ),
                ),
            ],
        ),
        ConnectorEntry.of(
            "wiki",
            [
                ToolEntry(
                    "answer_question", DataClass.INTERNAL, input_properties=frozenset({"question"})
                )
            ],
        ),
    ],
)

INDEX = builtin_index()
ENTRIES = {entry.id: entry for entry in INDEX.apps}


def _files(entry: AppEntry) -> dict[str, bytes]:
    return dict(read_archive(builtin_bundle(entry)).files)


def test_index_names_the_catalog_and_at_least_eight_apps() -> None:
    assert INDEX.id == BUILTIN_CATALOG_ID
    assert INDEX.name == "Fidonis Mikro-Apps"
    assert len(INDEX.apps) >= 8
    assert all(entry.vendor == "Fidonis" for entry in INDEX.apps)


@pytest.mark.parametrize("app_id", sorted(ENTRIES))
def test_bundle_matches_its_pin_and_its_card(app_id: str) -> None:
    entry = ENTRIES[app_id]
    data = builtin_bundle(entry)
    verify_bundle(data, entry)
    assert entry.size == len(data)
    manifest = yaml.safe_load(_files(entry)[MANIFEST_FILENAME])
    assert requirements_of(manifest) == entry.requires
    assert manifest["spec"]["visibility"]["reach"] == "private"


@pytest.mark.parametrize("app_id", sorted(ENTRIES))
@pytest.mark.parametrize("catalog", [None, CATALOG], ids=["no-catalog", "reference-catalog"])
def test_bundle_passes_the_checks(app_id: str, catalog: CatalogView | None) -> None:
    report = run_checks(Bundle.from_mapping(_files(ENTRIES[app_id])), CheckConfig(catalog=catalog))
    blocking = [f.code.value for f in report.findings if f.severity.value == "block"]
    assert not report.blocked, blocking


def test_bundles_are_plain_archives() -> None:
    for entry in INDEX.apps:
        with zipfile.ZipFile(io.BytesIO(builtin_bundle(entry))) as archive:
            names = archive.namelist()
        assert names == sorted(names)
        assert "index.html" in names
        assert MANIFEST_FILENAME in names


def test_personal_data_is_named_on_the_cards() -> None:
    assert ENTRIES["visitor-registration"].requires.personal_data
    assert ENTRIES["leave-request"].requires.personal_data
    assert not ENTRIES["defect-report"].requires.personal_data


def test_leave_request_hands_over_to_flow() -> None:
    assert ENTRIES["leave-request"].requires.flow == ("leave-request",)
    assert "driver-orders" in ENTRIES["driver-orders"].requires.flow
