"""Data handover ``papaia.data-handover/1``: pinned schema, validation, draft screens (S-15)."""

from __future__ import annotations

import copy
import json
import re
from importlib import resources
from typing import Any

import pytest

from papaia_studio_core import handover
from papaia_studio_core.handover import (
    CONTRACT_VERSION,
    ERROR_CODE,
    HandoverInvalidError,
    HandoverSchemaError,
    canonical_json,
    data_bindings,
    draft_screens,
    from_reference,
    handover_bindings,
    pinned_digest,
    release_data_metrics,
    schema_digest,
    validate_handover,
)
from papaia_studio_core.screens import derive_manifest_spec, validate_screens

#: The digest papaia-data publishes for its authoritative schema file.
DATA_PIN = "sha256:0b61ba8efc26dd5ba55457ffcd9be8ef2677a1d6251d94bb28c0e04fa4631952"


def valid_object(**changes: Any) -> dict[str, Any]:
    """A handover of one analysis version with three proposed charts."""
    document: dict[str, Any] = {
        "contract_version": CONTRACT_VERSION,
        "idempotency_key": "6f1c2a8e-2b0d-4c51-9a63-3c1b7d2f4e10",
        "title": "Auftragswert nach Region",
        "analysis": {"id": "nach-region", "version": 3},
        "dataset": {"id": "auftraege", "version": 2},
        "metrics": [{"id": "auftragswert", "version": 1}, {"id": "auftraege-anzahl", "version": 4}],
        "charts": [
            {
                "kind": "balken",
                "metric": {"id": "auftragswert", "version": 1},
                "dimensions": ["region"],
                "filters": [
                    {
                        "field": "region",
                        "op": "in",
                        "value": ["Nord", "Süd"],
                        "viewer_changeable": True,
                    }
                ],
            },
            {"kind": "kachel", "metric": {"id": "auftraege-anzahl", "version": 4}},
            {
                "kind": "linie",
                "metric": {"id": "auftragswert", "version": 1},
                "dimensions": ["monat"],
            },
            {
                "kind": "tabelle",
                "metric": {"id": "auftragswert", "version": 1},
                "dimensions": ["kunde"],
            },
        ],
        "data_class": "internal",
        "review_status": "geprueft",
        "return_url": "https://data.example.com/analyses/nach-region/versions/3",
    }
    document.update(changes)
    return document


# -- pinned schema ------------------------------------------------------------------------


def test_handover_digest_check_is_green() -> None:
    """The copy Studio validates with has exactly the digest Studio pins, which is Data's."""
    schema = handover.handover_schema()
    assert schema_digest(schema) == pinned_digest() == DATA_PIN
    assert schema["properties"]["contract_version"] == {"const": CONTRACT_VERSION}


def test_pin_file_has_the_kit_format() -> None:
    text = (
        resources.files("papaia_studio_core")
        .joinpath("schema", "data-handover-1.digest")
        .read_text(encoding="utf-8")
    )
    assert re.fullmatch(r"sha256:[0-9a-f]{64}\n", text)


def test_digest_ignores_formatting_but_not_content() -> None:
    schema = handover.handover_schema()
    reformatted = json.loads(json.dumps(schema, indent=7, sort_keys=False))
    assert schema_digest(reformatted) == DATA_PIN
    widened = copy.deepcopy(schema)
    widened["properties"]["rows"] = {"type": "array"}
    assert schema_digest(widened) != DATA_PIN


def test_a_drifted_copy_is_refused_before_any_handover(monkeypatch: pytest.MonkeyPatch) -> None:
    handover.handover_schema.cache_clear()
    monkeypatch.setattr(handover, "pinned_digest", lambda: "sha256:" + "0" * 64)
    try:
        with pytest.raises(HandoverSchemaError):
            handover.handover_schema()
        with pytest.raises(HandoverSchemaError):
            validate_handover(valid_object())
    finally:
        monkeypatch.undo()
        handover.handover_schema.cache_clear()
    assert schema_digest(handover.handover_schema()) == DATA_PIN


