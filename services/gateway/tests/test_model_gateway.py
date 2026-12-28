"""Models only through the platform's model gateway, by alias, with Studio's key (STU-13, PLT-41).

The add-on declares its model needs in the manifest (``exposes[].models.needs``);
the core makes Studio's own key for exactly these aliases. Every request the
gateway sends (builder from a description, builder chat, an app's
``llm.chat``) is recorded here in the recording format of the kit's test model
and checked against the rules of the kit's model suite (M-03): only the routes
of the model gateway, only declared aliases, only the request features the
gateway unifies. The recording is also written to
``dist/conformance/model-recording.ndjson`` for ``papaia-kit conformance
model``, which the vendored kit release does not ship yet.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
import yaml
from gateway_testkit import (
    PUBLIC_URL,
    FakeControlPlane,
    Harness,
    build_harness,
    bundle_doc,
    default_identity,
    manifest_dict,
)

from papaia_studio_core.classes import DataClass
from papaia_studio_core.qualification import EvidenceSource, QualificationLevel
from papaia_studio_gateway.builder import BuilderSettings
from papaia_studio_gateway.controlplane import LlmBackendConfig
from papaia_studio_gateway.llm import LlmProxy, MemoryBudgetLedger
from papaia_studio_gateway.messages import message
from papaia_studio_gateway.secrets import SecretResolver
from papaia_studio_gateway.web import CSRF_HEADER

ROOT = Path(__file__).resolve().parents[3]
RECORDING = ROOT / "dist" / "conformance" / "model-recording.ndjson"
ADDON = ROOT / "deploy" / "papaia-addon"
GATEWAY = "http://model-gateway:4000/v1"
#: Studio's module key as the core writes it (`PAPAIA_MODEL_KEY`); a test value.
MODULE_KEY = "sk-module-papaia-studio-test"
KEY_ENV = "PAPAIA_STUDIO_SECRET_LITELLM"
SCREENS = {
    "version": 1,
    "sources": {"orders": {"kind": "view", "view": "open-orders"}},
    "screens": [
        {
            "id": "main",
            "title": "Offene Bestellungen",
            "blocks": [{"id": "list", "type": "table", "source": "orders"}],
        }
    ],
}


#: M-03: the request fields the model gateway unifies across providers.
ALLOWED_FIELDS = frozenset(
    {"model", "messages", "temperature", "top_p", "max_tokens", "stop", "stream", "tools",
     "tool_choice", "response_format", "n"}
)  # fmt: skip
ROUTES = {("POST", "/v1/chat/completions"), ("GET", "/v1/models")}
ROLES = {"system", "user", "assistant", "tool"}


def _needs() -> dict[str, frozenset[str]]:
    """Alias -> declared features, over every entry of the add-on manifest."""
    manifest = yaml.safe_load((ADDON / "papaia-app.yaml").read_text("utf-8"))
    return {
        need["alias"]: frozenset(need["features"])
        for entry in manifest.get("exposes", [])
        for need in entry.get("models", {}).get("needs", [])
    }


def _problems(row: dict[str, Any], needs: dict[str, frozenset[str]]) -> list[str]:
    """What the kit's model suite would refuse in one recorded request."""
    if (row["method"], row["path"]) not in ROUTES:
        return [f"route {row['method']} {row['path']}"]
    body = row["body"]
    if row["path"] == "/v1/models":
        return []
    problems = [f"field {name}" for name in sorted(set(body) - ALLOWED_FIELDS)]
    alias = body.get("model")
    if alias not in needs:
        return [*problems, f"model {alias!r} is not a declared alias"]
    used = {"tools"} if "tools" in body else set()
    response_format = body.get("response_format")
    if isinstance(response_format, dict):
        used.add(str(response_format.get("type")))
    if body.get("stream") is True:
        used.add("stream")
    problems += [f"feature {f} not declared for {alias}" for f in sorted(used - needs[alias])]
    if body.get("n", 1) != 1:
        problems.append("n must be 1")
    for entry in body["messages"]:
        if entry.get("role") not in ROLES or not isinstance(entry.get("content"), str):
            problems.append(f"entry {entry.get('role')!r}")
    return problems


def _seed_catalog() -> dict[str, Any]:
    documents = yaml.safe_load_all(
        (ADDON / "integration" / "papaia-studio" / "llm-catalog.yaml").read_text("utf-8")
    )
    (backend,) = [d for d in documents if d and d.get("kind") == "LlmBackend"]
    return dict(backend["spec"])


def _llm_models() -> list[dict[str, Any]]:
    """The tenant's catalog as the seed of the add-on creates it at start-up."""
    folder = ADDON / "integration" / "papaia-studio" / "seed" / "default" / "llm-models"
    return [yaml.safe_load(path.read_text("utf-8")) for path in sorted(folder.glob("*.yaml"))]


