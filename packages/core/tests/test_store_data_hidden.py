"""A version that would hide stored data is reported before release (STU-09-A3, spec S-11 no. 2).

App tables only grow: the gateway never drops or retypes a column. A new
version that leaves out a column or a table, or changes a column's type,
would therefore not lose the rows, but the app could no longer see them.
The check pipeline reports this as a warning per column before the release
is requested, so the author can decide; adding a column is no finding.
"""

from __future__ import annotations

import copy
from typing import Any

import yaml

from papaia_studio_core.catalog import CatalogView
from papaia_studio_core.checks import Bundle, CheckCode, CheckConfig, Severity, run_checks
from papaia_studio_core.diff import ReleaseSnapshot, hidden_store_data
from papaia_studio_core.manifest import manifest_from_mapping
from papaia_studio_core.messages import message
from papaia_studio_core.principal import Principal

BASE: dict[str, Any] = {
    "apiVersion": "papaia-studio/v1",
    "kind": "App",
    "metadata": {"slug": "notes", "name": "Notes", "team": "controlling", "purpose": "Notes"},
    "spec": {
        "visibility": {"reach": "private"},
        "permissions": [{"kind": "store", "tables": ["vermerke", "archiv"]}],
        "store": {
            "tables": [
                {
                    "name": "vermerke",
                    "columns": [
                        {"name": "note", "type": "text"},
                        {"name": "prio", "type": "integer"},
                    ],
                },
                {"name": "archiv", "columns": [{"name": "text", "type": "text"}]},
            ]
        },
    },
}


def _manifest(edit: Any = None) -> dict[str, Any]:
    data = copy.deepcopy(BASE)
    if edit is not None:
        edit(data)
    return data


def _report(old: dict[str, Any], new: dict[str, Any], catalog: CatalogView) -> Any:
    previous = ReleaseSnapshot(manifest=manifest_from_mapping(old))
    bundle = Bundle.from_mapping(
        {"papaia-studio.yaml": yaml.safe_dump(new), "index.html": "<!doctype html><p>x</p>"}
    )
    return run_checks(
        bundle,
        CheckConfig(catalog=catalog, author=Principal(sub="u", tenant="acme"), previous=previous),
    )


def _drop_prio(data: dict[str, Any]) -> None:
    data["spec"]["store"]["tables"][0]["columns"].pop()


def _retype_prio(data: dict[str, Any]) -> None:
    data["spec"]["store"]["tables"][0]["columns"][1]["type"] = "text"


def _drop_archive(data: dict[str, Any]) -> None:
    data["spec"]["store"]["tables"].pop()
    data["spec"]["permissions"] = [{"kind": "store", "tables": ["vermerke"]}]


def _add_column(data: dict[str, Any]) -> None:
    data["spec"]["store"]["tables"][0]["columns"].append({"name": "due", "type": "date"})


def test_hidden_store_data_names_every_column_that_would_disappear() -> None:
    base = manifest_from_mapping(_manifest())
    assert hidden_store_data(base, manifest_from_mapping(_manifest(_drop_prio))) == (
        "vermerke.prio",
    )
    assert hidden_store_data(base, manifest_from_mapping(_manifest(_retype_prio))) == (
        "vermerke.prio",
    )
    assert hidden_store_data(base, manifest_from_mapping(_manifest(_drop_archive))) == (
        "archiv.text",
    )
    assert hidden_store_data(base, manifest_from_mapping(_manifest(_add_column))) == ()
    assert hidden_store_data(None, base) == ()


def test_removed_column_is_a_warning_before_release(catalog: CatalogView) -> None:
    report = _report(_manifest(), _manifest(_drop_prio), catalog)
    hidden = [f for f in report.findings if f.code is CheckCode.STORE_DATA_HIDDEN]
    assert [(f.severity, f.detail) for f in hidden] == [(Severity.WARN, "vermerke.prio")]
    assert not report.blocked
    # Dropping a column is still a capability change that goes to review.
    assert report.diff is not None and report.diff.requires_review


def test_retyped_column_and_removed_table_are_reported(catalog: CatalogView) -> None:
    retyped = _report(_manifest(), _manifest(_retype_prio), catalog)
    assert [f.detail for f in retyped.findings if f.code is CheckCode.STORE_DATA_HIDDEN] == [
        "vermerke.prio"
    ]
    dropped = _report(_manifest(), _manifest(_drop_archive), catalog)
    assert [f.detail for f in dropped.findings if f.code is CheckCode.STORE_DATA_HIDDEN] == [
        "archiv.text"
    ]


def test_added_column_and_first_release_report_nothing(catalog: CatalogView) -> None:
    grown = _report(_manifest(), _manifest(_add_column), catalog)
    assert CheckCode.STORE_DATA_HIDDEN not in grown.codes()
    first = run_checks(
        Bundle.from_mapping(
            {
                "papaia-studio.yaml": yaml.safe_dump(_manifest()),
                "index.html": "<!doctype html><p>x</p>",
            }
        ),
        CheckConfig(catalog=catalog, author=Principal(sub="u", tenant="acme")),
    )
    assert CheckCode.STORE_DATA_HIDDEN not in first.codes()


def test_message_says_the_data_stays_but_is_not_visible() -> None:
    key = f"check.{CheckCode.STORE_DATA_HIDDEN.value}"
    assert "nicht mehr sichtbar" in message(key, "de")
    assert "no longer be visible" in message(key, "en")
