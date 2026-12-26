"""The administrators' test of a model (ADR-0106).

Two halves: what may be sent at all (role, sign-in, entry in force, address and
route rules, emergency stop, rate), and which plain word comes back for each way
a model can fail, without the key or a word of the address.
"""

from __future__ import annotations

import base64
import io
import json
import wave
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
from gateway_testkit import (
    PUBLIC_URL,
    TENANT,
    FakeControlPlane,
    Harness,
    build_harness,
    default_identity,
)

from papaia_studio_core.model_routes import PlatformRoutes, RouteProblem
from papaia_studio_gateway.model_routes import ModelRoutes
from papaia_studio_gateway.model_test import PICTURE_NUMBER, _tone
from papaia_studio_gateway.speech import SpeechSettings, inspect_recording
from papaia_studio_gateway.web import CSRF_HEADER

URL = "/gw/v1/admin/models/test"
BASE = "https://vision-local.example.com/v1"
KEY = "canary-key-9f31"  # a made-up value that must never come back
SECRET = "canary-upstream-text"
BODY = {"alias": "documents", "backend": "eyes"}


def backend(**changes: Any) -> dict[str, Any]:
    return {
        "id": "eyes",
        "base_url": BASE,
        "model": "sees",
        "api_key_ref": "env:PAPAIA_STUDIO_SECRET_EYES",
        "location": "local",
        "max_class": "internal",
        "images": True,
        **changes,
    }


def harness_with(*backends: dict[str, Any], **options: Any) -> Harness:
    cp = FakeControlPlane()
    cp.bundle["llm_models"].append(
        {"alias": "documents", "backends": list(backends or (backend(),))}
    )
    options.setdefault("environ", {"PAPAIA_STUDIO_SECRET_EYES": KEY})
    return build_harness(cp, **options)


async def started(h: Harness) -> Harness:
    await h.gateway.state.poll_once()
    await h.login()
    return h


@pytest.fixture
async def desk() -> AsyncIterator[Harness]:
    yield await started(harness_with())


async def run(h: Harness, body: Any = None, **headers: str) -> httpx.Response:
    sent = {CSRF_HEADER: h.csrf, "Origin": PUBLIC_URL, **headers}
    response = await h.client.post(URL, json=BODY if body is None else body, headers=sent)
    assert KEY not in response.text
    assert SECRET not in response.text
    return response


def completion(content: str, finish: str = "stop") -> httpx.Response:
    choice = {"message": {"role": "assistant", "content": content}, "finish_reason": finish}
    return httpx.Response(200, json={"choices": [choice]})


def reading(number: str | None = PICTURE_NUMBER) -> httpx.Response:
    text = f"Number: {number}"
    return completion(json.dumps({"pages": [text], "complete": True, "fields": {"number": number}}))


def failure(status: int, **error: Any) -> httpx.Response:
    return httpx.Response(status, json={"error": {"message": f"{SECRET} {KEY}", **error}})


def pictures(request: httpx.Request) -> list[bytes]:
    content = json.loads(request.content)["messages"][-1]["content"]
    parts = content if isinstance(content, list) else []
    return [
        base64.b64decode(p["image_url"]["url"].split(",", 1)[1])
        for p in parts
        if p["type"] == "image_url"
    ]


# ------------------------------------------------------------ what works
async def test_a_model_that_reads_the_picture_works(desk: Harness) -> None:
    with respx.mock() as router:
        chat = router.post(f"{BASE}/chat/completions").mock(
            side_effect=[completion("OK"), reading()]
        )
        response = await run(desk)
    assert response.status_code == 200, response.text
    assert response.json() == {"outcome": "works", "step": "picture", "seconds": 0.0}
    question, look = (c.request for c in chat.calls)
    assert question.headers["authorization"] == f"Bearer {KEY}"
    assert {c.request.headers["x-papaia-data-class"] for c in chat.calls} == {"public"}
    assert pictures(question) == []
    (picture,) = pictures(look)
    assert picture.startswith(b"\xff\xd8")
    assert json.loads(look.content)["response_format"]["type"] == "json_schema"
    # The person and the names of the entry, before anything was sent.
    assert desk.control_plane.model_tests == [("u-alice", BODY)]
    (event,) = desk.sink.events("model_tested")
    assert (event["model"], event["backend"], event["outcome"]) == ("documents", "eyes", "works")
    assert "u-alice" not in json.dumps(event)
    assert BASE not in json.dumps(event)


async def test_a_model_without_the_mark_is_never_shown_a_picture() -> None:
    h = await started(harness_with(backend(images=False)))
    with respx.mock() as router:
        chat = router.post(f"{BASE}/chat/completions").mock(return_value=completion("OK"))
        response = await run(h)
    assert response.json()["outcome"] == "works"
    assert response.json()["step"] == "question"
    assert chat.call_count == 1


