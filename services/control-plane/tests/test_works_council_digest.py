"""Works-council mail digest (M8, ADR-0056).

The control plane composes the digest into an outbox under the job leader and
the gateway claims and delivers it. These tests prove what a member receives
(only what the works council may see, in their language, at their cadence),
that nothing is composed twice even by concurrent runs, that the address comes
only from the member's own works-council requests and disappears with the
role, and that the internal delivery protocol leases, settles and records.
"""

from __future__ import annotations

import asyncio
import re
import uuid
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from typing import Any

import pytest
import yaml
from sqlalchemy import select, update

from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.models import (
    ConfigDocument,
    TrailEvent,
    WcDigestMail,
    WcDigestSubscription,
    WcFeedItem,
)
from papaia_studio_control_plane.services import works_council_digest as digest

TEAM = "controlling"
ADMIN = "u-admin"
MEMBER = "u-wc"
ADDRESS = "betriebsrat@example.org"
COUNCIL: dict[str, Any] = {"roles": ("works_council",), "ty_email": ADDRESS, "ty_locale": "en"}
INTERNAL = {"Authorization": "Bearer " + "i" * 40}
REPO = Path(__file__).resolve().parents[3]


def _manifest(slug: str, name: str) -> str:
    return yaml.safe_dump(
        {
            "apiVersion": "papaia-studio/v1",
            "kind": "App",
            "metadata": {
                "slug": slug,
                "name": name,
                "team": TEAM,
                "purpose": "Absence statistics",
                "purpose_category": "absence_statistics_aggregated",
                "retention_days": 30,
            },
            "spec": {
                "runtime": "static",
                "entry": "index.html",
                "visibility": {"reach": "team", "groups": [TEAM]},
                "permissions": [{"kind": "view", "view": "absence-stats"}],
            },
        }
    )


def _next_monday(ctx: AppContext) -> datetime:
    """Midnight (UTC) of the Monday after the current week of the test clock."""
    day = ctx.clock().astimezone(UTC).date()
    monday = day - timedelta(days=day.isoweekday() - 1) + timedelta(days=7)
    return datetime.combine(monday, time(0), tzinfo=UTC)


