"""The stand-in for papaia Flow and its platform catalog stay test services (ADR-0091).

The catalog must pass the reader of the contract package, or the suite would
prove a state no core ever writes; the stand-in must refuse what Flow refuses.
"""

from __future__ import annotations

import importlib.util
import sys
import time
from types import ModuleType
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from deploy_helpers import ADDON_DIR, COMPOSE_DIR, iter_services, load_yaml
from papaia_kit.catalog import State, parse_services
from starlette.testclient import TestClient

OVERLAY = COMPOSE_DIR / "docker-compose.suite-test.yml"
CATALOG = COMPOSE_DIR / "suite-double" / "platform" / "services.json"
REALM = COMPOSE_DIR / "keycloak" / "realm-papaia-studio.json"
EXAMPLES = COMPOSE_DIR.parent.parent / "docs" / "guides" / "examples"
ISSUER = "http://idp.test/realms/dev"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
ORDER = {"item": "Monitor", "kind": "Kauf", "amount": 100}


def _overlay() -> dict[str, dict[str, Any]]:
    return dict(iter_services(load_yaml(OVERLAY)))


APPROVER = _overlay()["suite-double"]["environment"]["SUITE_APPROVER_ID"]


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("SUITE_IDP_ISSUER", ISSUER)
    monkeypatch.setenv("SUITE_APPROVER_ID", APPROVER)
    monkeypatch.setenv("SUITE_EXAMPLES", str(EXAMPLES))
    spec = importlib.util.spec_from_file_location(
        "suite_double", COMPOSE_DIR / "suite-double" / "neighbours.py"
    )
    assert spec is not None and spec.loader is not None
    module: ModuleType = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    module._keys["k1"] = KEY.public_key()
    return TestClient(module.app)


def _person(person: str, **claims: Any) -> dict[str, str]:
    now = int(time.time())
    body = {
        "iss": ISSUER,
        "aud": "flow",
        "azp": "papaia-studio-gateway",
        "sub": person,
        "person_id": person,
        "sid": "s-1",
        "iat": now,
        "exp": now + 300,
        **claims,
    }
    token = jwt.encode(
        {k: v for k, v in body.items() if v is not None}, KEY, "RS256", headers={"kid": "k1"}
    )
    return {"Authorization": f"Bearer {token}", "Idempotency-Key": "k-1"}


def test_the_gateway_reads_the_core_state_as_in_the_add_on() -> None:
    addon = dict(iter_services(load_yaml(ADDON_DIR / "docker-compose.yml")))[
        "papaia-studio-gateway"
    ]
    gateway = _overlay()["gateway"]
    folder = addon["environment"]["PAPAIA_STUDIO_HALT_DIR"]
    assert gateway["environment"]["PAPAIA_STUDIO_HALT_DIR"] == folder
    assert f"./suite-double/run/state:{folder}:ro" in gateway["volumes"]


def test_only_the_test_overlay_knows_the_stand_in() -> None:
    chart = COMPOSE_DIR.parent / "helm"
    for path in [
        COMPOSE_DIR / "docker-compose.yml",
        ADDON_DIR / "docker-compose.yml",
        *(p for p in chart.rglob("*") if p.is_file()),
    ]:
        text = path.read_text(encoding="utf-8", errors="ignore")
        assert "suite-double" not in text and "suite-test" not in text, path


def test_the_stand_in_is_hardened_and_has_no_host_port() -> None:
    service = _overlay()["suite-double"]
    assert service["profiles"] == ["dev"]
    assert "ports" not in service
    assert service["read_only"] is True
    assert service["cap_drop"] == ["ALL"]
    assert service["security_opt"] == ["no-new-privileges:true"]
    assert service["user"] == "10001:10001"
    assert service["deploy"]["resources"]["limits"]["memory"]


def test_the_catalog_is_one_a_core_could_write() -> None:
    catalog = parse_services(CATALOG.read_bytes())
    flow = catalog.entries["flow.runs"]
    aliases = _overlay()["suite-double"]["networks"]["connectors"]["aliases"]
    assert flow.data["address"] == f"http://{aliases[0]}:8080"
    assert flow.state is State.RUNNING
    assert catalog.entries["data.api"].state is State.STOPPED
    # Nothing in the overlay tells the gateway where Flow is.
    gateway = _overlay()["gateway"]["environment"]
    assert not any(
        value for name, value in gateway.items() if name.startswith("PAPAIA_STUDIO_FLOW_")
    )


def test_the_approver_is_a_person_of_the_development_realm() -> None:
    people = {u["id"]: u["username"] for u in load_yaml(REALM)["users"]}
    assert people[APPROVER] == "q4-reviewer"


@pytest.mark.parametrize(
    ("claims", "status"),
    [
        ({}, 200),
        ({"aud": "papaia-studio"}, 401),
        ({"aud": ["flow", "papaia-data"]}, 401),
        ({"iss": "http://other"}, 401),
        ({"azp": "papaia-me"}, 403),
        ({"client_id": "svc"}, 403),
        ({"sid": None}, 403),
    ],
)
def test_it_takes_the_person_token_flow_takes(
    client: TestClient, claims: dict[str, Any], status: int
) -> None:
    path = "/api/v1/workflows?startable=true&channel=studio"
    assert client.get(path, headers=_person("p-1", **claims)).status_code == status
    assert client.get(path).status_code == 401


