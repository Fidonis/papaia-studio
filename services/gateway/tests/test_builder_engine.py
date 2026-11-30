"""Builder engine: prompt prefix, edits, context markers, constrained output, repair, grounding."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
from gateway_testkit import (
    PUBLIC_URL,
    FakeControlPlane,
    build_harness,
    bundle_doc,
    default_identity,
    manifest_dict,
)

from papaia_studio_core.principal import Principal
from papaia_studio_core.promptpack import rules_markdown
from papaia_studio_core.qualification import Evidence, EvidenceSource, QualificationLevel
from papaia_studio_gateway.builder import (
    MAX_CONTEXT_BYTES,
    MAX_PUT_EXISTING_BYTES,
    Backend,
    BuilderError,
    BuilderService,
    BuilderSettings,
    ChatMessage,
    Proposal,
    beyond_ceiling,
)
from papaia_studio_gateway.builder_grounding import ground, synthetic_rows, tokens
from papaia_studio_gateway.builder_prompt import (
    BLOCK_FORMAT,
    SDK_REFERENCE,
    code_system_prompt,
    screens_system_prompt,
)
from papaia_studio_gateway.controlplane import PolicyBundle
from papaia_studio_gateway.secrets import SecretResolver
from papaia_studio_gateway.web import CSRF_HEADER

LLM = "https://builder-llm.example.com/v1/chat/completions"
BACKEND = Backend(LLM, "builder-model", None, "builder-model")
REPO = Path(__file__).resolve().parents[3]
NOW = datetime(2026, 11, 17, tzinfo=UTC)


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


def _manifest() -> dict[str, Any]:
    manifest = manifest_dict()
    manifest["spec"]["permissions"] = []
    manifest["spec"]["visibility"] = {"reach": "private"}
    manifest["spec"].pop("store")
    return manifest


INDEX = (
    b'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Requests</title>'
    b'<link rel="stylesheet" href="app.css"></head><body><main id="app"></main>'
    b'<script type="module" src="app.js"></script></body></html>'
)
APP_JS = (
    b'import { studio } from "./vendor/papaia-studio-sdk/index.js";\n'
    b'const main = document.getElementById("app");\n'
    b'const title = document.createElement("h1");\n'
    b'title.textContent = "Requests";\n'
    b"main.append(title);\n"
)


def _files() -> dict[str, bytes]:
    return {
        "papaia-studio.yaml": json.dumps(_manifest()).encode(),
        "index.html": INDEX,
        "app.js": APP_JS,
        "app.css": b"h1 { color: black; }\n",
        "vendor/papaia-studio-sdk/index.js": b"export const studio = {};\n",
    }


def _service(**settings: Any) -> BuilderService:
    return BuilderService(httpx.AsyncClient(), BuilderSettings(url=LLM, **settings))


def _bundle() -> PolicyBundle:
    return PolicyBundle.model_validate(bundle_doc())


def _author(level: QualificationLevel | None = None) -> Principal:
    evidence = () if level is None else (Evidence(level, EvidenceSource.IDP_CLAIM, NOW),)
    return Principal(
        sub="u", tenant="default", groups=frozenset({"purchasing"}), qualifications=evidence
    )


# ---------------------------------------------------------------------------
# Fix 1: the system prompt carries the rules, the SDK and the block format
# ---------------------------------------------------------------------------


def test_system_prompt_is_a_stable_prefix_with_rules_sdk_and_blocks() -> None:
    prompt = code_system_prompt()
    assert rules_markdown("en") in prompt
    assert SDK_REFERENCE in prompt and BLOCK_FORMAT in prompt
    assert '"op": "edit"' in prompt and "not shown" in prompt
    # Nothing request-specific: identical across calls, no nonce.
    first = _service().prompt(files=_files(), schema={}, turns=[], open_path=None)
    second = _service().prompt(files=_files(), schema={}, turns=[], open_path=None)
    assert first.messages[0] == second.messages[0]
    assert first.nonce not in first.messages[0]["content"]
    assert "app.screens.json" in screens_system_prompt()
    assert '"$defs"' in screens_system_prompt()


def test_sdk_reference_names_only_methods_the_sdk_has() -> None:
    client = (REPO / "packages" / "sdk" / "src" / "client.ts").read_text(encoding="utf-8")
    calls = set(re.findall(r"studio\.(\w+)\.(\w+)\(", SDK_REFERENCE))
    assert len(calls) >= 15  # noqa: PLR2004
    for namespace, method in calls:
        assert re.search(rf"readonly {namespace}: \{{", client), namespace
        assert re.search(rf"\b{method}[<(]", client), f"{namespace}.{method}"


# ---------------------------------------------------------------------------
# Fix 2: search/replace edits, size rules and truncation
# ---------------------------------------------------------------------------


def _parse(changes: list[dict[str, Any]], shown: frozenset[str] | None = None) -> Proposal:
    files = _files()
    return BuilderService.parse(
        json.dumps({"reply": "ok", "changes": changes}),
        files=files,
        shown=shown if shown is not None else frozenset(files),
    )


def test_search_replace_edits_are_applied_to_the_draft_file() -> None:
    proposal = _parse(
        [
            {
                "path": "app.js",
                "op": "edit",
                "edits": [
                    {
                        "search": 'title.textContent = "Requests";',
                        "replace": 'title.textContent = "Orders";',
                    },
                    {
                        "search": "main.append(title);",
                        "replace": "main.append(title);\nmain.hidden = false;",
                    },
                ],
            }
        ]
    )
    assert not proposal.dropped
    change = proposal.changes[0]
    assert change.edited and change.op == "put"
    assert 'title.textContent = "Orders";' in (change.content or "")
    assert (change.content or "").endswith("main.hidden = false;\n")
    assert (change.content or "").startswith("import { studio }")  # rest untouched


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (
            {"path": "app.js", "op": "edit", "edits": [{"search": "nope", "replace": "x"}]},
            "edit_not_found",
        ),
        (
            {"path": "app.js", "op": "edit", "edits": [{"search": "title", "replace": "x"}]},
            "edit_ambiguous",
        ),
        ({"path": "app.js", "op": "edit", "edits": []}, "edits"),
        (
            {"path": "missing.js", "op": "edit", "edits": [{"search": "a", "replace": "b"}]},
            "unknown_file",
        ),
        ({"path": "vendor/papaia-studio-sdk/index.js", "op": "put", "content": "x"}, "vendored"),
        ({"path": "gone.js", "op": "delete"}, "unknown_file"),
    ],
)
def test_bad_edits_are_dropped_with_a_reason(change: dict[str, Any], reason: str) -> None:
    proposal = _parse([change])
    assert not proposal.changes
    assert proposal.dropped == [{"path": change["path"], "reason": reason}]


def test_whole_file_rewrites_only_for_new_or_tiny_files() -> None:
    files = {**_files(), "big.js": b"// x\n" * (MAX_PUT_EXISTING_BYTES // 4)}
    proposal = BuilderService.parse(
        json.dumps(
            {
                "reply": "ok",
                "changes": [
                    {"path": "big.js", "op": "put", "content": "// rewritten\n"},
                    {"path": "app.css", "op": "put", "content": "h1 { color: blue; }\n"},
                    {"path": "new.js", "op": "put", "content": "export {};\n"},
                ],
            }
        ),
        files=files,
        shown=frozenset(files),
    )
    assert [c.path for c in proposal.changes] == ["app.css", "new.js"]
    assert proposal.dropped == [{"path": "big.js", "reason": "rewrite_of_large_file"}]


@respx.mock
async def test_truncated_answer_is_reported_not_turned_into_a_reply() -> None:
    respx.post(LLM).mock(
        return_value=_answer('{"reply": "Here is the full app", "changes": [{"pa', "length")
    )
    service = _service()
    built = service.prompt(
        files=_files(), schema={}, turns=[ChatMessage("user", "x")], open_path=None
    )
    bundle = _bundle()
    proposal = await service.propose(
        built,
        backend=BACKEND,
        files=_files(),
        author=_author(),
        catalog=bundle.catalog(),
        preset=bundle.parsed_preset(),
        now=NOW,
    )
    assert proposal.truncated and not proposal.changes and not proposal.applicable
    assert proposal.reply == ""


def test_unreadable_json_is_flagged_as_malformed() -> None:
    proposal = BuilderService.parse('{"reply": "x", "changes": [')
    assert proposal.malformed and not proposal.changes
    assert not BuilderService.parse("Plain prose answer.").malformed


def test_default_max_tokens_leaves_room_for_proposals() -> None:
    from papaia_studio_gateway.config import Settings  # noqa: PLC0415

    assert BuilderSettings(url=None).max_tokens >= 16_384  # noqa: PLR2004
    assert Settings.model_fields["builder_llm_max_tokens"].default >= 16_384  # noqa: PLR2004


# ---------------------------------------------------------------------------
# Fix 3: files outside the context are marked and protected
# ---------------------------------------------------------------------------


def test_files_over_the_budget_are_marked_not_shown_and_cannot_be_overwritten() -> None:
    chunk = b"/* filler */\n" * 3_000  # ~39 KB each, below the per-file limit
    files = {**_files(), **{f"lib/part{i}.js": chunk for i in range(8)}}
    service = _service()
    built = service.prompt(files=files, schema={}, turns=[], open_path=None, nonce="n" * 32)
    context = built.messages[1]["content"]
    over = [p for p, r in built.hidden.items() if r == "context budget"]
    assert over, "some files must exceed the budget"
    for path in over:
        assert f"file {path} (not shown: context budget; do not edit or replace it)" in context
    assert sum(len(files[p]) for p in built.shown) <= MAX_CONTEXT_BYTES
    # Vendored files are summarised, never shown.
    assert "vendor/papaia-studio-sdk/ (1 files)" in context
    assert "export const studio" not in context
    target = over[0]
    proposal = BuilderService.parse(
        json.dumps(
            {
                "reply": "ok",
                "changes": [
                    {"path": target, "op": "put", "content": "x"},
                    {"path": "app.css", "op": "delete"},
                ],
            }
        ),
        files=files,
        shown=built.shown,
    )
    assert proposal.dropped == [{"path": target, "reason": "not_seen"}]
    assert [c.path for c in proposal.changes] == ["app.css"]


# ---------------------------------------------------------------------------
# Fix 4: constrained output with fallback
# ---------------------------------------------------------------------------


@respx.mock
async def test_json_schema_is_requested_and_falls_back_when_refused() -> None:
    route = respx.post(LLM).mock(
        side_effect=[
            httpx.Response(400, json={"error": "response_format json_schema not supported"}),
            _answer({"reply": "a", "changes": []}),
            _answer({"reply": "b", "changes": []}),
        ]
    )
    service = _service()
    schema = ("builder_proposal", {"type": "object"}, True)
    first = await service.complete(
        [{"role": "user", "content": "x"}], backend=BACKEND, schema=schema
    )
    assert first.mode == "json_object" and json.loads(first.text)["reply"] == "a"
    bodies = [json.loads(c.request.content) for c in route.calls]
    assert bodies[0]["response_format"]["type"] == "json_schema"
    assert bodies[0]["response_format"]["json_schema"]["strict"] is True
    assert bodies[1]["response_format"] == {"type": "json_object"}
    # The working mode is remembered for this endpoint.
    second = await service.complete(
        [{"role": "user", "content": "y"}], backend=BACKEND, schema=schema
    )
    assert second.mode == "json_object"
    assert json.loads(route.calls.last.request.content)["response_format"] == {
        "type": "json_object"
    }


@respx.mock
async def test_unconstrained_fallback_and_off_setting() -> None:
    route = respx.post(LLM).mock(
        side_effect=[
            httpx.Response(422),
            httpx.Response(400),
            _answer('```json\n{"reply": "c"}\n```'),
        ]
    )
    service = _service()
    done = await service.complete([], backend=BACKEND, schema=("s", {}, False))
    assert done.mode == "off" and "response_format" not in json.loads(
        route.calls.last.request.content
    )
    assert BuilderService.parse(done.text).reply == "c"
    off = _service(structured_output="off")
    respx.post(LLM).mock(return_value=_answer("{}"))
    await off.complete([], backend=BACKEND, schema=("s", {}, False))
    assert "response_format" not in json.loads(respx.calls.last.request.content)


@respx.mock
async def test_other_backend_errors_are_not_retried() -> None:
    route = respx.post(LLM).mock(return_value=httpx.Response(500))
    with pytest.raises(BuilderError, match="500"):
        await _service().complete([], backend=BACKEND, schema=("s", {}, True))
    assert route.call_count == 1


# ---------------------------------------------------------------------------
# Fix 6: repair loop
# ---------------------------------------------------------------------------


def _edit(search: str, replace: str) -> dict[str, Any]:
    return {"path": "app.js", "op": "edit", "edits": [{"search": search, "replace": replace}]}


@respx.mock
async def test_blocking_findings_go_back_to_the_model_once_then_fixed() -> None:
    bad = _edit("main.append(title);", 'main.append(title);\nconst r = await fetch("/api");')
    good = _edit(
        "main.append(title);",
        'main.append(title);\nconst r = await studio.data.view("open-orders");',
    )
    route = respx.post(LLM).mock(
        side_effect=[
            _answer({"reply": "v1", "changes": [bad]}),
            _answer({"reply": "v2", "changes": [good]}),
        ]
    )
    service = _service()
    built = service.prompt(
        files=_files(), schema={}, turns=[ChatMessage("user", "load orders")], open_path=None
    )
    bundle = _bundle()
    proposal = await service.propose(
        built,
        backend=BACKEND,
        files=_files(),
        author=_author(),
        catalog=bundle.catalog(),
        preset=bundle.parsed_preset(),
        now=NOW,
    )
    assert route.call_count == 2  # noqa: PLR2004
    assert proposal.reply == "v2" and proposal.repair_rounds == 1
    assert not proposal.blocking
    second = json.loads(route.calls.last.request.content)["messages"]
    assert second[-2]["role"] == "assistant" and "v1" in second[-2]["content"]
    feedback = second[-1]["content"]
    assert "js.network_api at app.js:6" in feedback
    assert "network requests" in feedback  # the plain message of the finding
    assert 'await fetch("/api")' in feedback  # the snippet


@respx.mock
async def test_repair_stops_after_the_configured_rounds() -> None:
    bad = _edit("main.append(title);", 'main.append(title);\nfetch("/x");')
    route = respx.post(LLM).mock(return_value=_answer({"reply": "again", "changes": [bad]}))
    service = _service(repair_rounds=2)
    built = service.prompt(files=_files(), schema={}, turns=[], open_path=None)
    bundle = _bundle()
    proposal = await service.propose(
        built,
        backend=BACKEND,
        files=_files(),
        author=_author(),
        catalog=bundle.catalog(),
        preset=bundle.parsed_preset(),
        now=NOW,
    )
    assert route.call_count == 3  # noqa: PLR2004 - first answer plus two repairs
    assert proposal.repair_rounds == 2 and proposal.blocking  # noqa: PLR2004


def test_repair_feedback_names_unapplied_edits_and_denied_scopes() -> None:
    proposal = Proposal(reply="", changes=[])
    proposal.dropped = [{"path": "app.js", "reason": "edit_not_found"}]
    proposal.denied_scopes = [{"scope": "tool:hr/list_staff:read", "reason": "user_forbidden"}]
    feedback = BuilderService.repair_feedback(proposal, _files())
    assert feedback is not None
    assert "app.js was not applied (edit_not_found)" in feedback
    assert "tool:hr/list_staff:read" in feedback
    assert BuilderService.repair_feedback(Proposal(reply=""), _files()) is None


# ---------------------------------------------------------------------------
# Block apps in the chat: the manifest is derived, not written
# ---------------------------------------------------------------------------


def test_screens_change_derives_the_manifest() -> None:
    screens = {
        "version": 1,
        "tables": [{"name": "notes", "columns": [{"name": "text", "type": "longtext"}]}],
        "screens": [
            {
                "id": "main",
                "title": "Notes",
                "blocks": [
                    {"id": "f", "type": "form", "table": "notes", "fields": [{"column": "text"}]}
                ],
            }
        ],
    }
    proposal = _parse([{"path": "app.screens.json", "op": "put", "content": json.dumps(screens)}])
    BuilderService.derive_block_manifest(proposal, _files())
    manifest = next(c for c in proposal.changes if c.path == "papaia-studio.yaml")
    assert manifest.derived
    assert "kind: store" in (manifest.content or "")
    assert "slug: purchase-requests" in (manifest.content or "") or "slug:" in (
        manifest.content or ""
    )
    broken = _parse([{"path": "app.screens.json", "op": "put", "content": '{"version": 2}'}])
    BuilderService.derive_block_manifest(broken, _files())
    assert broken.findings and broken.findings[0]["severity"] == "block"
    assert all(c.path != "papaia-studio.yaml" for c in broken.changes)


# ---------------------------------------------------------------------------
# Fix 5: grounding
# ---------------------------------------------------------------------------


def _grounding_bundle() -> PolicyBundle:
    doc = bundle_doc()
    doc["views"][0]["columns"] = ["region", "supplier", "orders", "total"]
    doc["views"][0]["params"] = {
        "region": {"type": "string", "required": True, "enum": ["north", "south"]}
    }
    doc["views"][2]["columns"] = ["name", "salary"]
    doc["views"].append(
        {
            "name": "stock-levels",
            "data_class": "internal",
            "source": "hr-api",
            "query": "/stock",
            "columns": ["item", "on_hand"],
            "column_classes": {"item": "confidential"},
        }
    )
    return PolicyBundle.model_validate(doc)


def _ceiling(bundle: PolicyBundle, author: Principal) -> Any:
    catalog = bundle.catalog()
    context = bundle.parsed_preset().author_context(NOW)
    return lambda scope: beyond_ceiling(scope, author, catalog, context)


def test_grounding_gives_typed_params_columns_and_synthetic_rows() -> None:
    bundle = _grounding_bundle()
    author = _author(QualificationLevel.Q2)
    options = {
        "views": [
            {
                "name": "open-orders",
                "purpose": "Open purchase orders per region",
                "columns": [
                    {"name": "total", "type": "decimal"},
                    {"name": "orders", "type": "integer"},
                ],
            }
        ],
        "connectors": [
            {
                "name": "docs",
                "tools": [
                    {
                        "name": "search_documents",
                        "description": "Full-text search",
                        "input_schema": {
                            "properties": {"query": {"type": "string"}},
                            "required": ["query"],
                        },
                    }
                ],
            }
        ],
    }
    result = ground(
        bundle,
        author,
        request="Offene Bestellungen je Lieferant",
        ceiling=_ceiling(bundle, author),
        options=options,
    )
    views = {v["view"]: v for v in result.views}
    orders = views["open-orders"]
    assert orders["purpose"] == "Open purchase orders per region"
    assert orders["params"] == [
        {"name": "region", "type": "string", "required": True, "enum": ["north", "south"]}
    ]
    types = {c["name"]: c["type"] for c in orders["columns"]}
    assert types == {"region": "text", "supplier": "text", "orders": "integer", "total": "decimal"}
    assert 1 <= len(orders["sample_rows"]) <= 5  # noqa: PLR2004
    assert set(orders["sample_rows"][0]) == {"region", "supplier", "orders", "total"}
    # Above internal: no sample rows, even synthetic ones (ADR-0008).
    assert "sample_rows" not in views["stock-levels"]
    tools = {t["tool"]: t for t in result.tools}
    assert tools["search_documents"]["input"]["required"] == ["query"]
    assert "list_staff" not in json.dumps(result.to_prompt())  # group-restricted
    text = json.dumps(result.to_prompt())
    assert "/orders" not in text and "hr.example.com" not in text


def test_grounding_hides_views_beyond_the_ceiling_and_ranks_top_k() -> None:
    bundle = _grounding_bundle()
    author = _author(QualificationLevel.Q2)
    result = ground(
        bundle, author, request="stock on hand", ceiling=_ceiling(bundle, author), top_k=1
    )
    names = [v["view"] for v in result.views] + result.other_views
    # Employee views need a qualification the author lacks: not offered, but known why.
    assert "staff-list" not in names and "absence-stats" not in names
    assert result.unavailable_views == {
        "staff-list": "qualification_required",
        "absence-stats": "qualification_required",
    }
    baseline = ground(bundle, _author(), request="x", ceiling=_ceiling(bundle, _author()))
    assert not baseline.allowed_views  # views start at Q2
    assert result.views[0]["view"] == "stock-levels"
    assert result.other_views == ["open-orders"]
    assert set(result.allowed_views) == {"open-orders", "stock-levels"}


def test_grounding_prefers_draft_fixture_rows() -> None:
    bundle = _grounding_bundle()
    author = _author(QualificationLevel.Q2)
    rows = [{"region": "north", "supplier": "Example Ltd", "orders": 4, "total": 10.5}] * 8
    fixtures = {
        "fixtures/gateway.json": json.dumps(
            {"views": {"open-orders": {"result": {"rows": rows}}}}
        ).encode()
    }
    result = ground(
        bundle, author, request="orders", ceiling=_ceiling(bundle, author), files=fixtures
    )
    assert result.allowed_views["open-orders"]["sample_rows"] == rows[:5]


def test_synthetic_rows_are_deterministic_and_typed() -> None:
    columns = [{"name": "due_date"}, {"name": "amount"}, {"name": "done"}, {"name": "customer"}]
    rows = synthetic_rows("v", columns)
    assert rows == synthetic_rows("v", columns)
    assert re.match(r"\d{4}-\d{2}-\d{2}$", rows[0]["due_date"])
    assert isinstance(rows[0]["amount"], float) and rows[0]["done"] is True
    assert rows[1]["customer"] == "customer B"
    assert tokens("Offene Aufträge für die Region-Nord") == ["offene", "aufträge", "region", "nord"]


# ---------------------------------------------------------------------------
# Models from the LLM catalog
# ---------------------------------------------------------------------------


def test_builder_alias_routes_through_the_llm_catalog_for_internal_data() -> None:
    doc = bundle_doc()
    doc["llm_models"].append(
        {
            "alias": "builder",
            "backends": [
                {
                    "id": "us",
                    "base_url": "https://llm-us.example.com/v1",
                    "model": "us-model",
                    "location": "third_country",
                    "max_class": "confidential",
                },
                {
                    "id": "local",
                    "base_url": "https://llm-local.example.com/v1",
                    "model": "local-model",
                    "location": "local",
                    "max_class": "internal",
                    "api_key_ref": "env:PAPAIA_STUDIO_SECRET_BUILDER_KEY",
                },
            ],
        }
    )
    bundle = PolicyBundle.model_validate(doc)
    secrets = SecretResolver({"PAPAIA_STUDIO_SECRET_BUILDER_KEY": "k-local"})
    service = BuilderService(
        httpx.AsyncClient(), BuilderSettings(url=None, alias="builder"), secrets
    )
    backend = service.backend(bundle)
    assert backend.url in {
        "https://llm-local.example.com/v1/chat/completions",
        "https://llm-us.example.com/v1/chat/completions",
    }
    if backend.url.startswith("https://llm-local"):
        assert backend.api_key == "k-local" and backend.model == "local-model"
    assert backend.label == "builder"
    # Without the alias in the tenant catalog and without a URL: not available.
    assert not service.available(_bundle())
    fallback = BuilderService(httpx.AsyncClient(), BuilderSettings(url=LLM, alias="missing"))
    assert fallback.backend(bundle).url == LLM


@respx.mock
async def test_chat_reports_truncation_to_the_author(control_plane: FakeControlPlane) -> None:
    control_plane.draft_files = _files()
    h = build_harness(control_plane, builder=BuilderSettings(url=LLM))
    respx.post(LLM).mock(return_value=_answer('{"reply": "x", "changes": [', "length"))
    await h.gateway.state.poll_once()
    try:
        await h.login(default_identity(locale="en"))
        response = await h.client.post(
            "/gw/v1/builder/chat",
            json={"app_id": "a1", "messages": [{"role": "user", "content": "rewrite everything"}]},
            headers={CSRF_HEADER: h.csrf, "Origin": PUBLIC_URL},
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["truncated"] is True and "proposal" not in body
        assert "cut off" in body["message"]["content"]
    finally:
        await h.client.aclose()
        for closer in h.gateway.closers:
            await closer()