async def test_the_speech_model_is_tested_with_a_tone() -> None:
    h = await started(harness_with(speech=SpeechSettings(model="documents")))
    with respx.mock() as router:
        heard = router.post(f"{BASE}/audio/transcriptions").mock(
            side_effect=[httpx.Response(200, json={"text": ""}), failure(400)]
        )
        router.get(f"{BASE}/models").mock(return_value=httpx.Response(404))
        first, second = await run(h), await run(h)
    assert first.json()["outcome"] == "works"
    assert first.json()["step"] == "speech"
    assert second.json()["outcome"] == "no_speech"
    assert b"RIFF" in heard.calls[0].request.content


def test_the_tone_is_a_recording_the_gateway_itself_would_take() -> None:
    tone = _tone()
    assert inspect_recording(tone.data, "audio/wav").seconds == tone.seconds
    with wave.open(io.BytesIO(tone.data)) as sound:
        assert (sound.getframerate(), sound.getnframes()) == (16_000, 8_000)


# --------------------------------------------------------- what goes wrong
@pytest.mark.parametrize(
    ("answer", "outcome"),
    [
        (httpx.ConnectError("no route"), "not_reachable"),
        (httpx.ConnectTimeout("no route"), "not_reachable"),
        (httpx.ReadTimeout("still thinking"), "too_slow"),
        (failure(401), "key_refused"),
        (failure(403), "key_refused"),
        (failure(403, type="key_model_access_denied", code="403"), "model_not_allowed"),
        (failure(401, type="key_model_access_denied", code="401"), "model_not_allowed"),
        (failure(404, type="invalid_request_error", code="model_not_found"), "model_unknown"),
        (failure(400, type="None", code="400"), "model_unknown"),
        (failure(403, code="class_exceeded"), "class_refused"),
        (failure(403, code="route_class_unknown"), "class_refused"),
        (failure(429), "failing"),
        (httpx.Response(302, headers={"Location": "https://elsewhere.example.com/"}), None),
        (httpx.Response(200, text=f"<html>{SECRET}</html>"), "no_model_service"),
        (httpx.Response(200, json={"hello": SECRET}), "no_model_service"),
    ],
)
async def test_each_failure_has_its_own_word(
    desk: Harness, answer: httpx.Response | Exception, outcome: str | None
) -> None:
    with respx.mock(assert_all_called=False) as router:
        router.post(f"{BASE}/chat/completions").mock(side_effect=[answer])
        router.get(f"{BASE}/models").mock(
            return_value=httpx.Response(200, json={"data": [{"id": "another"}]})
        )
        response = await run(desk)
    assert response.status_code == 200
    # A redirect is never followed; the listing then says that the model is not there.
    assert response.json()["outcome"] == (outcome or "model_unknown")
    assert response.json()["step"] == "question"


@pytest.mark.parametrize(
    ("listing", "status", "outcome"),
    [
        ({"data": [{"id": "sees"}]}, 404, "no_model_service"),
        ({"data": [{"id": "sees"}]}, 500, "failing"),
        ({"data": SECRET}, 400, "no_model_service"),
        ([], 503, "failing"),
    ],
)
async def test_without_a_telling_list_the_status_decides(
    desk: Harness, listing: Any, status: int, outcome: str
) -> None:
    with respx.mock() as router:
        router.post(f"{BASE}/chat/completions").mock(return_value=failure(status))
        router.get(f"{BASE}/models").mock(return_value=httpx.Response(200, json=listing))
        response = await run(desk)
    assert response.json()["outcome"] == outcome


@pytest.mark.parametrize(
    ("answers", "outcome"),
    [
        # Refused with and without a schema: it cannot take the picture.
        ([failure(400), failure(400)], "no_images"),
        ([failure(500)], "no_images"),
        # Only the schema was refused.
        ([failure(400), reading()], "works"),
        ([completion("I see a document.")], "wrong_form"),
        ([completion('{"pages": [', "length")], "wrong_form"),
        # It answers in form and has seen nothing.
        ([reading(None)], "picture_not_read"),
        ([reading("12345")], "picture_not_read"),
        ([httpx.ReadTimeout("still thinking")], "too_slow"),
    ],
)
async def test_what_a_model_does_with_the_picture(
    desk: Harness, answers: list[Any], outcome: str
) -> None:
    with respx.mock(assert_all_called=False) as router:
        router.post(f"{BASE}/chat/completions").mock(side_effect=[completion("OK"), *answers])
        router.get(f"{BASE}/models").mock(
            return_value=httpx.Response(200, json={"data": [{"id": "sees"}]})
        )
        response = await run(desk)
    assert response.json()["outcome"] == outcome
    assert response.json()["step"] == "picture"


async def test_a_key_that_is_not_set_is_named_without_its_place() -> None:
    h = await started(harness_with(environ={}))
    with respx.mock():
        response = await run(h)
    assert response.json()["outcome"] == "key_missing"
    assert "PAPAIA_STUDIO_SECRET" not in response.text