def test_only_the_relay_s_routes_and_queries_exist(client: TestClient) -> None:
    for path in ("/api/v1/workflows", "/api/v1/runs", "/api/v1/tasks/abc", "/metrics"):
        assert client.get(path, headers=_person("p-1")).status_code == 404, path


def test_an_order_is_decided_once_and_never_by_the_one_who_sent_it(client: TestClient) -> None:
    sent = {"workflow": "suite-order", "input": ORDER}
    broken = client.post(
        "/api/v1/runs", json={**sent, "input": {**ORDER, "amount": 9000}}, headers=_person("p-1")
    )
    assert broken.status_code == 422
    (error,) = broken.json()["errors"]
    assert (error["field"], error["rule"], error["min"], error["max"]) == (
        "amount",
        "range",
        1,
        5000,
    )
    run = client.post("/api/v1/runs", json=sent, headers=_person("p-1")).json()["run_id"]
    # The same key is the same start.
    assert client.post("/api/v1/runs", json=sent, headers=_person("p-1")).json()["run_id"] == run

    task = client.get(f"/api/v1/tasks/{run}", headers=_person(APPROVER)).json()
    vote = {"outcome": "rejected", "parameter_hash": task["parameter_hash"]}
    path = f"/api/v1/tasks/{run}/decision"
    assert client.post(path, json=vote, headers=_person("p-1")).json()["code"] == (
        "FLOW-APPROVAL-SELF"
    )
    assert client.post(path, json=vote, headers=_person("p-2")).status_code == 403
    assert client.post(path, json=vote, headers=_person(APPROVER)).json()["decided"] is True
    assert client.post(path, json=vote, headers=_person(APPROVER)).status_code == 409
    state = client.get(f"/api/v1/runs/{run}", headers=_person("p-1")).json()
    assert state["steps"][0]["output"]["decision"] == "rejected"
    assert client.get(f"/api/v1/runs/{run}", headers=_person("p-2")).status_code == 404


def test_the_targets_of_the_app_templates_are_the_guide_s_examples(client: TestClient) -> None:
    path = "/api/v1/workflows?startable=true&channel=studio"
    listed = {
        w["workflow"]: w for w in client.get(path, headers=_person("p-1")).json()["workflows"]
    }
    assert {"driver-orders", "driver-order-done", "delivery-note"} <= set(listed)
    done = listed["driver-order-done"]
    # Only what the relay lists, the start form of the example.
    assert set(done) == {"workflow", "title", "description", "input_schema", "digest", "version"}
    assert "order_link" in done["input_schema"]["required"]


def test_a_confirmed_order_goes_to_dispatch_and_the_driver_reads_the_note(
    client: TestClient,
) -> None:
    done = {
        "customer": "Kranich Bau",
        "delivery": "Lager Süd, Tor 2",
        "due_on": "2026-12-30",
        "done_at": "2026-12-30T10:15:00Z",
        "order_link": "https://studio.example/a/orders/assign/1",
    }
    sent = {"workflow": "driver-order-done", "input": done}
    run = client.post("/api/v1/runs", json=sent, headers=_person("p-1")).json()["run_id"]
    (task,) = client.get("/api/v1/me/tasks", headers=_person(APPROVER)).json()["tasks"]
    assert task["title"]["de"] == "Erledigt: Kranich Bau, 2026-12-30"
    assert task["app_ref"] == "suite-approval"
    step = client.get(f"/api/v1/tasks/{run}", headers=_person(APPROVER)).json()
    assert step["parameters"]["form"]["initial"]["item"] == "Kranich Bau"
    # Nothing to read before dispatch decided.
    assert "notes" not in client.get(f"/api/v1/runs/{run}", headers=_person("p-1")).json()
    vote = {"outcome": "approved", "parameter_hash": step["parameter_hash"]}
    path = f"/api/v1/tasks/{run}/decision"
    assert client.post(path, json=vote, headers=_person(APPROVER)).json()["decided"] is True
    mine = client.get(f"/api/v1/runs/{run}", headers=_person("p-1")).json()
    assert mine["payload_view"] == "full"
    assert mine["notes"] == {"result": "Abgeschlossen von der Disposition."}
    theirs = client.get(f"/api/v1/runs/{run}", headers=_person(APPROVER)).json()
    assert theirs["payload_view"] == "withheld" and "notes" not in theirs


def test_an_example_takes_only_its_own_fields(client: TestClient) -> None:
    sent = {"workflow": "driver-orders", "input": {"customer": "Kranich Bau", "pallets": -1}}
    refused = client.post("/api/v1/runs", json=sent, headers=_person("p-1"))
    assert refused.status_code == 422
    rules = {(e["field"], e["rule"]) for e in refused.json()["errors"]}
    assert ("pallets", "range") in rules and ("order_link", "required") in rules
