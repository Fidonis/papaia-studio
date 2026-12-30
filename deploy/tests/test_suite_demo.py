"""The suite demo overlay and its stand-ins stay test services.

Every template's customer case runs on it without a model, a speech model, a
wiki or papaia Flow (docker-compose.suite-demo.yml). In a deployment that would
look like working software, so nothing outside the test overlays may name the
stand-ins, none has a host port, and each refuses what the real one refuses.
"""

from __future__ import annotations

import importlib.util
import json
import sys
import time
from pathlib import Path
from types import ModuleType
from typing import Any

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from deploy_helpers import ADDON_DIR, COMPOSE_DIR, iter_services, load_yaml
from papaia_kit.catalog import parse_services
from starlette.testclient import TestClient

DEMO = COMPOSE_DIR / "docker-compose.suite-demo.yml"
SUITE = COMPOSE_DIR / "docker-compose.suite-test.yml"
SPEECH = COMPOSE_DIR / "docker-compose.speech-test.yml"
DOUBLE = COMPOSE_DIR / "suite-double"
CATALOG = DOUBLE / "catalog" / "default"
DICTATIONS = COMPOSE_DIR.parent.parent / "tests" / "document-check" / "dictations.json"
ISSUER = "https://studio.test"
KEY = ec.generate_private_key(ec.SECP256R1())


def _services(path: Path) -> dict[str, dict[str, Any]]:
    return dict(iter_services(load_yaml(path)))


def _load(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def wiki(monkeypatch: pytest.MonkeyPatch) -> tuple[ModuleType, TestClient]:
    monkeypatch.setenv("WIKI_GATEWAY_ISSUER", ISSUER)
    module = _load("wiki_stub", DOUBLE / "wiki.py")
    module._keys["k1"] = KEY.public_key()
    setattr(module, "_fetched", time.monotonic())  # noqa: B010 - the module is loaded from a path
    return module, TestClient(module.app)


def _sts(**claims: Any) -> dict[str, str]:
    now = int(time.time())
    body = {
        "iss": ISSUER,
        "aud": "wiki-stub",
        "sub": "p-1",
        "act": {"sub": "app:help"},
        "iat": now,
        "exp": now + 60,
        **claims,
    }
    token = jwt.encode(body, KEY, "ES256", headers={"kid": "k1", "typ": "JWT"})
    return {"Authorization": f"Bearer {token}"}


def _call(client: TestClient, question: str, headers: dict[str, str]) -> Any:
    message = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "answer_question", "arguments": {"question": question}},
    }
    return client.post("/mcp", json=message, headers=headers)


def test_only_the_test_overlays_know_the_stand_ins() -> None:
    chart = COMPOSE_DIR.parent / "helm"
    for path in [
        COMPOSE_DIR / "docker-compose.yml",
        ADDON_DIR / "docker-compose.yml",
        *(p for p in chart.rglob("*") if p.is_file()),
    ]:
        text = path.read_text(encoding="utf-8", errors="ignore")
        for name in ("wiki-stub", "suite-demo", "suite-pairing", "vision-stub"):
            assert name not in text, (path, name)


@pytest.mark.parametrize(
    ("path", "name"),
    [(DEMO, "wiki-stub"), (SUITE, "suite-pairing")],
)
def test_the_stand_ins_are_hardened_and_have_no_host_port(path: Path, name: str) -> None:
    service = _services(path)[name]
    assert service["profiles"] == ["dev"]
    assert "ports" not in service
    assert service["read_only"] is True
    assert service["cap_drop"] == ["ALL"]
    assert service["security_opt"] == ["no-new-privileges:true"]
    assert service["user"] == "10001:10001"
    assert service["deploy"]["resources"]["limits"]["memory"]


