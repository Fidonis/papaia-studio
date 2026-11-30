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
from papaia_studio_core.screens import validate_screens
from papaia_studio_gateway.builder import BuilderSettings
from papaia_studio_gateway.builder_screens import summarize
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