def test_canonical_form_follows_rfc_8785_for_the_schema_values() -> None:
    assert canonical_json({"b": [1, True, None], "a": 'ü\n"x"'}) == (
        '{"a":"ü\\n\\"x\\"","b":[1,true,null]}'.encode()
    )
    # Keys sort by UTF-16 code units, not by code points.
    assert canonical_json({"\ue000": 1, "\U0001f600": 2}) == (
        '{"\U0001f600":2,"\ue000":1}'.encode()
    )
    assert canonical_json({"x": 1.0}) == b'{"x":1}'
    with pytest.raises(ValueError, match="number"):
        canonical_json({"x": 0.5})


# -- validation ---------------------------------------------------------------------------


def test_a_valid_handover_is_accepted() -> None:
    accepted = validate_handover(valid_object())
    assert accepted["analysis"] == {"id": "nach-region", "version": 3}
    assert ERROR_CODE == "STUDIO-HANDOVER-001"


@pytest.mark.parametrize(
    "version", ["papaia.data-handover/2", "papaia.data-handover/0", "", None, 1]
)
def test_foreign_version_is_refused(version: Any) -> None:
    with pytest.raises(HandoverInvalidError) as refused:
        validate_handover(valid_object(contract_version=version))
    assert refused.value.reason == "unknown_version"
    assert refused.value.pointer == "/contract_version"


def test_missing_version_is_refused() -> None:
    document = valid_object()
    del document["contract_version"]
    with pytest.raises(HandoverInvalidError) as refused:
        validate_handover(document)
    assert refused.value.reason == "unknown_version"


@pytest.mark.parametrize("field", ["rows", "query", "token", "credentials", "fetch_url"])
def test_data_fields_are_refused_by_name(field: str) -> None:
    with pytest.raises(HandoverInvalidError) as refused:
        validate_handover(valid_object(**{field: [[1, 2]]}))
    assert refused.value.reason == "forbidden_field"
    assert refused.value.pointer == f"/{field}"


@pytest.mark.parametrize(
    ("change", "pointer"),
    [
        ({"unknown": 1}, ""),
        ({"idempotency_key": "not-a-uuid"}, "/idempotency_key"),
        ({"title": "x" * 121}, "/title"),
        ({"return_url": "http://data.example.com/a"}, "/return_url"),
        ({"charts": []}, "/charts"),
        ({"data_class": "secret"}, "/data_class"),
        ({"dataset": {"id": "a", "version": 0}}, "/dataset/version"),
    ],
)
def test_schema_violations_are_refused(change: dict[str, Any], pointer: str) -> None:
    with pytest.raises(HandoverInvalidError) as refused:
        validate_handover(valid_object(**change))
    assert refused.value.reason == "schema"
    assert refused.value.pointer == pointer


def test_rows_inside_a_chart_are_refused() -> None:
    document = valid_object()
    document["charts"][0]["rows"] = [["Nord", 12]]
    with pytest.raises(HandoverInvalidError) as refused:
        validate_handover(document)
    assert refused.value.reason == "schema"
    assert refused.value.pointer == "/charts/0"


@pytest.mark.parametrize("document", [[], "x", None, 3])
def test_a_non_object_is_refused(document: Any) -> None:
    with pytest.raises(HandoverInvalidError) as refused:
        validate_handover(document)
    assert refused.value.reason == "schema"


def test_refusal_message_names_no_value() -> None:
    with pytest.raises(HandoverInvalidError) as refused:
        validate_handover(valid_object(title="geheim" * 30))
    assert "geheim" not in str(refused.value)


# -- draft --------------------------------------------------------------------------------


def test_draft_has_one_block_per_chart_bound_to_ids_and_versions() -> None:
    screens = draft_screens(validate_handover(valid_object()))
    assert validate_screens(screens) == []
    (screen,) = screens["screens"]
    assert screen["title"] == "Auftragswert nach Region"
    blocks = screen["blocks"]
    assert [(b["type"], b.get("chart")) for b in blocks] == [
        ("chart", "bar"),
        ("kpi", None),
        ("chart", "line"),
        ("table", None),
    ]
    assert blocks[0]["x"] == "region"
    sources = screens["sources"]
    assert [sources[b["source"]]["metric"] for b in blocks] == [
        {"id": "auftragswert", "version": 1},
        {"id": "auftraege-anzahl", "version": 4},
        {"id": "auftragswert", "version": 1},
        {"id": "auftragswert", "version": 1},
    ]
    assert sources[blocks[0]["source"]] == {
        "kind": "data",
        "metric": {"id": "auftragswert", "version": 1},
        "dimensions": ["region"],
        "filters": [
            {"field": "region", "op": "in", "value": ["Nord", "Süd"], "viewer_changeable": True}
        ],
    }


