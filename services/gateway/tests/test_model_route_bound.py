"""Model routes bounded by the class of their alias in the platform catalog (STU-04-A3).

The core publishes the class of each model gateway alias in the block
``models`` of ``platform/services.json``. Studio's own LLM catalog can only
lower it: the effective class of a backend is min(backend class, catalog
class of its route), and every catalog value the gateway cannot read with
certainty closes the route. The catalog here is the platform's golden file
(``packages/core/tests/fixtures/platform-catalog``) with the class under test.
"""

from __future__ import annotations

import copy
import json
import os
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
from gateway_testkit import (
    APP_ID,
    RELEASE_ID,
    SLUG,
    TENANT,
    FakeControlPlane,
    Harness,
    McpFixture,
    build_harness,
)
from papaia_kit import contract_dir
from papaia_kit.catalog import (
    ServicesReader,
    content_hash,
    parse_services,
    visible_modules,
)

from papaia_studio_core.classes import DataClass
from papaia_studio_core.model_routes import PlatformRoutes, RouteProblem
from papaia_studio_gateway.builder import BuilderError, BuilderService, BuilderSettings
from papaia_studio_gateway.controlplane import PolicyBundle
from papaia_studio_gateway.model_routes import ModelRoutes
from papaia_studio_gateway.platform_audit import MemoryAuditRecorder

ROOT = Path(__file__).resolve().parents[3]
GOLDEN = ROOT / "packages/core/tests/fixtures/platform-catalog/core-gateway.services.json"
REFERENCE = contract_dir() / "shell" / "inputs" / "rs-anna-de-light.json"
LLM = "https://llm-local.example.com/v1/chat/completions"
CANARY = "CANARY-7f3a-route-bound"


def _golden() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(GOLDEN.read_text("utf-8"))
    return data


def _with_chat_class(value: Any) -> dict[str, Any]:
    document = _golden()
    for model in document["models"]:
        if model["alias"] == "papaia-chat":
            model["max_class"] = value
    return document


class Clock:
    """Monotonic time the test moves on by hand (the reader's 30 s interval)."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class CatalogFile:
    """``platform/services.json`` as the core writes it: replaced by a rename."""

    def __init__(self, folder: Path) -> None:
        self.path = folder / "services.json"
        self._count = 0

    def write(self, content: dict[str, Any] | bytes) -> None:
        self._count += 1
        data = content if isinstance(content, bytes) else json.dumps(content).encode("utf-8")
        tmp = self.path.with_name(f".services.{self._count}.tmp")
        tmp.write_bytes(data)
        os.replace(tmp, self.path)


def _bundle_route(control_plane: FakeControlPlane, max_class: str) -> None:
    """Studio's alias ``default``: one local backend on the platform route ``papaia-chat``."""
    control_plane.bundle["llm_models"][0]["backends"] = [
        {
            "id": "papaia-gateway",
            "base_url": "https://llm-local.example.com/v1",
            "model": "papaia-chat",
            "location": "local",
            "max_class": max_class,
        }
    ]


def _completion() -> dict[str, Any]:
    return {
        "choices": [{"message": {"role": "assistant", "content": "ok"}}],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1},
    }


def _error(response: httpx.Response) -> dict[str, Any]:
    body = response.json()
    assert body["ok"] is False, body
    return dict(body["error"])


async def _read_source(harness: Harness, data_class: str) -> None:
    """The app reads ``hr/list_staff``, classed ``data_class``: the frame label rises."""
    for item in harness.control_plane.bundle["connectors"]:
        if item["id"] == "hr":
            for tool in item["tools"]:
                if tool["name"] == "list_staff":
                    tool["data_class"] = data_class
    harness.reload_bundle()
    served = await harness.rpc("data.call", {"connector": "hr", "tool": "list_staff", "args": {}})
    assert served.json()["ok"] is True, served.text
    assert (await harness.label()).data_class is DataClass(data_class)


async def _chat(harness: Harness) -> httpx.Response:
    return await harness.rpc(
        "llm.chat",
        {"model": "default", "messages": [{"role": "user", "content": f"summarise {CANARY}"}]},
    )


def _audit(harness: Harness) -> list[dict[str, Any]]:
    recorder = harness.gateway.rpc.audit
    assert isinstance(recorder, MemoryAuditRecorder)
    return [e for e in recorder.events if e.get("catalog_id") == "studio.llm"]


def _sent(route: respx.Route) -> list[str]:
    return [call.request.content.decode("utf-8") for call in route.calls]