def _no_overview(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the clock-dependent overview out of tests about announcements."""
    monkeypatch.setattr(digest, "_period_key", lambda *_args: None)


async def _setup(flow: Any, ctx: AppContext, **settings: Any) -> None:
    ctx.settings = ctx.settings.model_copy(
        update={"default_preset": "codetermined", "wc_digest_enabled": True, **settings}
    )
    flow.ctx = ctx
    await flow.touch(ADMIN, roles=("connector_admin",))
    admin = {"roles": ("connector_admin",)}
    source = await flow.api.create_catalog_entry(
        "/api/v1/data-sources/hris",
        ADMIN,
        admin,
        {"name": "hris", "kind": "postgres", "dsn_ref": "env:PAPAIA_STUDIO_SECRET_HR"},
    )
    assert source.status_code == 200, source.text
    view = await flow.api.create_catalog_entry(
        "/api/v1/views/absence-stats",
        ADMIN,
        admin,
        {
            "name": "absence-stats",
            "source": "hris",
            "query": "SELECT team, count(*) AS n FROM absences GROUP BY team",
            "columns": ["team", "n"],
            "data_class": "employee",
            "owner": ADMIN,
            "purpose": "Absence statistics per team",
            "aggregating": True,
            "k_min": 10,
        },
    )
    assert view.status_code == 200, view.text


async def _publish(flow: Any, slug: str, name: str) -> str:
    # Published after the member's address arrived (announcements start then).
    flow.ctx.clock.now += timedelta(minutes=1)
    app = await flow.create_app(slug)
    await flow.set_owners(str(app["id"]))
    await flow.commit(str(app["id"]), {"papaia-studio.yaml": _manifest(slug, name)})
    response = await flow.request_release(str(app["id"]))
    assert response.status_code == 201, response.text
    return str(app["id"])


async def _feed(flow: Any, sub: str = MEMBER, claims: dict[str, Any] = COUNCIL) -> list[Any]:
    response = await flow.api.request("GET", "/api/v1/works-council/feed", sub, claims=claims)
    assert response.status_code == 200, response.text
    return list(response.json()["items"])


async def _run(ctx: AppContext) -> int:
    async with ctx.db.session() as session:
        return await digest.run_digest(ctx, session, ctx.clock())


async def _mails(ctx: AppContext) -> list[WcDigestMail]:
    async with ctx.db.session() as session:
        rows = await session.execute(select(WcDigestMail).order_by(WcDigestMail.created_at))
        return list(rows.scalars())


async def _claim(flow: Any, limit: int = 20) -> list[dict[str, Any]]:
    response = await flow.api.request(
        "POST", "/internal/v1/notice-mail:claim", headers=INTERNAL, json={"limit": limit}
    )
    assert response.status_code == 200, response.text
    return list(response.json()["items"])


async def _result(flow: Any, mail_id: str, delivered: bool) -> bool:
    response = await flow.api.request(
        "POST",
        f"/internal/v1/notice-mail/{mail_id}:result",
        headers=INTERNAL,
        json={"delivered": delivered},
    )
    assert response.status_code == 200, response.text
    return bool(response.json()["recorded"])


async def _settings(flow: Any, sub: str = MEMBER, claims: dict[str, Any] = COUNCIL) -> Any:
    response = await flow.api.request("GET", "/api/v1/works-council/digest", sub, claims=claims)
    assert response.status_code == 200, response.text
    return response.json()


async def _change(flow: Any, body: dict[str, Any], claims: dict[str, Any] = COUNCIL) -> Any:
    response = await flow.api.request(
        "PUT", "/api/v1/works-council/digest", MEMBER, claims=claims, json=body
    )
    assert response.status_code == 200, response.text
    return response.json()


async def _types(ctx: AppContext) -> list[str]:
    async with ctx.db.session() as session:
        return list((await session.execute(select(TrailEvent.event_type))).scalars())


async def test_a_new_item_is_announced_once_with_only_what_the_council_may_see(
    flow: Any, ctx: AppContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    _no_overview(monkeypatch)
    await _setup(flow, ctx)
    # The member opened the feed before: the address arrived with that request.
    assert await _feed(flow) == []
    await _publish(flow, "absences", "Absence cover")
    [item] = await _feed(flow)
    # The users of the app are below the k minimum: never named as a number.
    async with ctx.db.session() as session:
        await session.execute(
            update(WcFeedItem).values(summary={**item["summary"], "audience_size": 3})
        )
    assert await _run(ctx) == 1
    assert await _run(ctx) == 0  # the next tick composes nothing new
    [mail] = await _mails(ctx)
    assert mail.kind == "new_items" and mail.locale == "en" and mail.item_count == 1
    assert mail.subject == "Works council: new presentation with objection period: Absence cover"
    body = mail.body or ""
    assert "Absence cover · Absence statistics (aggregated) · period ends" in body
    assert "21 days left" in body
    assert "users of the app: fewer than 5" in body
    assert f"https://gateway.test/compliance/works-council?item={item['id']}" in body
    # Nothing beyond the feed's headline: no sources, classes, people or addresses.
    for secret in ("absence-stats", "employee", "u-alice", "u-bob", ADDRESS, "hris"):
        assert secret not in body
    assert ADDRESS.encode() not in (mail.address_ciphertext or b"")


async def test_weekly_overview_is_due_from_its_slot_and_composed_once(
    flow: Any, ctx: AppContext
) -> None:
    await _setup(flow, ctx)
    await _feed(flow)
    await _change(flow, {"enabled": True, "cadence": "weekly", "immediate": False})
    await _publish(flow, "absences", "Absence cover")
    monday = _next_monday(ctx)
    ctx.clock.now = monday + timedelta(hours=6)  # type: ignore[attr-defined]
    assert await _run(ctx) == 0  # before the Monday 07:00 slot, announcements off
    ctx.clock.now = monday + timedelta(hours=8)  # type: ignore[attr-defined]
    assert await _run(ctx) == 1
    ctx.clock.now = monday + timedelta(days=3)  # type: ignore[attr-defined]
    assert await _run(ctx) == 0  # same ISO week
    [mail] = await _mails(ctx)
    year, week, _ = monday.isocalendar()
    assert mail.period_key == f"weekly:{year}-W{week:02d}" and mail.kind == "weekly"
    assert mail.subject == "Works council: weekly overview of presented apps (1)"
    assert "Objection period running (1):" in (mail.body or "")
    ctx.clock.now = monday + timedelta(days=7, hours=8)  # type: ignore[attr-defined]
    assert await _run(ctx) == 1
    year, week, _ = (monday + timedelta(days=7)).isocalendar()
    assert (await _mails(ctx))[-1].period_key == f"weekly:{year}-W{week:02d}"


async def test_daily_overview_in_german_and_nothing_when_nothing_happened(
    flow: Any, ctx: AppContext
) -> None:
    await _setup(flow, ctx, wc_digest_hour=6)
    await _feed(flow)
    changed = await _change(
        flow, {"enabled": True, "cadence": "daily", "immediate": False, "locale": "de"}
    )
    assert changed["effective_locale"] == "de" and changed["cadence"] == "daily"
    await _publish(flow, "absences", "Absence cover")
    monday = _next_monday(ctx)
    ctx.clock.now = monday + timedelta(hours=6)  # type: ignore[attr-defined]
    assert await _run(ctx) == 1
    assert await _run(ctx) == 0
    [mail] = await _mails(ctx)
    assert mail.period_key == f"daily:{monday.date().isoformat()}" and mail.locale == "de"
    assert mail.subject == "Betriebsrat: Tagesübersicht der vorgelegten Apps (1)"
    body = mail.body or ""
    assert "Einspruchsfrist läuft (1):" in body
    assert "Abwesenheitsstatistik (zusammengefasst)" in body
    assert "Nutzende der App" in body
    assert "wc.digest_settings_changed" in await _types(ctx)
    # Nothing pending and nothing decided lately: the next day has no overview.
    async with ctx.db.session() as session:
        await session.execute(update(WcFeedItem).values(status="agreed", decided_at=monday))
    ctx.clock.now = monday + timedelta(days=3, hours=6)  # type: ignore[attr-defined]
    assert await _run(ctx) == 0


async def test_concurrent_runs_compose_one_mail(
    flow: Any, ctx: AppContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    _no_overview(monkeypatch)
    await _setup(flow, ctx)
    await _feed(flow)
    await _publish(flow, "absences", "Absence cover")

    async def run() -> int:
        async with ctx.db.session() as session:
            return await digest.run_digest(ctx, session, ctx.clock())

    results = await asyncio.gather(run(), run(), run())
    assert sum(results) == 1
    assert len(await _mails(ctx)) == 1


async def test_opt_out_disabled_switch_and_role_loss_stop_mails(
    flow: Any, ctx: AppContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    _no_overview(monkeypatch)
    await _setup(flow, ctx)
    await _feed(flow)
    await _change(flow, {"enabled": False})
    await _publish(flow, "absences", "Absence cover")
    assert await _run(ctx) == 0
    await _change(flow, {"enabled": True})
    ctx.settings = ctx.settings.model_copy(update={"wc_digest_enabled": False})
    assert await _run(ctx) == 0
    settings = await _settings(flow)
    assert settings["available"] is False and settings["address_known"] is True
    ctx.settings = ctx.settings.model_copy(update={"wc_digest_enabled": True})
    assert await _run(ctx) == 1
    # The member leaves the works council before the gateway delivers.
    await flow.touch(MEMBER, roles=())
    assert await _claim(flow) == []
    [mail] = await _mails(ctx)
    assert mail.failed_at is not None and mail.address_ciphertext is None and mail.body is None
    await _run(ctx)
    async with ctx.db.session() as session:
        assert (await session.execute(select(WcDigestSubscription))).first() is None


async def test_address_only_from_members_and_only_inside_the_mail_domains(
    flow: Any, ctx: AppContext
) -> None:
    await _setup(flow, ctx)
    other = {"roles": ("works_council",), "ty_email": "betriebsrat@private.example"}
    reader = {"roles": ("works_council_reader",), "ty_email": "reader@example.org"}
    outsider = {"roles": ("platform_admin",), "ty_email": "admin@example.org"}
    async with ctx.db.session() as session:
        session.add(
            ConfigDocument(
                tenant_id="acme",
                collection="tenant-settings",
                name="default",
                spec={"internal_mail_domains": ["example.org"]},
                content_hash="0" * 64,
                updated_by=ADMIN,
                updated_at=ctx.clock(),
            )
        )
    assert (await _settings(flow, "u-other", other))["address_refused"] is True
    assert (await _settings(flow, "u-other", other))["address_known"] is False
    reader_view = await _settings(flow, "u-reader", reader)
    assert reader_view["address_known"] is True and reader_view["address_hint"] == "r…@example.org"
    forbidden = await flow.api.request(
        "GET", "/api/v1/works-council/digest", "u-admin2", claims=outsider
    )
    assert forbidden.status_code == 403
    async with ctx.db.session() as session:
        subs = list((await session.execute(select(WcDigestSubscription.sub))).scalars())
    assert subs == ["u-reader"]


async def test_claim_leases_and_results_settle_with_a_trail_entry(
    flow: Any, ctx: AppContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    _no_overview(monkeypatch)
    await _setup(flow, ctx)
    await _feed(flow)
    await _publish(flow, "absences", "Absence cover")
    assert await _run(ctx) == 1
    unauthenticated = await flow.api.request(
        "POST", "/internal/v1/notice-mail:claim", json={"limit": 5}
    )
    assert unauthenticated.status_code == 401
    [claimed] = await _claim(flow)
    assert claimed["to"] == ADDRESS and claimed["subject"].startswith("Works council:")
    assert await _claim(flow) == []  # leased to the first caller
    assert await _result(flow, claimed["id"], delivered=False) is True
    [again] = await _claim(flow)  # a failed attempt is handed out again
    assert again["id"] == claimed["id"]
    assert await _result(flow, again["id"], delivered=True) is True
    assert await _result(flow, again["id"], delivered=True) is False  # already settled
    [mail] = await _mails(ctx)
    assert mail.delivered_at is not None and mail.attempts == 2
    assert mail.address_ciphertext is None and mail.subject is None and mail.body is None
    assert "wc.digest_sent" in await _types(ctx)
    settings = await _settings(flow)
    assert settings["last_sent_at"] is not None
    unknown = await _result(flow, str(uuid.uuid4()), delivered=True)
    assert unknown is False


async def test_a_mail_is_given_up_after_five_failed_attempts(
    flow: Any, ctx: AppContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    _no_overview(monkeypatch)
    await _setup(flow, ctx)
    await _feed(flow)
    await _publish(flow, "absences", "Absence cover")
    await _run(ctx)
    for _ in range(digest.MAX_ATTEMPTS):
        [claimed] = await _claim(flow)
        await _result(flow, claimed["id"], delivered=False)
    assert await _claim(flow) == []
    [mail] = await _mails(ctx)
    assert mail.failed_at is not None and mail.address_ciphertext is None


async def test_lease_expires_when_a_gateway_never_reports(
    flow: Any, ctx: AppContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    _no_overview(monkeypatch)
    await _setup(flow, ctx)
    await _feed(flow)
    await _publish(flow, "absences", "Absence cover")
    await _run(ctx)
    [first] = await _claim(flow)
    ctx.clock.now = ctx.clock.now + digest.CLAIM_LEASE + timedelta(seconds=1)  # type: ignore[attr-defined]
    [second] = await _claim(flow)
    assert second["id"] == first["id"]


def test_mask_and_period_keys() -> None:
    assert digest.mask_address("betriebsrat@example.org") == "b…@example.org"
    assert digest.mask_address("broken") == "…"
    wednesday = datetime(2026, 11, 18, 9, 0, tzinfo=UTC)
    key = digest._period_key  # noqa: SLF001 - pure function under test
    assert key("weekly", wednesday, 3, 9) == "weekly:2026-W47"
    assert key("weekly", wednesday, 3, 10) is None
    assert key("weekly", wednesday, 5, 7) is None
    assert key("weekly", wednesday, 1, 7) == "weekly:2026-W47"
    assert key("daily", wednesday, 1, 9) == "daily:2026-11-18"
    assert key("daily", wednesday, 1, 10) is None


def test_purpose_labels_match_the_console() -> None:
    """Mail texts and console use the same purpose categories."""
    folder = REPO / "apps" / "console" / "src" / "features" / "workscouncil" / "i18n"
    for locale in ("en", "de"):
        source = (folder / f"{locale}.ts").read_text(encoding="utf-8")
        block = source.split("purposes: {", 1)[1].split("}", 1)[0]
        keys = set(re.findall(r"^\s*([a-z_]+):", block, flags=re.MULTILINE))
        assert keys == set(digest.PURPOSE_LABELS[locale]), locale


async def test_my_data_shows_the_digest_subscription_and_pending_mails(
    flow: Any, ctx: AppContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Art. 15 completeness (S10): "My data" names the subscription and its outbox rows."""
    _no_overview(monkeypatch)
    await _setup(flow, ctx)

    async def mine(sub: str = MEMBER, claims: dict[str, Any] = COUNCIL) -> Any:
        response = await flow.api.request("GET", "/api/v1/me/data", sub, claims=claims)
        assert response.status_code == 200, response.text
        return response.json()["works_council_digest"]

    assert await mine() is None
    await _feed(flow)  # the address arrives with a works-council request
    record = await mine()
    assert record["address_hint"] == "b…@example.org"
    assert ADDRESS not in str(record)
    assert record["enabled"] is True and record["cadence"] == "weekly"
    assert record["immediate"] is True and record["idp_locale"] == "en"
    assert record["pending_mails"] == 0 and record["served_periods"] == 0
    await _change(flow, {"enabled": True, "cadence": "daily", "immediate": False, "locale": "de"})
    await _change(flow, {"enabled": True, "cadence": "weekly", "immediate": True, "locale": "de"})
    await _publish(flow, "absences", "Absence cover")
    assert await _run(ctx) == 1
    record = await mine()
    assert record["locale"] == "de" and record["pending_mails"] == 1
    [claimed] = await _claim(flow)
    assert await _result(flow, str(claimed["id"]), delivered=True)
    record = await mine()
    assert record["pending_mails"] == 0 and record["served_periods"] == 1
    # Nobody else sees it, and people without a subscription get none.
    assert await mine("u-other", {}) is None
