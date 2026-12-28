"""The console offers what the control plane allows: the base level counts, not the token alone.

In the papaia stack no token names a level until somebody sets one per person.
The base level of the preset still lets everybody build private apps, so the
session, the navigation and the builder's address must say so.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
from gateway_testkit import FakeControlPlane, Harness, build_harness, default_identity
from test_console_frame import HTML, _frame

from papaia_studio_core.qualification import QualificationLevel
from papaia_studio_gateway.person_level import LEVEL_PATH, PersonLevels


@pytest.fixture
async def console(control_plane: FakeControlPlane, tmp_path: Path) -> AsyncIterator[Harness]:
    h = build_harness(control_plane, console=_frame())
    yield h
    await h.client.aclose()
    for closer in h.gateway.closers:
        await closer()


async def test_a_person_without_a_level_in_the_token_may_build(
    console: Harness, control_plane: FakeControlPlane
) -> None:
    control_plane.qualification = {"level": "Q1", "maintenance_level": "Q1", "state": "none"}
    await console.login(default_identity(qualification=None))
    session = await console.client.get("/gw/v1/session")
    assert session.json()["user"]["qualification"] == 1
    page = await console.client.get("/build/new", headers=HTML)
    assert page.status_code == 200
    assert 'href="/build/new"' in (await console.client.get("/catalog", headers=HTML)).text


async def test_a_strict_preset_without_a_base_level_keeps_the_builder_closed(
    console: Harness, control_plane: FakeControlPlane
) -> None:
    control_plane.qualification = {"level": "Q0", "maintenance_level": "Q0", "state": "none"}
    await console.login(default_identity(qualification=None))
    assert (await console.client.get("/build/new", headers=HTML)).status_code == 403


async def test_who_may_approve_without_a_review_role_gets_the_page(
    console: Harness, control_plane: FakeControlPlane
) -> None:
    """A colleague who approves as a peer holds no review role; the page was refused."""
    control_plane.qualification = {"level": "Q2", "maintenance_level": "Q2", "state": "valid"}
    await console.login(default_identity(roles=frozenset({"employee"})))
    assert (await console.client.get("/reviews", headers=HTML)).status_code == 403
    control_plane.qualification |= {"reviewer": True}
    console.gateway.levels = PersonLevels()
    page = await console.client.get("/reviews", headers=HTML)
    assert page.status_code == 200 and 'href="/reviews"' in page.text
    user = (await console.client.get("/gw/v1/session")).json()["user"]
    assert user["reviewer"] is True and "reviewer" not in user["roles"]


async def test_the_level_is_read_once_for_a_while_and_falls_back_to_the_token() -> None:
    now = 100.0
    answers: list[httpx.Response | None] = [
        None,
        httpx.Response(200, json={"level": "Q3"}),
        httpx.Response(200, json={"level": "Q4"}),
        httpx.Response(200, json={"unexpected": True}),
    ]
    asked: list[str] = []

    async def read(path: str) -> httpx.Response | None:
        asked.append(path)
        return answers.pop(0)

    levels = PersonLevels(clock=lambda: now)
    person = default_identity(qualification=QualificationLevel.Q2)
    # Unreachable: the token's level, and it is asked again next time.
    assert await levels.of(person, read) == 2
    assert await levels.of(person, read) == 3
    assert await levels.of(person, read) == 3
    now += 60
    assert await levels.of(person, read) == 4
    now += 60
    assert await levels.of(person, read) == 2
    assert asked == [LEVEL_PATH] * 4
