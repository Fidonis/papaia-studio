"""``POST /gw/v1/builder/screens``: describe -> block app (ADR-0058)."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
import respx
from gateway_testkit import (
    PUBLIC_URL,
    FakeControlPlane,
    Harness,
    build_harness,
    bundle_doc,
    default_identity,
    manifest_dict,
)

from papaia_studio_core.qualification import EvidenceSource, QualificationLevel
from papaia_studio_core.screens import screens_json_schema, validate_screens
from papaia_studio_gateway.builder import BuilderSettings
from papaia_studio_gateway.builder_grounding import Grounding
from papaia_studio_gateway.builder_prompt import _EXAMPLES, BLOCK_FORMAT
from papaia_studio_gateway.builder_screens import check_sources, summarize
from papaia_studio_gateway.web import CSRF_HEADER

LLM = "https://builder-llm.example.com/v1/chat/completions"
PATH = "/gw/v1/builder/screens"

DASHBOARD = {
    "version": 1,
    "sources": {"orders": {"kind": "view", "view": "open-orders"}},
    "screens": [
        {
            "id": "main",
            "title": "Offene Bestellungen",
            "blocks": [
                {"id": "count", "type": "kpi", "source": "orders", "label": "Anzahl"},
                {"id": "list", "type": "table", "source": "orders", "export": True},
            ],
        }
    ],
}


def _answer(content: Any, finish: str = "stop") -> httpx.Response:
    text = content if isinstance(content, str) else json.dumps(content)
    return httpx.Response(
        200,
        json={
            "choices": [
                {"message": {"role": "assistant", "content": text}, "finish_reason": finish}
            ]
        },
    )


def _identity(**extra: Any) -> Any:
    values: dict[str, Any] = {
        "groups": frozenset({"purchasing"}),
        "roles": frozenset({"employee"}),
        "qualification": QualificationLevel.Q2,
        "qualification_source": EvidenceSource.IDP_CLAIM,
        "locale": "de-DE",
    }
    values.update(extra)
    return default_identity(**values)


@pytest.fixture
async def screens_harness(control_plane: FakeControlPlane) -> AsyncIterator[Harness]:
    doc = bundle_doc()
    doc["views"][0]["columns"] = ["region", "supplier", "orders", "total"]
    control_plane.bundle = doc
    h = build_harness(control_plane, builder=BuilderSettings(url=LLM, model="builder-model"))
    await h.gateway.state.poll_once()
    yield h
    await h.client.aclose()
    for closer in h.gateway.closers:
        await closer()


async def _post(h: Harness, body: dict[str, Any]) -> httpx.Response:
    return await h.client.post(PATH, json=body, headers={CSRF_HEADER: h.csrf, "Origin": PUBLIC_URL})


@respx.mock
async def test_description_becomes_checked_screens_with_governance(
    screens_harness: Harness,
) -> None:
    h = screens_harness
    llm = respx.post(LLM).mock(return_value=_answer(DASHBOARD))
    await h.login(_identity())
    response = await _post(h, {"description": "Dashboard offene Bestellungen mit Export"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["screens"] == DASHBOARD
    assert not [i for i in validate_screens(body["screens"]) if i.severity == "error"]
    assert body["summary"].startswith("Block-App mit 1 Seite(n) gebaut")
    assert "open-orders" in body["summary"]
    governance = body["governance"]
    assert governance["tier"] == "G"
    assert governance["reasons"] and isinstance(governance["reasons"][0], str)
    assert body["manifest"]["permissions"] == [
        {"kind": "view", "view": "open-orders"},
        {"kind": "export", "formats": ["csv"]},
    ]
    sent = json.loads(llm.calls.last.request.content)
    assert sent["response_format"]["type"] == "json_schema"
    assert sent["response_format"]["json_schema"]["name"] == "app_screens"
    context = sent["messages"][1]["content"]
    assert '"view": "open-orders"' in context and "sample_rows" in context
    assert "/orders" not in json.dumps(sent)  # never the view query
    assert "staff-list" not in context  # employee view beyond the author's ceiling
    assert sent["messages"][-1]["content"].endswith("Dashboard offene Bestellungen mit Export")


@respx.mock
async def test_invented_views_are_dropped_and_explained(screens_harness: Harness) -> None:
    h = screens_harness
    invented = json.loads(json.dumps(DASHBOARD))
    invented["sources"]["salaries"] = {"kind": "view", "view": "salary-report"}
    invented["sources"]["staff"] = {"kind": "view", "view": "staff-list"}
    invented["screens"][0]["blocks"].append({"id": "pay", "type": "table", "source": "salaries"})
    invented["screens"][0]["blocks"].append({"id": "people", "type": "table", "source": "staff"})
    respx.post(LLM).mock(return_value=_answer(invented))
    await h.login(_identity(locale="en"))
    body = (await _post(h, {"description": "orders and salaries"})).json()
    views = {s["view"] for s in body["screens"]["sources"].values()}
    assert views == {"open-orders"}
    assert [b["id"] for b in body["screens"]["screens"][0]["blocks"]] == ["count", "list"]
    assert "'salary-report' is not available to you" in body["summary"]
    assert "qualification" in body["summary"]  # staff-list: visible but not requestable
    assert len(body["notes"]) == 2  # noqa: PLR2004


@respx.mock
async def test_tool_sources_only_for_read_tools_the_author_may_use(
    screens_harness: Harness,
) -> None:
    """ADR-0070: blocks read through tools; write, foreign and invented tools are dropped."""
    h = screens_harness
    answer = {
        "version": 1,
        "sources": {
            "search": {"kind": "tool", "connector": "docs", "tool": "search_documents"},
            "wipe": {"kind": "tool", "connector": "docs", "tool": "delete_document"},
            "staff": {"kind": "tool", "connector": "hr", "tool": "list_staff"},
            "made_up": {"kind": "tool", "connector": "crm", "tool": "everything"},
        },
        "screens": [
            {
                "id": "main",
                "title": "Dokumente",
                "blocks": [
                    {
                        "id": "docs",
                        "type": "documents",
                        "source": "search",
                        "titleField": "title",
                        "searchArg": "query",
                    },
                    {"id": "wipe", "type": "documents", "source": "wipe", "titleField": "t"},
                    {"id": "staff", "type": "page", "source": "staff", "field": "name"},
                    {
                        "id": "ask",
                        "type": "ask",
                        "source": "made_up",
                        "questionArg": "q",
                        "answerField": "a",
                    },
                ],
            }
        ],
    }
    llm = respx.post(LLM).mock(return_value=_answer(answer))
    await h.login(_identity(locale="en"))
    response = await _post(h, {"description": "find documents"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert list(body["screens"]["sources"]) == ["search"]
    assert [b["id"] for b in body["screens"]["screens"][0]["blocks"]] == ["docs"]
    assert body["manifest"]["permissions"] == [
        {"kind": "tool", "connector": "docs", "tools": ["search_documents"]}
    ]
    assert len(body["notes"]) == 3  # noqa: PLR2004
    assert "docs/search_documents" in body["summary"]
    context = json.loads(llm.calls.last.request.content)["messages"][1]["content"]
    assert '"tool": "search_documents"' in context
    assert "delete_document" not in context and "list_staff" not in context


@respx.mock
async def test_invalid_answer_gets_one_repair_round(screens_harness: Harness) -> None:
    h = screens_harness
    broken = json.loads(json.dumps(DASHBOARD))
    del broken["screens"][0]["blocks"][0]["label"]
    llm = respx.post(LLM).mock(side_effect=[_answer(broken), _answer(DASHBOARD)])
    await h.login(_identity())
    body = (await _post(h, {"description": "x"})).json()
    assert body["repair_rounds"] == 1 and body["screens"] == DASHBOARD
    feedback = json.loads(llm.calls.last.request.content)["messages"][-1]["content"]
    assert "/screens/0/blocks/0" in feedback and "'label' is a required property" in feedback

    respx.post(LLM).mock(side_effect=[_answer(broken), _answer("no json at all")])
    failed = await _post(h, {"description": "x"})
    assert failed.status_code == 422, failed.text
    assert failed.json()["code"] == "builder_invalid_output"


@respx.mock
async def test_truncation_and_backend_failures_are_reported(screens_harness: Harness) -> None:
    h = screens_harness
    await h.login(_identity())
    respx.post(LLM).mock(return_value=_answer('{"version": 1, "screens": [', "length"))
    truncated = await _post(h, {"description": "x"})
    assert truncated.status_code == 502
    assert truncated.json()["code"] == "builder_truncated"
    assert "brach ab" in truncated.json()["detail"]
    respx.post(LLM).mock(return_value=httpx.Response(500))
    failed = await _post(h, {"description": "x"})
    assert failed.status_code == 502 and failed.json()["code"] == "builder_backend_error"
    assert h.sink.events("builder_backend_error")


@respx.mock
async def test_edit_reads_current_screens_and_manifest_from_the_draft(
    control_plane: FakeControlPlane, screens_harness: Harness
) -> None:
    h = screens_harness
    manifest = manifest_dict()
    manifest["spec"]["visibility"] = {"reach": "team"}
    manifest["spec"].pop("store")
    manifest["spec"]["permissions"] = [{"kind": "llm", "models": ["plain"]}]
    control_plane.draft_files = {
        "papaia-studio.yaml": json.dumps(manifest).encode(),
        "app.screens.json": json.dumps(DASHBOARD).encode(),
    }
    bigger = json.loads(json.dumps(DASHBOARD))
    bigger["screens"][0]["mode"] = "floor"
    llm = respx.post(LLM).mock(return_value=_answer(bigger))
    await h.login(_identity())
    response = await _post(h, {"description": "Größer für Handschuhe", "app_id": "a1"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert "Hallenmodus geändert" in body["summary"]
    # The current screens reached the model as material.
    assert (
        "current app.screens.json"
        in json.loads(llm.calls.last.request.content)["messages"][1]["content"]
    )
    # Governance on the draft's real metadata: shared with a team -> tier T.
    assert body["governance"]["tier"] == "T"
    assert body["governance"]["approver"]


@respx.mock
async def test_requests_are_validated_and_drafts_access_checked(
    control_plane: FakeControlPlane, screens_harness: Harness
) -> None:
    h = screens_harness
    llm = respx.post(LLM).mock(return_value=_answer(DASHBOARD))
    await h.login(_identity())
    assert (await _post(h, {"description": ""})).status_code == 400
    assert (await _post(h, {"description": "x", "extra": 1})).status_code == 400
    bad_current = await _post(h, {"description": "x", "current": {"version": 1}})
    assert bad_current.status_code == 400 and bad_current.json()["code"] == "screens_invalid"
    control_plane.foreign_apps.add("a9")
    foreign = await _post(h, {"description": "x", "app_id": "a9"})
    assert foreign.status_code == 404
    no_csrf = await h.client.post(PATH, json={"description": "x"})
    assert no_csrf.status_code == 403
    assert not llm.called


async def test_status_says_whether_the_describe_builder_is_set_up(
    harness: Harness, screens_harness: Harness
) -> None:
    # Signed out: nothing is said, not even whether a model is configured.
    anonymous = await harness.client.get("/gw/v1/builder/status")
    assert anonymous.status_code == 401
    await harness.login(default_identity(locale="en"))
    off = await harness.client.get("/gw/v1/builder/status")
    assert off.status_code == 200
    assert off.json() == {"available": False}
    assert off.headers["cache-control"] == "no-store"
    await screens_harness.login(_identity())
    on = await screens_harness.client.get("/gw/v1/builder/status")
    assert on.json() == {"available": True}


async def test_screens_answer_503_without_a_model(harness: Harness) -> None:
    await harness.login(default_identity(locale="en"))
    response = await harness.client.post(
        PATH, json={"description": "x"}, headers={CSRF_HEADER: harness.csrf, "Origin": PUBLIC_URL}
    )
    assert response.status_code == 503
    assert response.json()["code"] == "builder_unavailable"


@respx.mock
async def test_screens_share_the_builder_rate_limit(control_plane: FakeControlPlane) -> None:
    h = build_harness(control_plane, builder=BuilderSettings(url=LLM))
    respx.post(LLM).mock(return_value=_answer(DASHBOARD))
    await h.gateway.state.poll_once()
    try:
        await h.login(_identity())
        statuses = [(await _post(h, {"description": "x"})).status_code for _ in range(13)]
        assert statuses[-1] == 429 and 429 not in statuses[:12]  # noqa: PLR2004
    finally:
        await h.client.aclose()
        for closer in h.gateway.closers:
            await closer()


def test_summary_describes_changes_in_plain_language() -> None:
    after = json.loads(json.dumps(DASHBOARD))
    after["screens"][0]["blocks"].append(
        {
            "id": "chart",
            "type": "chart",
            "source": "orders",
            "x": "supplier",
            "title": "Je Lieferant",
        }
    )
    after["screens"][0]["blocks"] = [b for b in after["screens"][0]["blocks"] if b["id"] != "count"]
    text = summarize(DASHBOARD, after, "en")
    assert text.startswith("Updated: added chart 'Je Lieferant'")
    assert "removed key figure 'Anzahl'" in text
    assert summarize(DASHBOARD, DASHBOARD, "de") == "Keine Änderung nötig."


def _orders_view(**types: str) -> Grounding:
    """``open-orders`` as the author sees it; ``types`` are declared, the rest is guessed."""
    columns = [
        {"name": n, "type": types.get(n, "text"), **({} if n in types else {"type_inferred": True})}
        for n in ("region", "supplier", "orders", "total", "ordered_on")
    ]
    return Grounding(allowed_views={"open-orders": {"view": "open-orders", "columns": columns}})


def _dashboard_parts() -> dict[str, Any]:
    return {
        "version": 1,
        "sources": {"orders": {"kind": "view", "view": "open-orders"}},
        "screens": [
            {
                "id": "main",
                "title": "Orders",
                "blocks": [
                    {
                        "id": "pick",
                        "type": "filter",
                        "fields": [
                            {"field": "region", "control": "select"},
                            {"field": "colour", "control": "select"},
                        ],
                    },
                    {
                        "id": "sum",
                        "type": "kpi",
                        "source": "orders",
                        "label": "Total",
                        "aggregate": "sum",
                        "field": "total",
                        "compare": {"field": "ordered_on", "period": "month"},
                        "spark": {"field": "delivered_on", "period": "month"},
                    },
                    {
                        "id": "chart",
                        "type": "chart",
                        "source": "orders",
                        "x": "ordered_on",
                        "dateGroup": "month",
                        "series": "colour",
                    },
                    {
                        "id": "state",
                        "type": "status",
                        "source": "orders",
                        "labelField": "supplier",
                        "valueField": "colour",
                        "rules": [{"op": "eq", "value": "red", "tone": "bad", "text": "Stop"}],
                    },
                ],
            }
        ],
        "voice": {
            "commands": [
                {
                    "id": "region",
                    "phrases": ["region"],
                    "action": {"kind": "filter", "filter": "pick", "field": "region"},
                },
                {
                    "id": "colour",
                    "phrases": ["colour"],
                    "action": {"kind": "filter", "filter": "pick", "field": "colour"},
                },
                {
                    "id": "state",
                    "phrases": ["state"],
                    "action": {"kind": "read", "block": "state"},
                },
                {"id": "sum", "phrases": ["total"], "action": {"kind": "read", "block": "sum"}},
            ]
        },
    }


def test_dashboard_parts_without_data_are_removed_with_everything_that_needs_them() -> None:
    assert not validate_screens(_dashboard_parts())
    checked, notes = check_sources(_dashboard_parts(), _orders_view(), "en")
    blocks = {b["id"]: b for b in checked["screens"][0]["blocks"]}
    assert set(blocks) == {"pick", "sum", "chart"}
    assert [f["field"] for f in blocks["pick"]["fields"]] == ["region"]
    assert "compare" in blocks["sum"] and "spark" not in blocks["sum"]
    assert "series" not in blocks["chart"] and blocks["chart"]["dateGroup"] == "month"
    assert [c["id"] for c in checked["voice"]["commands"]] == ["region", "sum"]
    assert not [i for i in validate_screens(checked) if i.severity == "error"]
    text = " ".join(notes)
    assert "Removed the trend line of key figure 'Total'" in text
    assert "Removed the filter 'colour'" in text
    assert "Removed 2 voice command(s)" in text


def test_periods_need_a_date_when_the_type_is_declared() -> None:
    checked, notes = check_sources(_dashboard_parts(), _orders_view(ordered_on="integer"), "de")
    blocks = {b["id"]: b for b in checked["screens"][0]["blocks"]}
    assert "compare" not in blocks["sum"] and "dateGroup" not in blocks["chart"]
    assert any(n.startswith("Vergleich bei Kennzahl „Total“ entfernt") for n in notes)
    # A declared date stays.
    kept, _ = check_sources(_dashboard_parts(), _orders_view(ordered_on="date"), "de")
    assert "compare" in kept["screens"][0]["blocks"][1]


def test_filters_stay_when_a_source_does_not_tell_its_fields() -> None:
    document = _dashboard_parts()
    del document["voice"]
    unknown = Grounding(allowed_views={"open-orders": {"view": "open-orders", "columns": []}})
    checked, notes = check_sources(document, unknown, "en")
    assert checked == document and notes == []


def test_a_filter_without_any_data_is_removed() -> None:
    document = _dashboard_parts()
    document["screens"][0]["blocks"][0]["fields"] = [{"field": "colour", "control": "select"}]
    document["voice"]["commands"] = []
    checked, _ = check_sources(document, _orders_view(), "en")
    assert "pick" not in [b["id"] for b in checked["screens"][0]["blocks"]]


def test_the_format_of_a_removed_field_goes_with_it() -> None:
    document = _dashboard_parts()
    document["formats"] = {
        "total": {"kind": "currency"},
        "colour": {"kind": "text"},
        "size": {"kind": "number"},
    }
    document["tables"] = [{"name": "own", "columns": [{"name": "size", "type": "decimal"}]}]
    checked, _ = check_sources(document, _orders_view(), "en")
    assert set(checked["formats"]) == {"total", "size"}
    # Without the columns of a view nobody knows whether a field is gone.
    unknown = Grounding(allowed_views={"open-orders": {"view": "open-orders", "columns": []}})
    assert check_sources(document, unknown, "en")[0]["formats"] == document["formats"]
    # Without its source no format is left, and the section goes too.
    del document["tables"]
    bare, _ = check_sources(document, Grounding(), "en")
    assert "formats" not in bare


def test_summary_names_display_and_voice() -> None:
    shown = {**DASHBOARD, "display": {"rotateSeconds": 30}}
    assert "It only shows data" in summarize(None, shown, "en")
    assert "Sprachbefehle" not in summarize(None, shown, "de")
    assert "gesprochenen oder getippten Befehlen" in summarize(
        None, {**DASHBOARD, "voice": {}}, "de"
    )
    assert summarize(DASHBOARD, shown, "de") == "Änderungen – neu: Anzeige."
    assert summarize(shown, {**DASHBOARD, "display": {}}, "en") == "Updated: changed display view."
    assert (
        summarize({**DASHBOARD, "voice": {}}, DASHBOARD, "en") == "Updated: removed voice commands."
    )


@pytest.mark.parametrize("example", _EXAMPLES, ids=lambda e: str(e[2]["screens"][0]["id"]))
def test_the_worked_examples_are_valid(example: tuple[str, str, dict[str, Any]]) -> None:
    assert validate_screens(example[2]) == []


def test_the_prompt_names_every_part_of_the_format() -> None:
    schema = screens_json_schema()["$defs"]
    kinds = [schema[ref["$ref"].split("/")[-1]] for ref in schema["Block"]["oneOf"]]
    names = {k["properties"]["type"]["const"] for k in kinds}
    for name in names:
        assert f"`{name} " in BLOCK_FORMAT, name
    for chart in schema["ChartBlock"]["properties"]["chart"]["enum"]:
        assert chart in BLOCK_FORMAT, chart
    for action in schema["VoiceAction"]["oneOf"]:
        assert f'{{kind: "{action["properties"]["kind"]["const"]}"' in BLOCK_FORMAT
    for kind in schema["FieldFormat"]["properties"]["kind"]["enum"]:
        assert kind in BLOCK_FORMAT.split("`formats:")[1], kind
    for section in ("Display", "Voice", "FieldFormat"):
        for prop in schema[section]["properties"]:
            assert prop in BLOCK_FORMAT, (section, prop)


def _request_app(target: str) -> dict[str, Any]:
    fields = [{"name": "days", "type": "number"}]
    blocks = [
        {"id": "text", "type": "text", "text": "Leave"},
        {"id": "ask", "type": "workflow", "target": target, "fields": fields},
        {"id": "mine", "type": "requests", "target": target},
    ]
    return {"version": 1, "screens": [{"id": "main", "title": "Leave", "blocks": blocks}]}


def test_processes_only_with_a_target_the_author_may_use() -> None:
    document = _request_app("leave-request")
    allowed = Grounding(allowed_processes=["leave-request"])
    assert check_sources(document, allowed, "en") == (document, [])
    # What the app uses already stays, also when the administration changed the target since.
    assert check_sources(document, Grounding(), "en", document) == (document, [])
    for locale, name in (("en", "Start process"), ("de", "Ablauf starten")):
        checked, notes = check_sources(document, Grounding(), locale)
        assert [b["id"] for b in checked["screens"][0]["blocks"]] == ["text"]
        assert len(notes) == 1 and "'leave-request'" in notes[0] and name in notes[0]


def _document_app(model: str) -> dict[str, Any]:
    columns = [{"name": "number", "type": "text"}]
    blocks = [
        {"id": "text", "type": "text", "text": "Notes"},
        {
            "id": "read",
            "type": "document",
            "model": model,
            "table": "notes",
            "fields": [{"column": "number"}],
        },
    ]
    return {
        "version": 1,
        "tables": [{"name": "notes", "columns": columns}],
        "screens": [{"id": "main", "title": "Notes", "blocks": blocks}],
    }


def test_documents_only_with_a_model_that_reads_images() -> None:
    document = _document_app("vision")
    two = Grounding(image_models=["vision", "eyes"])
    assert check_sources(document, two, "en") == (document, [])
    # What the app uses already stays.
    assert check_sources(document, Grounding(), "en", document) == (document, [])
    corrected, notes = check_sources(
        _document_app("default"), Grounding(image_models=["eyes"]), "de"
    )
    assert corrected == _document_app("eyes")
    assert "'default'" in notes[0] and "'eyes'" in notes[0]
    for grounding in (Grounding(), two):
        checked, notes = check_sources(_document_app("default"), grounding, "en")
        assert [b["id"] for b in checked["screens"][0]["blocks"]] == ["text"]
        assert len(notes) == 1 and "does not read images" in notes[0]


def test_a_form_keeps_saving_when_its_process_is_not_available() -> None:
    form = {
        "id": "form",
        "type": "form",
        "table": "orders",
        "fields": [{"column": "customer"}],
        "process": {"target": "driver-orders", "fields": [{"name": "c", "column": "customer"}]},
    }
    document = {
        "version": 1,
        "tables": [{"name": "orders", "columns": [{"name": "customer", "type": "text"}]}],
        "screens": [{"id": "main", "title": "Orders", "blocks": [form]}],
    }
    allowed = Grounding(allowed_processes=["driver-orders"])
    assert check_sources(document, allowed, "en") == (document, [])
    checked, notes = check_sources(document, Grounding(), "en")
    assert checked["screens"][0]["blocks"] == [{k: v for k, v in form.items() if k != "process"}]
    assert len(notes) == 1 and "'driver-orders'" in notes[0]


def test_summary_names_the_request_blocks() -> None:
    assert "1× process start" in summarize(None, _request_app("leave"), "en")
    assert "1× Liste der eigenen Anträge" in summarize(None, _request_app("leave"), "de")


@respx.mock
async def test_the_model_learns_the_processes_apps_may_start(
    control_plane: FakeControlPlane,
) -> None:
    doc = bundle_doc()
    flow = {"channel": "flow", "url": "https://flow.example.com", "connector": "flow"}
    doc["egress_targets"] = [
        {**flow, "target": "leave-request", "workflow": "leave", "mode": "start"},
        {**flow, "target": "goods-in", "workflow": "goods", "mode": "signal", "signal": "in"},
        {"channel": "mail", "target": "office", "recipients": ["office@example.com"]},
    ]
    control_plane.bundle = doc
    h = build_harness(control_plane, builder=BuilderSettings(url=LLM, model="builder-model"))
    try:
        await h.gateway.state.poll_once()
        llm = respx.post(LLM).mock(return_value=_answer(_request_app("leave-request")))
        await h.login(_identity(qualification=QualificationLevel.Q3))
        response = await _post(h, {"description": "Urlaubsantrag mit Freigabe"})
        assert response.status_code == 200, response.text
        context = json.loads(llm.calls.last.request.content)["messages"][1]["content"]
        assert '"processes": [{"target": "leave-request"}]' in context
        assert "goods-in" not in context and "flow.example.com" not in context
        body = response.json()
        assert body["manifest"]["permissions"] == [
            {"kind": "egress", "channel": "flow", "targets": ["leave-request"]}
        ]
    finally:
        await h.client.aclose()
        for closer in h.gateway.closers:
            await closer()