# ------------------------------------------------------- who may send what
async def test_only_platform_administrators_may_test(desk: Harness) -> None:
    for role in ("connector_admin", "auditor", "iso", "data_owner", "employee"):
        await desk.login(default_identity(roles=frozenset({role})))
        assert (await run(desk)).status_code == 403
    desk.client.cookies.clear()
    assert (await run(desk)).status_code == 401
    assert desk.control_plane.model_tests == []


async def test_a_test_needs_the_token_and_a_recent_sign_in(desk: Harness) -> None:
    assert (await run(desk, **{CSRF_HEADER: "wrong"})).status_code == 403
    assert (await run(desk, Origin="https://evil.example.com")).status_code == 403
    session = await desk.login()
    long_ago = datetime.now(UTC) - timedelta(hours=2)
    await desk.sessions.create(replace(session, created_at=long_ago, auth_time=long_ago))
    stale = await run(desk)
    assert stale.status_code == 401
    assert stale.json()["code"] == "step_up_required"
    assert desk.control_plane.model_tests == []


@pytest.mark.parametrize(
    "body",
    [
        {**BODY, "base_url": "http://169.254.169.254/latest"},
        {**BODY, "model": "other"},
        {**BODY, "api_key_ref": "env:PAPAIA_STUDIO_SECRET_OTHER"},
        {"alias": "documents"},
        {"alias": "https://evil.example.com", "backend": "eyes"},
        {},
    ],
)
async def test_a_request_cannot_name_an_address_a_model_or_a_key(
    desk: Harness, body: dict[str, Any]
) -> None:
    with respx.mock():  # any request would fail the test
        assert (await run(desk, body)).status_code == 400
    assert desk.control_plane.model_tests == []


async def test_only_what_is_in_force_is_tested(desk: Harness) -> None:
    waiting = {"alias": "waiting", "state": "pending_creation", "backends": [backend()]}
    desk.control_plane.bundle["llm_models"].append(waiting)
    desk.reload_bundle()
    with respx.mock():
        for alias, name in (("waiting", "eyes"), ("nobody", "eyes"), ("documents", "other")):
            response = await run(desk, {"alias": alias, "backend": name})
            assert response.status_code == 404
            assert response.json()["code"] == "model_not_in_force"
    assert desk.control_plane.model_tests == []


@pytest.mark.parametrize(("status", "expected"), [(403, 403), (404, 404), (500, 503)])
async def test_nothing_is_sent_without_the_consent_of_the_control_plane(
    desk: Harness, status: int, expected: int
) -> None:
    desk.control_plane.model_test_status = status
    with respx.mock():
        assert (await run(desk)).status_code == expected
    assert desk.sink.events("model_tested") == []


async def test_the_operators_host_list_holds() -> None:
    h = await started(harness_with(outbound_hosts=("models.example.com",)))
    with respx.mock():
        assert (await run(h)).json()["outcome"] == "address_not_allowed"


async def test_a_closed_route_and_a_forbidden_location_get_no_request() -> None:
    class Closed(ModelRoutes):
        def current(self) -> PlatformRoutes | None:
            return PlatformRoutes.closed(RouteProblem.CATALOG_ABSENT)

    h = await started(harness_with(model_routes=Closed(None)))
    with respx.mock():
        assert (await run(h)).json()["outcome"] == "route_closed"
    h = await started(harness_with(backend(location="third_country")))
    routing = h.control_plane.bundle["preset"]["llm_routing"]
    for name, places in routing.items():
        routing[name] = [p for p in places if p != "third_country"]
    h.reload_bundle()
    with respx.mock():
        assert (await run(h)).json()["outcome"] == "location_not_allowed"


@pytest.mark.parametrize(
    ("level", "target"), [("tenant", TENANT), ("scope", "llm"), ("scope", "llm:documents")]
)
async def test_an_emergency_stop_covers_the_test(desk: Harness, level: str, target: str) -> None:
    desk.control_plane.kill(level, target)
    await desk.gateway.state.poll_once()
    with respx.mock():
        response = await run(desk)
    assert response.status_code == 409
    assert response.json()["code"] == "model_stopped"


async def test_the_platform_halt_stops_the_test(tmp_path: Path) -> None:
    halt = {"format": "papaia.halt/1", "active": True}
    (tmp_path / "halt.json").write_text(json.dumps(halt), encoding="utf-8")
    h = harness_with(halt_dir=tmp_path)
    await h.gateway.halt.poll()
    await started(h)
    with respx.mock():
        assert (await run(h)).status_code == 503


async def test_tests_are_rate_limited_for_the_tenant(desk: Harness) -> None:
    with respx.mock() as router:
        router.post(f"{BASE}/chat/completions").mock(side_effect=httpx.ConnectError("x"))
        for _ in range(5):
            assert (await run(desk)).status_code == 200
        await desk.login(default_identity(sub="u-other"))
        response = await run(desk)
    assert response.status_code == 429
    assert int(response.headers["retry-after"]) >= 1
    assert len(desk.control_plane.model_tests) == 5