def test_a_chart_without_dimension_becomes_a_key_figure() -> None:
    document = valid_object(
        charts=[{"kind": "balken", "metric": {"id": "auftragswert", "version": 1}}]
    )
    blocks = draft_screens(validate_handover(document))["screens"][0]["blocks"]
    assert [b["type"] for b in blocks] == ["kpi"]


def test_draft_holds_identifiers_and_versions_only() -> None:
    screens = draft_screens(validate_handover(valid_object()))
    text = json.dumps(screens)
    for word in ("rows", "query", "token", "credentials", "evidence_url", "return_url"):
        assert f'"{word}"' not in text

    def numbers(value: Any, key: str = "") -> list[tuple[str, Any]]:
        if isinstance(value, dict):
            return [n for k, v in value.items() for n in numbers(v, k)]
        if isinstance(value, list):
            return [n for v in value for n in numbers(v, key)]
        if isinstance(value, int | float) and not isinstance(value, bool):
            return [(key, value)]
        return []

    # Every number is a version (screens format and metric versions), none a result.
    assert {k for k, _ in numbers(screens)} == {"version"}
    # A data source asks for no permission in the manifest yet (dashboard runtime, S-16).
    assert derive_manifest_spec(screens)["permissions"] == []


def test_bindings_of_handover_and_draft_match() -> None:
    accepted = validate_handover(valid_object())
    assert data_bindings(draft_screens(accepted)) == handover_bindings(accepted)
    assert len(handover_bindings(accepted)) == 4


def test_long_titles_and_names_fit_the_screens_format() -> None:
    long_id = "k" * 200
    document = valid_object(
        title="T" * 120,
        metrics=[{"id": long_id, "version": 1}],
        charts=[
            {"kind": "balken", "metric": {"id": long_id, "version": 1}, "dimensions": ["d" * 200]}
        ],
    )
    screens = draft_screens(validate_handover(document))
    assert validate_screens(screens) == []


def test_from_reference_names_the_analysis_version() -> None:
    assert from_reference({"id": "nach-region", "version": 3}) == "data:analysis:nach-region~3"


# -- bindings a release offers to the dashboard runtime (S-16) ----------------------------


def test_release_data_metrics_name_each_bound_selection_once() -> None:
    screens = draft_screens(validate_handover(valid_object()))
    screens["sources"]["m5"] = dict(screens["sources"]["m2"])
    screens["sources"]["orders"] = {"kind": "table", "table": "orders"}
    content = json.dumps(screens).encode("utf-8")
    filters = valid_object()["charts"][0]["filters"]
    assert release_data_metrics(content) == [
        {
            "metric": {"id": "auftragswert", "version": 1},
            "dimensions": ["region"],
            "filters": filters,
        },
        {"metric": {"id": "auftraege-anzahl", "version": 4}, "dimensions": [], "filters": []},
        {"metric": {"id": "auftragswert", "version": 1}, "dimensions": ["monat"], "filters": []},
        {"metric": {"id": "auftragswert", "version": 1}, "dimensions": ["kunde"], "filters": []},
    ]


@pytest.mark.parametrize(
    "content",
    [
        None,
        b"",
        b"not json",
        b"[]",
        json.dumps({"sources": []}).encode(),
        json.dumps(
            {"sources": {"m1": {"kind": "data", "metric": {"id": 1, "version": 1}}}}
        ).encode(),
        json.dumps(
            {"sources": {"m1": {"kind": "data", "metric": {"id": "a", "version": True}}}}
        ).encode(),
        json.dumps({"sources": {"m1": {"kind": "data", "metric": {"id": "a"}}}}).encode(),
        json.dumps(
            {"sources": {"m1": {"kind": "data", "metric": {"id": "a", "version": 1}, "rows": []}}}
        ).encode(),
    ],
)
def test_release_data_metrics_bind_nothing_that_is_not_well_formed(content: bytes | None) -> None:
    assert release_data_metrics(content) == []
