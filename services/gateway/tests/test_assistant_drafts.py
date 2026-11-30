"""``/gw/v1/assistant/drafts``: prepare a private draft from a channel (ADR-0072, phase 2)."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest
from assistant_keys import AUDIENCE, CONTEXT_ISSUER, ISSUER, AssistKeys
from gateway_testkit import PUBLIC_URL, FakeControlPlane, Harness, build_harness, default_identity

from papaia_studio_gateway import routes_assistant as assistant_module
from papaia_studio_gateway.assistant_auth import AssistantAuth, JwksSource, MemoryJtiStore
from papaia_studio_gateway.builder import BuilderSettings
from papaia_studio_gateway.builder_screens import ScreensOutcome
from papaia_studio_gateway.claims import ClaimMapping
from papaia_studio_gateway.halt import MODULE_CODE as HALT_MODULE_CODE
from papaia_studio_gateway.halt import HaltGuard
from papaia_studio_gateway.routes_assistant import AssistantSettings, AssistantSurface
from papaia_studio_gateway.web import CSRF_HEADER

DRAFTS = "/gw/v1/assistant/drafts"
LLM = "https://llm.example.com/v1/chat/completions"
QUALIFIED = {"level": "Q1", "maintenance_level": "Q1", "state": "valid"}


@pytest.fixture(scope="module")
def keys() -> AssistKeys:
    return AssistKeys()


@pytest.fixture
async def harness(
    control_plane: FakeControlPlane, keys: AssistKeys, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[Harness]:
    seen: list[str] = []

    async def fake_build(_service: Any, **kwargs: Any) -> ScreensOutcome:
        seen.append(kwargs["description"])
        return ScreensOutcome(
            screens={"version": 1, "screens": []},
            summary="Urlaubsliste",
            governance={"tier": "G", "approver": "none", "reasons": []},
            manifest_spec={"visibility": {"reach": "private"}},
        )

    monkeypatch.setattr(assistant_module, "build_screens", fake_build)
    h = build_harness(control_plane, builder=BuilderSettings(url=LLM))
    h.gateway.assistant = AssistantSurface(
        AssistantAuth(
            issuer=ISSUER,
            audience=AUDIENCE,
            parties=frozenset({"assist-gate"}),
            token_keys=JwksSource(None, document=keys.idp_jwks()),
            context_issuer=CONTEXT_ISSUER,
            context_keys=JwksSource(None, document=keys.ctx_jwks()),
            claims=ClaimMapping(),
            jti_store=MemoryJtiStore(),
        ),
        AssistantSettings(drafts_per_hour=2),
    )
    await h.gateway.state.poll_once()
    yield h
    await h.client.aclose()
    for closer in h.gateway.closers:
        await closer()


def headers(keys: AssistKeys, sub: str = "u-alice") -> dict[str, str]:
    bearer = keys.token(sub=sub)
    return {
        "Authorization": f"Bearer {bearer}",
        "X-Papaia-Assist-Context": keys.context(bearer, sub),
    }


async def prepare(h: Harness, keys: AssistKeys, **body: Any) -> Any:
    body.setdefault("description", "Eine Liste für Urlaubsanträge im Team")
    return await h.client.post(DRAFTS, json=body, headers=headers(keys))


async def test_a_draft_is_prepared_never_created_or_published(
    harness: Harness, keys: AssistKeys, control_plane: FakeControlPlane
) -> None:
    control_plane.qualification = QUALIFIED
    response = await prepare(harness, keys, name="Urlaub")
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "prepared"
    assert body["name"] == "Urlaub"
    assert body["tier"] == "G"
    link = urlsplit(body["link"])
    assert f"{link.scheme}://{link.netloc}" == PUBLIC_URL
    assert link.path == "/apps/new"
    assert link.query == ""
    assert link.fragment.startswith("assistant-draft=")
    # Nothing was written: only the qualification was read.
    assert [r.url.path for r in control_plane.proxied] == ["/api/v1/qualifications/me"]
    assert harness.sink.events("assistant_draft_prepared")


async def test_people_without_builder_qualification_are_refused(
    harness: Harness, keys: AssistKeys, control_plane: FakeControlPlane
) -> None:
    control_plane.qualification = {"level": "Q0", "maintenance_level": "Q0", "state": "valid"}
    response = await prepare(harness, keys)
    assert response.status_code == 403
    assert response.json()["code"] == "qualification_required"
    control_plane.qualification = None
    assert (await prepare(harness, keys)).status_code == 403


async def test_drafts_are_rate_limited(
    harness: Harness, keys: AssistKeys, control_plane: FakeControlPlane
) -> None:
    control_plane.qualification = QUALIFIED
    statuses = [(await prepare(harness, keys)).status_code for _ in range(3)]
    assert statuses == [201, 201, 429]


async def test_only_the_same_person_opens_the_offer(
    harness: Harness, keys: AssistKeys, control_plane: FakeControlPlane
) -> None:
    control_plane.qualification = QUALIFIED
    offer = (await prepare(harness, keys)).json()["link"].split("#assistant-draft=")[1]
    await harness.login(default_identity(sub="u-mallory"))
    foreign = await harness.client.post(
        f"{DRAFTS}:open",
        json={"offer": offer},
        headers={CSRF_HEADER: harness.csrf, "Origin": PUBLIC_URL},
    )
    assert foreign.status_code == 403
    await harness.login()
    no_csrf = await harness.client.post(
        f"{DRAFTS}:open", json={"offer": offer}, headers={"Origin": PUBLIC_URL}
    )
    assert no_csrf.status_code == 403
    opened = await harness.client.post(
        f"{DRAFTS}:open",
        json={"offer": offer},
        headers={CSRF_HEADER: harness.csrf, "Origin": PUBLIC_URL},
    )
    assert opened.status_code == 200, opened.text
    assert opened.json()["summary"] == "Urlaubsliste"
    assert opened.json()["manifest"] == {"visibility": {"reach": "private"}}
    broken = await harness.client.post(
        f"{DRAFTS}:open",
        json={"offer": offer[:-4] + "AAAA"},
        headers={CSRF_HEADER: harness.csrf, "Origin": PUBLIC_URL},
    )
    assert broken.status_code == 400


async def test_drafts_need_a_valid_assistant_call(harness: Harness) -> None:
    response = await harness.client.post(DRAFTS, json={"description": "x" * 20})
    assert response.status_code == 401


async def test_no_draft_is_prepared_during_a_platform_halt(
    harness: Harness, keys: AssistKeys, control_plane: FakeControlPlane, tmp_path: Path
) -> None:
    """Preparing a draft asks the builder model: the halt stops it (spec S-06 no. 3)."""
    control_plane.qualification = QUALIFIED
    (tmp_path / "halt.json").write_text(
        json.dumps({"active": True, "since": 1_795_000_000, "reason": "r", "by": "host:ops"}),
        encoding="utf-8",
    )
    harness.gateway.halt = HaltGuard(tmp_path)
    response = await prepare(harness, keys)
    assert response.status_code == 503, response.text
    assert response.json()["code"] == "platform_halt"
    assert response.json()["module_code"] == HALT_MODULE_CODE
    assert not harness.sink.events("assistant_draft_prepared")
    (tmp_path / "halt.json").write_text(
        json.dumps({"active": False, "since": 1_795_000_000, "reason": "r", "by": "host:ops"}),
        encoding="utf-8",
    )
    assert (await prepare(harness, keys)).status_code == 201