def test_the_wiki_is_reached_from_the_gateway_only() -> None:
    assert _services(DEMO)["wiki-stub"]["networks"] == ["connectors"]
    connector = load_yaml(CATALOG / "connectors" / "wiki.yaml")
    assert connector["url"] == "http://wiki-stub:8091/mcp"
    assert connector["auth_mode"] == "gateway_sts"
    assert connector["audience"] == _services(DEMO)["wiki-stub"]["environment"]["WIKI_AUDIENCE"]


def test_the_pairing_runs_once_before_the_gateway_and_reaches_only_the_identity_provider() -> None:
    suite = _services(SUITE)
    pairing = suite["suite-pairing"]
    assert pairing["restart"] == "no"
    assert pairing["networks"] == ["egress"]
    assert "flow" in pairing["environment"]["SUITE_AUDIENCES"].split(",")
    condition = suite["gateway"]["depends_on"]["suite-pairing"]["condition"]
    assert condition == "service_completed_successfully"


def test_one_catalog_seed_holds_the_aliases_of_both_overlays() -> None:
    demo = _services(DEMO)
    for name in ("control-plane", "migrate"):
        assert demo[name]["volumes"] == [
            "./suite-double/catalog:/etc/papaia-studio/catalog-seed:ro"
        ]
    speech = load_yaml(CATALOG / "llm-models" / "speech-test.yaml")
    assert (
        speech["alias"] == _services(SPEECH)["gateway"]["environment"]["PAPAIA_STUDIO_SPEECH_MODEL"]
    )
    vision = load_yaml(CATALOG / "llm-models" / "vision-stub.yaml")
    [backend] = vision["backends"]
    # A dictated note is personal data: the model takes it, as in the platform catalog.
    assert (backend["images"], backend["max_class"]) == (True, "personal")
    platform = json.loads((DOUBLE / "platform" / "services.json").read_text("utf-8"))
    parse_services((DOUBLE / "platform" / "services.json").read_bytes())  # the kit's schema
    routes = {m["alias"]: m["max_class"] for m in platform["models"]}
    # The platform catalog bounds each backend by the route it calls (ADR-0085).
    [speech_backend] = speech["backends"]
    assert routes[backend["model"]] == "personal"
    assert routes[speech_backend["model"]] == "personal"
    for document in (speech, vision):
        assert all(b["location"] == "local" for b in document["backends"])


def test_the_speech_stand_in_reads_the_dictations_the_model_stand_in_knows() -> None:
    speech = _services(DEMO)["speech-stub"]
    assert speech["environment"]["SPEECH_STUB_TEXTS_FILE"] == "/texts/dictations.json"
    assert (
        "../../tests/document-check/dictations.json:/texts/dictations.json:ro" in speech["volumes"]
    )


