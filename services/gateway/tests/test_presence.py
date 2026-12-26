"""Open pages: their own questions are no activity and hardly cost anything (ADR-0111)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from gateway_testkit import TENANT, Harness

from papaia_studio_gateway.presence import BACKGROUND_HEADER, GLANCE_TTL
from papaia_studio_gateway.sessions import KioskInfo, Session

BACKGROUND = {BACKGROUND_HEADER: "1"}


class Page:
    """A signed-in page with a clock and a count of session reads."""

    def __init__(self, harness: Harness, monkeypatch: pytest.MonkeyPatch) -> None:
        self.harness = harness
        self.now = datetime.now(UTC)
        self.reads = 0
        harness.gateway.clock = lambda: self.now
        read = harness.sessions.get

        async def counted(id_hash: bytes) -> Session | None:
            self.reads += 1
            return await read(id_hash)

        monkeypatch.setattr(harness.sessions, "get", counted)

    async def halt(self, *, background: bool = True) -> int:
        response = await self.harness.client.get(
            "/gw/v1/halt", headers=BACKGROUND if background else {}
        )
        return response.status_code

    async def open_for(self, seconds: int, *, background: bool = True) -> int:
        """The page asks every 10 seconds; returns the last status."""
        status = 0
        for _ in range(seconds // 10):
            self.now += timedelta(seconds=10)
            status = await self.halt(background=background)
            if status != 200:
                break
        return status


@pytest.fixture
async def page(harness: Harness, monkeypatch: pytest.MonkeyPatch) -> Page:
    await harness.login()
    return Page(harness, monkeypatch)


async def test_an_open_page_reaches_the_idle_timeout(page: Page) -> None:
    started = page.now
    assert await page.open_for(3_500) == 200
    assert await page.open_for(200) == 401
    assert timedelta(seconds=3_590) <= page.now - started <= timedelta(seconds=3_610)
    assert not page.harness.sessions._rows


async def test_a_used_page_a_display_and_an_older_console_stay_signed_in(page: Page) -> None:
    # Nothing is marked: until the longest session time (8 h), as before.
    assert await page.open_for(7 * 3_600, background=False) == 200


async def test_use_in_between_starts_the_idle_time_again(page: Page) -> None:
    assert await page.open_for(3_000) == 200
    assert await page.halt(background=False) == 200
    assert await page.open_for(3_500) == 200
    assert await page.open_for(200) == 401


@pytest.mark.parametrize("path", ["/gw/v1/session", "/api/v1/me", "/api/v1/killswitches"])
async def test_no_marked_read_of_any_route_renews_the_session(page: Page, path: str) -> None:
    (before,) = page.harness.sessions._rows.values()
    page.now += timedelta(minutes=30)
    await page.harness.client.get(path, headers=BACKGROUND)
    (after,) = page.harness.sessions._rows.values()
    assert after.last_seen == before.last_seen
    await page.harness.client.get(path)
    (used,) = page.harness.sessions._rows.values()
    assert used.last_seen == page.now


async def test_an_open_kiosk_page_ends_after_the_devices_idle_time(page: Page) -> None:
    from dataclasses import replace  # noqa: PLC0415

    ((key, session),) = page.harness.sessions._rows.items()
    device = KioskInfo("d", "Hall 3", idle_seconds=60, max_session_minutes=30)
    page.harness.sessions._rows[key] = replace(session, kind="kiosk", kiosk=device)
    assert await page.open_for(50) == 200
    assert await page.open_for(20) == 401


async def test_the_question_seldom_reads_the_session(page: Page) -> None:
    assert await page.open_for(600) == 200
    assert page.reads <= 21  # 60 questions
    page.reads = 0
    assert await page.open_for(600, background=False) == 200
    assert page.reads <= 21


async def _sign_out(page: Page, session: Session) -> None:
    await page.harness.gateway.end_session(session.id_hash)


async def _person(page: Page, session: Session) -> None:
    assert page.harness.gateway.revocation is not None
    await page.harness.gateway.revocation.end_subject(TENANT, session.identity.sub)


async def _idp(page: Page, session: Session) -> None:
    assert page.harness.gateway.revocation is not None
    await page.harness.gateway.revocation.end_idp_session(TENANT, "sid-1")


async def _device(page: Page, session: Session) -> None:
    assert page.harness.gateway.revocation is not None
    await page.harness.gateway.revocation.end_device(TENANT, "d")


@pytest.mark.parametrize("deleted_elsewhere", [False, True])
@pytest.mark.parametrize("end", [_sign_out, _person, _idp, _device])
async def test_what_ends_a_session_ends_the_memory_of_it(
    page: Page, end: Callable[[Page, Session], Awaitable[None]], deleted_elsewhere: bool
) -> None:
    from dataclasses import replace  # noqa: PLC0415

    ((key, session),) = page.harness.sessions._rows.items()
    device = KioskInfo("d", "Hall 3", idle_seconds=60, max_session_minutes=30)
    page.harness.sessions._rows[key] = replace(session, idp_sid="sid-1", kiosk=device)
    assert await page.halt() == 200
    if deleted_elsewhere:  # another replica was first: no row is left to name
        page.harness.sessions._rows.clear()
        assert await page.halt() == 200
    await end(page, session)
    assert await page.halt() == 401


async def test_a_session_ended_on_another_replica_is_forgotten_soon(page: Page) -> None:
    assert await page.halt() == 200
    page.harness.sessions._rows.clear()
    page.now += GLANCE_TTL
    assert await page.halt() == 401


async def test_a_read_that_began_before_the_sign_out_is_not_kept(
    page: Page, monkeypatch: pytest.MonkeyPatch
) -> None:
    gateway = page.harness.gateway
    load = type(gateway).load_session

    async def slow(self: Any, request: Any) -> Session | None:
        session = await load(self, request)
        assert session is not None
        await gateway.end_session(session.id_hash)
        return session

    monkeypatch.setattr(type(gateway), "load_session", slow)
    await page.halt()
    monkeypatch.setattr(type(gateway), "load_session", load)
    assert await page.halt() == 401


async def test_the_answer_keeps_its_form(page: Page) -> None:
    client: httpx.AsyncClient = page.harness.client
    plain = await client.get("/gw/v1/halt")
    assert plain.headers["content-type"] == "application/json"
    assert plain.headers["cache-control"] == "no-store"
    assert "app_stopped" not in plain.json()
    long = await client.get("/gw/v1/halt", params={"app_id": "a" * 129})
    assert long.json()["app_stopped"] is None