def _builder_alias() -> str:
    compose = yaml.safe_load((ADDON / "docker-compose.yml").read_text("utf-8"))
    env = compose["services"]["papaia-studio-gateway"]["environment"]
    return str(env["PAPAIA_STUDIO_BUILDER_LLM_ALIAS"])


class Recorder:
    """Answers like the model gateway and records like the kit's test model."""

    def __init__(self, listed: tuple[str, ...]) -> None:
        self.rows: list[dict[str, Any]] = []
        self.listed = listed
        self.answers: list[str] = []

    def _record(self, request: httpx.Request, body: Any, status: int) -> None:
        key = request.headers.get("authorization", "").removeprefix("Bearer ")
        self.rows.append(
            {
                "seq": len(self.rows) + 1,
                "at": datetime.now(UTC).isoformat(),
                "method": request.method,
                "path": request.url.path,
                "key_id": "sha256:" + hashlib.sha256(key.encode()).hexdigest()[:16],
                "headers": {"content-type": request.headers.get("content-type", "")},
                "body": body,
                "mode": "normal",
                "status": status,
            }
        )
        assert key == MODULE_KEY, "every call carries Studio's module key"

    def chat(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self._record(request, body, 200)
        content = self.answers.pop(0) if self.answers else json.dumps(SCREENS)
        return httpx.Response(
            200,
            json={
                "model": body["model"],
                "choices": [
                    {"message": {"role": "assistant", "content": content}, "finish_reason": "stop"}
                ],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            },
        )

    def models(self, request: httpx.Request) -> httpx.Response:
        self._record(request, None, 200)
        return httpx.Response(
            200,
            json={"object": "list", "data": [{"id": a, "object": "model"} for a in self.listed]},
        )

    def mount(self, router: respx.MockRouter) -> None:
        router.post(f"{GATEWAY}/chat/completions").mock(side_effect=self.chat)
        router.get(f"{GATEWAY}/models").mock(side_effect=self.models)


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
async def gateway(control_plane: FakeControlPlane) -> AsyncIterator[Harness]:
    doc = bundle_doc(llm_models=_llm_models())
    control_plane.bundle = doc
    manifest = manifest_dict()
    manifest["spec"].pop("store", None)
    control_plane.draft_files = {
        "papaia-studio.yaml": json.dumps(manifest).encode(),
        "index.html": b"<h1>Orders</h1>",
    }
    h = build_harness(
        control_plane,
        builder=BuilderSettings(url=None, alias=_builder_alias()),
        environ={KEY_ENV: MODULE_KEY},
    )
    await h.gateway.state.poll_once()
    yield h
    await h.client.aclose()
    for closer in h.gateway.closers:
        await closer()


async def _post(h: Harness, path: str, body: dict[str, Any]) -> httpx.Response:
    return await h.client.post(path, json=body, headers={CSRF_HEADER: h.csrf, "Origin": PUBLIC_URL})


def test_the_manifest_declares_exactly_the_aliases_studio_calls() -> None:
    needs = _needs()
    spec = _seed_catalog()
    # A name the operator may give a model for documents (ADR-0110); no seed entry uses it.
    assert set(needs) == {"papaia-chat", "papaia-structured", "papaia-documents"}
    del needs["papaia-documents"]
    # The catalog maps each alias onto the gateway alias of the same name: no model
    # or provider name, no alias the manifest does not declare.
    assert spec["models"] == {alias: alias for alias in needs}
    assert spec["base_url"] == GATEWAY
    assert spec["credential_ref"] == f"env:{KEY_ENV}"
    assert _builder_alias() in needs
    assert {m["alias"] for m in _llm_models()} == set(needs)
    assert "json_schema" in needs["papaia-structured"]


async def test_every_model_request_follows_the_model_suite_rules(gateway: Harness) -> None:
    h = gateway
    recorder = Recorder(listed=("papaia-chat", "papaia-structured"))
    await h.login(_identity())
    with respx.mock(assert_all_called=False) as router:
        recorder.mount(router)
        router.route(host="model-gateway").pass_through()
        screens = await _post(h, "/gw/v1/builder/screens", {"description": "Offene Bestellungen"})
        assert screens.status_code == 200, screens.text
        recorder.answers.append(json.dumps({"reply": "Fertig.", "changes": []}))
        chat = await _post(
            h,
            "/gw/v1/builder/chat",
            {"app_id": "a1", "draft_id": "main", "messages": [{"role": "user", "content": "Hi"}]},
        )
        assert chat.status_code == 200, chat.text
        # An app's llm.chat: the proxy behind the SDK method, with JSON output.
        recorder.answers.append('{"ok": true}')
        proxy = LlmProxy(
            httpx.AsyncClient(),
            SecretResolver({KEY_ENV: MODULE_KEY}),
            MemoryBudgetLedger(),
            max_tokens=512,
            timeout=10,
        )
        (chat_model,) = [m for m in _llm_models() if m["alias"] == "papaia-chat"]
        result, _ = await proxy.chat(
            LlmBackendConfig.model_validate(chat_model["backends"][0]),
            alias="papaia-chat",
            data_class=DataClass.INTERNAL,
            system_prompts=["Answer briefly."],
            messages=[{"role": "user", "content": "Status?"}],
            opts={"response_format": "json", "temperature": 0.1},
        )
        assert result["model"] == "papaia-chat"
    chats = [r for r in recorder.rows if r["path"] == "/v1/chat/completions"]
    assert {r["body"]["model"] for r in chats} == {"papaia-chat", "papaia-structured"}
    assert {r["key_id"] for r in recorder.rows} == {
        "sha256:" + hashlib.sha256(MODULE_KEY.encode()).hexdigest()[:16]
    }
    needs = _needs()
    failures = {r["seq"]: p for r in recorder.rows if (p := _problems(r, needs))}
    assert failures == {}
    RECORDING.parent.mkdir(parents=True, exist_ok=True)
    RECORDING.write_text("".join(json.dumps(r) + "\n" for r in recorder.rows), "utf-8")


def test_the_check_refuses_what_the_model_suite_refuses() -> None:
    needs = _needs()
    row = {"method": "POST", "path": "/v1/chat/completions"}
    ok = {"model": "papaia-chat", "messages": [{"role": "user", "content": "x"}]}
    assert _problems({**row, "body": ok}, needs) == []
    assert _problems({**row, "path": "/v1/embeddings", "body": ok}, needs)
    assert _problems({**row, "body": {**ok, "model": "vendor-model"}}, needs)
    assert _problems({**row, "body": {**ok, "user": "anna"}}, needs)
    assert _problems({**row, "body": {**ok, "stream": True}}, needs)
    schema = {"type": "json_schema", "json_schema": {"name": "x", "schema": {}}}
    assert _problems({**row, "body": {**ok, "response_format": schema}}, needs)
    assert (
        _problems(
            {**row, "body": {**ok, "model": "papaia-structured", "response_format": schema}}, needs
        )
        == []
    )


async def test_without_a_model_the_builder_says_so_and_sends_nothing(gateway: Harness) -> None:
    """STU-13-A2: blocks and templates work; "from description" names the missing model."""
    h = gateway
    recorder = Recorder(listed=())
    await h.login(_identity())
    with respx.mock(assert_all_called=False) as router:
        recorder.mount(router)
        status = await h.client.get("/gw/v1/builder/status")
        response = await _post(h, "/gw/v1/builder/screens", {"description": "Bestellungen"})
    assert status.status_code == 200
    assert status.json() == {"available": False}
    assert response.status_code == 503
    body = response.json()
    assert body["code"] == "builder_unavailable"
    assert body["detail"] == message("gateway.builder_unavailable", "de")
    assert body["detail"].startswith("Kein Modell eingerichtet.")
    assert "Verwaltung" in body["detail"]
    assert not [r for r in recorder.rows if r["path"] == "/v1/chat/completions"]


async def test_with_a_model_the_status_says_available(gateway: Harness) -> None:
    h = gateway
    recorder = Recorder(listed=("papaia-chat", "papaia-structured"))
    await h.login(_identity())
    with respx.mock(assert_all_called=False) as router:
        recorder.mount(router)
        status = await h.client.get("/gw/v1/builder/status")
    assert status.json() == {"available": True}


async def test_an_invalid_draft_is_not_stored_and_says_it_did_not_work(gateway: Harness) -> None:
    """STU-13-A4: a model answer that is no valid app: nothing saved, a plain message."""
    h = gateway
    recorder = Recorder(listed=("papaia-chat", "papaia-structured"))
    recorder.answers.extend(['{"version": 7, "screens": "nonsense"}'] * 6)
    await h.login(_identity())
    with respx.mock(assert_all_called=False) as router:
        recorder.mount(router)
        response = await _post(h, "/gw/v1/builder/screens", {"description": "Bestellungen"})
    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "builder_invalid_output"
    assert body["detail"].startswith("Das hat nicht geklappt.")
    assert "Bausteinen" in body["detail"]  # building on by hand stays open
    assert h.control_plane.commits == []


async def test_an_unreachable_model_gateway_gives_a_text(gateway: Harness) -> None:
    """No error without a text (STU-13-A2): the gateway names the missing model gateway."""
    h = gateway
    await h.login(_identity())
    with respx.mock(assert_all_called=False) as router:
        router.get(f"{GATEWAY}/models").mock(side_effect=httpx.ConnectError("refused"))
        router.post(f"{GATEWAY}/chat/completions").mock(side_effect=httpx.ConnectError("refused"))
        response = await _post(h, "/gw/v1/builder/screens", {"description": "Bestellungen"})
    assert response.status_code == 502
    body = response.json()
    assert body["code"] == "builder_backend_error"
    assert body["detail"] == message("gateway.builder_backend_error", "de")
    assert body["detail"].startswith("Modell nicht verfügbar.")