Factory = Callable[..., AsyncIterator[Harness]]


@pytest.fixture
def catalog(tmp_path: Path) -> CatalogFile:
    return CatalogFile(tmp_path)


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
async def bounded(
    control_plane: FakeControlPlane, mcp_fixture: McpFixture, catalog: CatalogFile, clock: Clock
) -> AsyncIterator[Harness]:
    """The gateway of the papaia stack: the catalog bounds every model route."""
    release = control_plane.releases[(TENANT, SLUG, RELEASE_ID)]
    release["tool_pins"] = {"hr/list_staff": mcp_fixture.pins["list_staff"]}
    _bundle_route(control_plane, "confidential")
    routes = ModelRoutes(ServicesReader(catalog.path, clock=clock))
    h = build_harness(control_plane, mcp=mcp_fixture, model_routes=routes)
    await h.gateway.state.poll_once()
    yield h
    await h.client.aclose()


# ---------------------------------------------------------------------------
# STU-04-A3 end to end
# ---------------------------------------------------------------------------


@respx.mock
async def test_stu04_a3_confidential_data_never_reaches_an_internal_route(
    bounded: Harness, catalog: CatalogFile
) -> None:
    """Catalog ``papaia-chat`` internal, Studio's backend confidential: refused, nothing sent."""
    catalog.write(_with_chat_class("internal"))
    model = respx.post(LLM).mock(return_value=httpx.Response(200, json=_completion()))
    await bounded.login()
    await _read_source(bounded, "confidential")
    error = _error(await _chat(bounded))
    assert error["code"] == "data_class"
    assert "class_policy" in error["reason_codes"]
    assert model.call_count == 0
    assert not [body for body in _sent(model) if CANARY in body]
    (row,) = _audit(bounded)
    assert row["result"] == "denied"
    assert row["effect"] == "send"
    assert row["object_ref"] == {"type": "model_alias", "id": "default"}
    assert row["data_class"] == "confidential"
    assert row["error_code"] == "class_policy.internal.confidential"
    assert row["context"] == {"app": APP_ID}
    assert CANARY not in json.dumps(row)


@respx.mock
async def test_stu04_a3_the_same_app_with_internal_data_is_answered(
    bounded: Harness, catalog: CatalogFile
) -> None:
    catalog.write(_with_chat_class("internal"))
    model = respx.post(LLM).mock(return_value=httpx.Response(200, json=_completion()))
    await bounded.login()
    await _read_source(bounded, "internal")
    answer = await _chat(bounded)
    assert answer.json()["ok"] is True, answer.text
    assert model.call_count == 1
    assert [body for body in _sent(model) if CANARY in body]
    assert _audit(bounded) == []


@respx.mock
async def test_studio_can_lower_the_catalog_class_never_raise_it(
    bounded: Harness, catalog: CatalogFile
) -> None:
    """Catalog confidential, Studio's backend internal: the lower class counts."""
    catalog.write(_with_chat_class("confidential"))
    _bundle_route(bounded.control_plane, "internal")
    bounded.reload_bundle()
    model = respx.post(LLM).mock(return_value=httpx.Response(200, json=_completion()))
    await bounded.login()
    await _read_source(bounded, "personal")
    error = _error(await _chat(bounded))
    assert "class_policy" in error["reason_codes"]
    assert model.call_count == 0
    (row,) = _audit(bounded)
    assert row["error_code"] == "class_policy.confidential.internal"


# ---------------------------------------------------------------------------
# Fail closed: every catalog value that cannot be read with certainty
# ---------------------------------------------------------------------------


def _without_models() -> dict[str, Any]:
    document = _golden()
    del document["models"]
    return document


def _empty_models() -> dict[str, Any]:
    return {**_golden(), "models": []}


def _without_class() -> dict[str, Any]:
    document = _golden()
    for model in document["models"]:
        if model["alias"] == "papaia-chat":
            del model["max_class"]
    return document


def _without_alias() -> dict[str, Any]:
    document = _golden()
    document["models"] = [m for m in document["models"] if m["alias"] != "papaia-chat"]
    return document


def _unknown_field() -> dict[str, Any]:
    document = _golden()
    document["models"][0]["unexpected"] = True
    return document


CLOSED: dict[str, Callable[[], dict[str, Any] | bytes | None]] = {
    "models-empty": _empty_models,
    "models-missing": _without_models,
    "alias-without-max-class": _without_class,
    "class-bogus": lambda: _with_chat_class("bogus"),
    "class-empty": lambda: _with_chat_class(""),
    "class-wrong-case": lambda: _with_chat_class("Confidential"),
    "alias-missing": _without_alias,
    "file-missing": lambda: None,
    "file-not-json": lambda: b"{not json",
    "file-against-the-kit-schema": _unknown_field,
}