def test_the_speech_stand_in_takes_the_texts_in_turn(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SPEECH_STUB_TEXTS_FILE", str(DICTATIONS))
    stub = _load("speech_stub_turns", COMPOSE_DIR / "speech-stub" / "stub.py")
    german = [e["text"] for e in json.loads(DICTATIONS.read_text("utf-8")) if e["language"] == "de"]
    heard = [stub.answer(b"RIFF....WAVE", "de") for _ in range(len(german) + 1)]
    assert heard == [*german, german[0]]
    # A marker of a test still wins.
    assert stub.answer(b"RIFF speech-stub:Halle 2\x00", "de") == "Halle 2"


@pytest.mark.parametrize(
    ("question", "page"),
    [
        ("Wie buche ich eine Wägung?", "Waage: Wägung buchen"),
        ("Die Tür zu Halle 2 schließt nicht", "Haustechnik: Störungen melden"),
        ("How do I book a weighing?", "Waage: Wägung buchen"),
    ],
)
def test_the_wiki_answers_what_it_knows_with_its_pages(
    wiki: tuple[ModuleType, TestClient], question: str, page: str
) -> None:
    _, client = wiki
    result = _call(client, question, _sts()).json()["result"]["structuredContent"]
    assert result["answer"]
    assert page in [s["title"] for s in result["sources"]]
    assert all(s["url"].startswith("https://wiki.example.org/") for s in result["sources"])


def test_the_wiki_says_nothing_about_what_it_does_not_know(
    wiki: tuple[ModuleType, TestClient],
) -> None:
    _, client = wiki
    result = _call(client, "Wann ist Betriebsversammlung?", _sts()).json()["result"]
    assert result["structuredContent"] == {"answer": "", "sources": []}


@pytest.mark.parametrize(
    "claims",
    [{"aud": "other"}, {"iss": "https://other.test"}, {"act": None}, {"act": {"sub": "p-2"}}],
)
def test_the_wiki_takes_only_sts_tokens_on_behalf_of_an_app(
    wiki: tuple[ModuleType, TestClient], claims: dict[str, Any]
) -> None:
    _, client = wiki
    assert _call(client, "Wägung", _sts(**claims)).status_code == 401
    assert _call(client, "Wägung", {}).status_code == 401


def test_the_wiki_lists_the_tool_the_seed_pins(wiki: tuple[ModuleType, TestClient]) -> None:
    _, client = wiki
    listed = client.post(
        "/mcp", json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, headers=_sts()
    ).json()["result"]["tools"]
    assert [t["name"] for t in listed] == ["answer_question"]
    seed = (COMPOSE_DIR.parent.parent / "tests" / "e2e" / "suite" / "demo.seed.ts").read_text(
        "utf-8"
    )
    assert 'suite-double", "wiki-tools.json"' in seed


class _FakeKeycloak:
    """The admin API of Keycloak as far as the pairing uses it."""

    def __init__(self) -> None:
        self.clients = [{"id": "c-gw", "clientId": "papaia-studio-gateway"}]
        self.scopes: list[dict[str, Any]] = []
        self.optional: set[tuple[str, str]] = set()
        self.created = 0

    def handle(self, request: httpx.Request) -> httpx.Response:  # noqa: PLR0911 - one per route
        path, method = request.url.path, request.method
        if path.endswith("/protocol/openid-connect/token"):
            return httpx.Response(200, json={"access_token": "t"})
        if path.endswith("/client-scopes") and method == "GET":
            return httpx.Response(200, json=self.scopes)
        if path.endswith("/client-scopes") and method == "POST":
            self.created += 1
            body = json.loads(request.content)
            self.scopes.append({"id": f"s-{body['name']}", "name": body["name"]})
            return httpx.Response(201)
        if path.endswith("/clients") and method == "GET":
            wanted = request.url.params["clientId"]
            return httpx.Response(200, json=[c for c in self.clients if c["clientId"] == wanted])
        if path.endswith("/clients") and method == "POST":
            self.created += 1
            body = json.loads(request.content)
            assert body["bearerOnly"] is True
            self.clients.append({"id": f"c-{body['clientId']}", "clientId": body["clientId"]})
            return httpx.Response(201)
        if "/optional-client-scopes/" in path and method == "PUT":
            parts = path.split("/")
            self.optional.add((parts[-3], parts[-1]))
            return httpx.Response(204)
        return httpx.Response(404)


def test_the_pairing_gives_the_gateway_the_audience_once(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SUITE_IDP_ISSUER", "http://auth.test:8180/realms/papaia-studio")
    pair = _load("suite_pair", DOUBLE / "pair.py")
    keycloak = _FakeKeycloak()
    with httpx.Client(transport=httpx.MockTransport(keycloak.handle)) as client:
        admin = pair.Admin(client)
        for _ in range(2):
            pair.pair(admin, "flow")
    assert admin.root == "http://auth.test:8180/admin/realms/papaia-studio"
    assert keycloak.created == 2
    assert keycloak.optional == {("c-gw", "s-aud-flow")}
    assert [c["clientId"] for c in keycloak.clients] == ["papaia-studio-gateway", "flow"]
