"""The stand-in for a speech model stays a test service (ADR-0090).

It answers every recording with a fixed text. In a deployment that would look
like working speech recognition, so nothing outside the test overlay may name
it, and it must not be reachable from anywhere but the gateway.
"""

from __future__ import annotations

import importlib.util
import sys
from types import ModuleType
from typing import Any

import pytest
from deploy_helpers import ADDON_DIR, COMPOSE_DIR, iter_services, load_yaml
from starlette.testclient import TestClient

OVERLAY = COMPOSE_DIR / "docker-compose.speech-test.yml"
SEED = COMPOSE_DIR / "speech-stub" / "catalog" / "default" / "llm-models" / "speech-test.yaml"
HEADERS = {"x-papaia-data-class": "internal"}
FIELDS = {"model": "speech-stub", "language": "de", "response_format": "json"}


@pytest.fixture(scope="module")
def stub() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "speech_stub", COMPOSE_DIR / "speech-stub" / "stub.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def client(stub: ModuleType) -> TestClient:
    return TestClient(stub.app)


def _overlay() -> dict[str, dict[str, Any]]:
    return dict(iter_services(load_yaml(OVERLAY)))


def test_only_the_test_overlay_knows_the_stand_in() -> None:
    chart = COMPOSE_DIR.parent / "helm"
    others = [
        COMPOSE_DIR / "docker-compose.yml",
        ADDON_DIR / "docker-compose.yml",
        *(p for p in chart.rglob("*") if p.is_file()),
    ]
    for path in others:
        text = path.read_text(encoding="utf-8", errors="ignore")
        assert "speech-stub" not in text and "speech-test" not in text, path


def test_the_stand_in_is_hardened_and_only_the_gateway_reaches_it() -> None:
    service = _overlay()["speech-stub"]
    assert service["profiles"] == ["dev"]
    assert service["networks"] == ["connectors"]
    assert "ports" not in service
    assert service["read_only"] is True
    assert service["cap_drop"] == ["ALL"]
    assert service["security_opt"] == ["no-new-privileges:true"]
    assert service["user"] == "10001:10001"
    assert service["deploy"]["resources"]["limits"]["memory"]


def test_gateway_and_catalog_name_the_same_alias() -> None:
    services = _overlay()
    seed = load_yaml(SEED)
    assert services["gateway"]["environment"] == {"PAPAIA_STUDIO_SPEECH_MODEL": seed["alias"]}
    assert seed["alias"] == SEED.stem
    [backend] = seed["backends"]
    assert backend["location"] == "local"
    for name in ("control-plane", "migrate"):
        assert services[name]["volumes"] == [
            "./speech-stub/catalog:/etc/papaia-studio/catalog-seed:ro"
        ]


@pytest.mark.parametrize(
    ("recording", "language", "text"),
    [
        (b"RIFF....WAVE", "de", "Hilfe"),
        (b"RIFF....WAVE", "en", "Help"),
        ("RIFF speech-stub:nur Großkunden\x00 rest".encode(), "de", "nur Großkunden"),
    ],
)
def test_answers_are_fixed(client: TestClient, recording: bytes, language: str, text: str) -> None:
    for _ in range(2):
        answer = client.post(
            "/v1/audio/transcriptions",
            headers=HEADERS,
            data={**FIELDS, "language": language},
            files={"file": ("speech.wav", recording, "audio/wav")},
        )
        assert (answer.status_code, answer.json()) == (200, {"text": text})


def test_wrong_requests_are_refused(client: TestClient) -> None:
    url = "/v1/audio/transcriptions"
    file = {"file": ("speech.wav", b"RIFF", "audio/wav")}
    assert client.post(url, data=FIELDS, files=file).status_code == 400
    assert client.post(url, headers=HEADERS, data=FIELDS).status_code == 400
    other = {**FIELDS, "model": "other"}
    assert client.post(url, headers=HEADERS, data=other, files=file).status_code == 404