@pytest.mark.parametrize("case", sorted(CLOSED))
@respx.mock
async def test_every_unreadable_catalog_value_closes_the_route(
    bounded: Harness, catalog: CatalogFile, case: str
) -> None:
    """Even public data gets no model call; one audit row, never the backend value alone."""
    content = CLOSED[case]()
    if content is not None:
        catalog.write(content)
    model = respx.post(LLM).mock(return_value=httpx.Response(200, json=_completion()))
    await bounded.login()
    error = _error(await _chat(bounded))
    assert error["code"] == "data_class"
    assert "class_policy" in error["reason_codes"]
    assert model.call_count == 0
    (row,) = _audit(bounded)
    assert row["result"] == "denied"
    assert row["data_class"] == "public"
    assert row["error_code"] == "class_policy.none.confidential"
    assert CANARY not in json.dumps(row)


@respx.mock
async def test_an_invalid_catalog_does_not_keep_the_last_valid_class(
    bounded: Harness, catalog: CatalogFile, clock: Clock
) -> None:
    """The kit's reader keeps the last valid version; for a route class that would fail open."""
    catalog.write(_with_chat_class("confidential"))
    model = respx.post(LLM).mock(return_value=httpx.Response(200, json=_completion()))
    await bounded.login()
    assert (await _chat(bounded)).json()["ok"] is True
    catalog.write(b"{not json")
    clock.now += 30
    assert "class_policy" in _error(await _chat(bounded))["reason_codes"]
    assert model.call_count == 1


# ---------------------------------------------------------------------------
# Refresh without a restart
# ---------------------------------------------------------------------------


@respx.mock
async def test_a_lowered_class_applies_after_the_next_read_interval(
    bounded: Harness, catalog: CatalogFile, clock: Clock
) -> None:
    catalog.write(_with_chat_class("confidential"))
    model = respx.post(LLM).mock(return_value=httpx.Response(200, json=_completion()))
    await bounded.login()
    await _read_source(bounded, "confidential")
    assert (await _chat(bounded)).json()["ok"] is True
    assert model.call_count == 1
    catalog.write(_with_chat_class("internal"))
    clock.now += 29  # still inside the read interval: the version read before counts
    assert (await _chat(bounded)).json()["ok"] is True
    clock.now += 1
    error = _error(await _chat(bounded))
    assert "class_policy" in error["reason_codes"]
    assert model.call_count == 2
    assert _audit(bounded)[-1]["error_code"] == "class_policy.internal.confidential"


# ---------------------------------------------------------------------------
# Stand-alone, explain and builder
# ---------------------------------------------------------------------------


@respx.mock
async def test_stand_alone_studio_keeps_its_own_catalog(
    control_plane: FakeControlPlane, mcp_fixture: McpFixture
) -> None:
    """Without a platform catalog there is no route class: the backend decides, no row."""
    release = control_plane.releases[(TENANT, SLUG, RELEASE_ID)]
    release["tool_pins"] = {"hr/list_staff": mcp_fixture.pins["list_staff"]}
    _bundle_route(control_plane, "confidential")
    h = build_harness(control_plane, mcp=mcp_fixture)
    await h.gateway.state.poll_once()
    try:
        model = respx.post(LLM).mock(return_value=httpx.Response(200, json=_completion()))
        await h.login()
        await _read_source(h, "confidential")
        assert (await _chat(h)).json()["ok"] is True
        assert model.call_count == 1
        assert _audit(h) == []
    finally:
        await h.client.aclose()


def _policy_bundle(control_plane: FakeControlPlane) -> PolicyBundle:
    return PolicyBundle.model_validate(copy.deepcopy(control_plane.bundle))


def test_the_policy_catalog_carries_the_bounded_class(control_plane: FakeControlPlane) -> None:
    _bundle_route(control_plane, "confidential")
    bundle = _policy_bundle(control_plane)
    internal = PlatformRoutes.from_catalog(_with_chat_class("internal"))
    entry = bundle.catalog(routes=internal).llm_models["default"]
    assert entry.max_class is DataClass.INTERNAL
    assert not entry.closed
    closed = bundle.catalog(routes=PlatformRoutes.closed(RouteProblem.CATALOG_ABSENT))
    assert closed.llm_models["default"].closed
    assert bundle.catalog().llm_models["default"].max_class is DataClass.CONFIDENTIAL


def test_the_builder_gets_no_backend_on_a_closed_route(
    control_plane: FakeControlPlane, tmp_path: Path
) -> None:
    _bundle_route(control_plane, "confidential")
    bundle = _policy_bundle(control_plane)
    settings = BuilderSettings(url=None, alias="default")
    reader = ServicesReader(tmp_path / "services.json")
    closed = BuilderService(httpx.AsyncClient(), settings, None, ModelRoutes(reader))
    with pytest.raises(BuilderError):
        closed.backend(bundle)
    assert not closed.available(bundle)
    CatalogFile(tmp_path).write(_with_chat_class("internal"))
    reader.refresh()
    assert closed.backend(bundle).model == "papaia-chat"


def test_model_routes_report_the_reader_state(tmp_path: Path) -> None:
    assert ModelRoutes(None).current() is None
    assert not ModelRoutes(None).bounded
    file = CatalogFile(tmp_path)
    routes = ModelRoutes(ServicesReader(file.path))
    assert routes.bounded
    current = routes.current()
    assert current is not None and current.problem is RouteProblem.CATALOG_ABSENT
    file.write(b"[]")
    invalid = ModelRoutes(ServicesReader(file.path)).current()
    assert invalid is not None and invalid.problem is RouteProblem.CATALOG_INVALID
    file.write(_golden())
    valid = ModelRoutes(ServicesReader(file.path)).current()
    assert valid is not None
    assert valid.ceiling("papaia-chat").catalog_class is DataClass.CONFIDENTIAL


# ---------------------------------------------------------------------------
# A catalog of the current contract: widgets, free model names, a lowered class
# ---------------------------------------------------------------------------


def _current_contract() -> dict[str, Any]:
    """The golden catalog plus what kit 0.4 allows; an older reader refuses the whole file."""
    document = _golden()
    document["models"].append(
        {
            "alias": "house-model-large",
            "features": ["chat", "stream"],
            "context": 8192,
            "max_class": "internal",
            "test_backend": False,
        }
    )
    entry: dict[str, Any] = {
        "id": "archive.documents",
        "provider": "archive",
        "version": "1.0.0",
        "kind": "mcp",
        "state": "running",
        "trust": "addon",
        "title": {"de": "Archiv", "en": "Archive"},
        "address": "http://archive-mcp:8000/mcp",
        "audience": "mcp-archive",
        "identity": ["person"],
        "operations": [
            {
                "name": "count_inbox",
                "version": 1,
                "title": {"de": "Eingang zählen", "en": "Count the inbox"},
                "via": "tools",
                "effect": "read",
                "retry": "safe",
                "input_schema": {"type": "object"},
                "output_schema": {"type": "object"},
                "data_class_max": "internal",
                "data_class_declared": "confidential",
                "rights_check": "server",
            }
        ],
        "widgets": [
            {
                "id": "inbox",
                "title": {"de": "Eingang", "en": "Inbox"},
                "operation": "count_inbox",
                "input": {},
                "content_type": "count",
                "refresh": 300,
                "visible_for_roles": ["archive-user"],
            }
        ],
    }
    entry["content_hash"] = content_hash(entry)
    document["services"].append(entry)
    return document


@respx.mock
async def test_widgets_free_model_names_and_a_declared_class_keep_the_routes_open(
    bounded: Harness, catalog: CatalogFile
) -> None:
    catalog.write(_current_contract())
    model = respx.post(LLM).mock(return_value=httpx.Response(200, json=_completion()))
    await bounded.login()
    assert (await _chat(bounded)).json()["ok"] is True
    assert model.call_count == 1
    current = ModelRoutes(ServicesReader(catalog.path)).current()
    assert current is not None and current.problem is None
    assert current.ceiling("house-model-large").catalog_class is DataClass.INTERNAL


def test_switcher_rows_do_not_change_with_the_current_contract() -> None:
    """The surfaces of a catalog are the same with and without the new entry."""
    doc = json.loads(REFERENCE.read_text(encoding="utf-8"))["catalog"]
    added = {**doc, "services": [*doc["services"], *_current_contract()["services"]]}
    before, after = (parse_services(json.dumps(d).encode()) for d in (doc, added))
    roles = {r for s in before.surfaces for r in s.data.get("visible_for_roles", ())}
    assert [s.id for s in visible_modules(after, roles)] == [
        s.id for s in visible_modules(before, roles)
    ]
    assert "work" in [s.id for s in visible_modules(after, roles)]
