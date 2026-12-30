"""Delivery of share and review notices (modul-studio S-14 no. 5, 6; PLT-78 with Ä-32, PLT-84).

The control plane queues one notice per event; the gateway claims it and
reaches every person once over the preferred channel from ``prefs`` (read
with the service account ``svc-studio-notify``), the fallback channel when the
preferred one fails, never during quiet hours. Members of a group are looked
up with the person's exchanged token in ``papaia-people`` (at most 50, never
stored); a bigger group gets only the entry in "Meine Aufgaben". Mails follow
the notification template (subject "Aufgabe: …", first line "Aus Studio",
footer with the way to "Benachrichtigungen"), the chat window gets a signed
hint at ``assist-api /hooks/studio``. The report names counts, never people.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
from datetime import UTC, datetime
from email.message import EmailMessage
from typing import Any

import httpx
import pytest
from test_components import _env

from papaia_studio_gateway.allowlist import TokenEndpointAllowlist
from papaia_studio_gateway.config import ConfigError, load_settings
from papaia_studio_gateway.controlplane import ControlPlaneClient
from papaia_studio_gateway.halt import REASON as HALT_REASON
from papaia_studio_gateway.halt import UPDATE_REASON, Effect
from papaia_studio_gateway.share_notices import (
    GROUP_LIMIT,
    AddressBook,
    GroupMembers,
    NotifySettings,
    PrefsReader,
    ServiceToken,
    ServiceTokenError,
    StudioHint,
    StudioNotifier,
    compose,
    is_decision_route,
    parse_preference,
    quiet_until,
)

APP = "5c0a3e2d-1b4f-4c6d-8e9f-0a1b2c3d4e5f"
NOTICE = "9b3c0a7e-0000-4000-8000-0000000000aa"
GROUP = "6f1c2d9e-0b7a-4c55-9d1e-7a1b2c3d4e5f"
REASON = "Die Spalte Gehalt darf hier nicht erscheinen."
HOOK_KEY = base64.b64encode(b"k" * 32).decode()
NOON = datetime(2026, 11, 24, 11, 0, tzinfo=UTC)  # 12:00 in Berlin
NIGHT = datetime(2026, 11, 24, 21, 30, tzinfo=UTC)  # 22:30 in Berlin
SETTINGS = NotifySettings(
    installation_name="Café Müller",
    console_url="https://studio.example.org",
    me_url="https://me.example.org",
)


def _pref(
    preferred: str = "mail", fallback: str = "chat_window", *, quiet: bool = False
) -> dict[str, Any]:
    return {
        "preferred_channel": preferred,
        "fallback_channel": fallback,
        "fallback_after": 10,
        "quiet_hours": {
            "enabled": quiet,
            "start": "20:00",
            "end": "07:00",
            "days": ["mo", "di", "mi", "do", "fr", "sa", "so"],
        },
        "time_zone": "Europe/Berlin",
    }


def _shared(**overrides: Any) -> dict[str, Any]:
    notice = {
        "id": NOTICE,
        "kind": "app_shared",
        "app_id": APP,
        "version": 3,
        "title": "Urlaubsplan",
        "actor_name": "Alice Autorin",
        "decision": None,
        "shared_with": None,
        "link": "/a/urlaubsplan",
        "persons": [],
        "groups": [GROUP],
        "organisation": False,
        "skip": ["u-alice", "u-bob"],
    }
    notice.update(overrides)
    return notice


def _result(decision: str = "rejected", **overrides: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "kind": "review_result",
        "decision": decision,
        "actor_name": "Carla Prüferin",
        "shared_with": "Vertrieb" if decision == "approved" else None,
        "link": f"/apps/{APP}/versions",
        "persons": ["u-alice"],
        "groups": [],
        "skip": [],
    }
    values.update(overrides)
    return _shared(**values)


class _World:
    """The control plane, ``prefs``, ``papaia-people`` and ``assist-api``, recorded."""

    def __init__(
        self,
        notices: list[dict[str, Any]],
        *,
        members: list[str] | None = None,
        prefs: dict[str, dict[str, Any]] | None = None,
        hook_status: int = 202,
    ) -> None:
        self.notices = notices
        self.members = members if members is not None else []
        self.prefs = prefs or {}
        self.hook_status = hook_status
        self.claims: list[dict[str, Any]] = []
        self.reports: list[tuple[str, dict[str, Any]]] = []
        self.people_calls: list[httpx.Request] = []
        self.prefs_calls: list[httpx.Request] = []
        self.hooks: list[httpx.Request] = []

    def handler(self, request: httpx.Request) -> httpx.Response:  # noqa: PLR0911 - one per peer
        path = request.url.path
        if path == "/internal/v1/studio-notices:claim":
            self.claims.append(json.loads(request.content))
            items, self.notices = self.notices, []
            return httpx.Response(200, json={"items": items})
        if path.startswith("/internal/v1/studio-notices/") and path.endswith(":result"):
            notice_id = path.split("/")[-1].removesuffix(":result")
            self.reports.append((notice_id, json.loads(request.content)))
            return httpx.Response(200, json={"recorded": True})
        if path.startswith("/api/v1/preferences/"):
            self.prefs_calls.append(request)
            sub = path.rsplit("/", 1)[-1]
            return httpx.Response(200, json=self.prefs.get(sub, _pref()))
        if path == "/v1/people/group-members":
            self.people_calls.append(request)
            if len(self.members) > GROUP_LIMIT:
                return httpx.Response(200, json={"too_many": True})
            return httpx.Response(200, json={"members": self.members})
        if path == "/hooks/studio":
            self.hooks.append(request)
            return httpx.Response(self.hook_status)
        return httpx.Response(404)


class _Mailer:
    configured = True

    def __init__(self, *, fail: bool = False) -> None:
        self.sent: list[EmailMessage] = []
        self.fail = fail

    def build_notice(self, **kwargs: Any) -> EmailMessage:
        message = EmailMessage()
        message["From"] = f"{kwargs['sender_name']} <noreply@example.org>"
        message["To"] = kwargs["recipient"]
        message["Subject"] = kwargs["subject"]
        message.set_content(kwargs["text"])
        return message

    async def send(self, message: EmailMessage, *, notice: bool = False) -> None:
        assert notice
        if self.fail:
            from papaia_studio_gateway.mail import MailDeliveryError  # noqa: PLC0415

            raise MailDeliveryError("relay refused")
        self.sent.append(message)


class _Exchanger:
    def __init__(self) -> None:
        self.subjects: list[str] = []

    async def exchange(self, subject_token: str) -> Any:
        from papaia_studio_gateway.token_exchange import ExchangedToken  # noqa: PLC0415

        self.subjects.append(subject_token)
        return ExchangedToken("people-token", 4_102_444_800.0)


def _notifier(
    world: _World,
    mailer: _Mailer | None = None,
    *,
    now: datetime = NOON,
    people: bool = True,
    halt: Any = None,
) -> tuple[StudioNotifier, _Mailer, AddressBook]:
    http = httpx.AsyncClient(transport=httpx.MockTransport(world.handler))
    control_plane = ControlPlaneClient(
        httpx.AsyncClient(transport=httpx.MockTransport(world.handler), base_url="http://cp"),
        internal_secret="internal-secret",
    )

    async def service_token() -> str:
        return "svc-token"

    mailer = mailer or _Mailer()
    addresses = AddressBook()
    for sub in ("u-alice", "u-ben", "u-cem", "u-dora"):
        addresses.remember(sub, f"{sub.removeprefix('u-')}@example.org")
    notifier = StudioNotifier(
        control_plane=control_plane,
        prefs=PrefsReader(http, "http://prefs:8080", service_token),
        mailer=mailer,
        hint=StudioHint(http, "http://assist-api:8080/hooks/studio", HOOK_KEY, clock=lambda: now),
        addresses=addresses,
        settings=SETTINGS,
        groups=GroupMembers(http, "http://people:8080", _Exchanger()) if people else None,
        clock=lambda: now,
        halt=halt,
    )
    return notifier, mailer, addresses


class _Stopped:
    """A guard that stops deliveries from the ``after``-th question on."""

    def __init__(self, reason: str, after: int = 0) -> None:
        self.reason = reason
        self.after = after

    def stops(self, effect: Effect) -> str | None:
        assert effect is Effect.DELIVERY
        self.after -= 1
        return self.reason if self.after < 0 else None


async def test_an_update_during_a_batch_leaves_the_rest_to_the_lease() -> None:
    world = _World([_shared()], members=["u-ben"])
    notifier, mailer, _ = _notifier(world, halt=_Stopped(UPDATE_REASON, after=1))
    await notifier.run_once(person_token="person-token", requested_by="u-carol")
    # Claimed, but neither sent nor reported: the lease runs out and it comes again.
    assert len(world.claims) == 1
    assert mailer.sent == [] and world.reports == []


@pytest.mark.parametrize("reason", [HALT_REASON, UPDATE_REASON])
async def test_nothing_is_claimed_while_the_platform_stops_deliveries(reason: str) -> None:
    world = _World([_shared()], members=["u-ben"])
    notifier, mailer, _ = _notifier(world, halt=_Stopped(reason))
    result = await notifier.run_once(person_token="person-token", requested_by="u-carol")
    assert result.claimed == 0 and result.notified == 0
    # The notice stays queued in the control plane: no claim, no mail, no report.
    assert world.claims == [] and mailer.sent == [] and world.reports == []


# -- group of three, group of fifty-one (ticket tests) -----------------------------------------


async def test_a_group_of_three_gets_three_notices(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    world = _World(
        [_shared()],
        members=["u-ben", "u-cem", "u-dora"],
        prefs={"u-dora": _pref("chat_window", "mail")},
    )
    notifier, mailer, _ = _notifier(world)
    result = await notifier.run_once(person_token="person-token", requested_by="u-carol")
    assert result.notified == 3  # noqa: PLR2004
    assert sorted(m["To"] for m in mailer.sent) == ["ben@example.org", "cem@example.org"]
    (hook,) = world.hooks
    assert json.loads(hook.content)["data"]["person"] == "u-dora"
    # Exactly one notice per person: nobody gets mail and chat window.
    assert "dora@example.org" not in [m["To"] for m in mailer.sent]
    assert world.claims == [{"limit": 20, "requested_by": "u-carol"}]
    (call,) = world.people_calls
    assert call.url.params["group"] == GROUP and call.url.params["role"] == "studio-member"
    assert call.headers["authorization"] == "Bearer people-token"
    (report,) = world.reports
    assert report == (
        NOTICE,
        {
            "mail": 2,
            "chat_window": 1,
            "failed": 0,
            "task_only": 0,
            "task_only_groups": 0,
            "deferred": [],
            "not_before": None,
        },
    )
    # The member list stays in memory: not in the report, not in the log.
    logged = " ".join(r.getMessage() + str(r.__dict__) for r in caplog.records)
    for sub in ("u-ben", "u-cem", "u-dora"):
        assert sub not in json.dumps(report) and sub not in logged


async def test_a_group_of_fifty_one_gets_no_notice_only_the_task_entry() -> None:
    world = _World([_shared()], members=[f"u-{i:03d}" for i in range(51)])
    notifier, mailer, _ = _notifier(world)
    result = await notifier.run_once(person_token="person-token", requested_by="u-carol")
    assert result.notified == 0
    assert mailer.sent == [] and world.hooks == [] and world.prefs_calls == []
    assert world.reports[0][1]["task_only_groups"] == 1


async def test_groups_whose_sum_exceeds_fifty_get_only_task_entries() -> None:
    second = "1a2b3c4d-5e6f-4a1b-8c2d-3e4f5a6b7c8d"
    world = _World([_shared(groups=[GROUP, second])], members=[f"u-{i:03d}" for i in range(30)])
    notifier, mailer, _ = _notifier(world)
    # Both groups answer 30 different members: 60 people in the target group.
    answers = iter([[f"u-{i:03d}" for i in range(30)], [f"u-{i:03d}" for i in range(30, 60)]])

    def members(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/people/group-members":
            return httpx.Response(200, json={"members": next(answers)})
        return world.handler(request)

    notifier._groups._http = httpx.AsyncClient(transport=httpx.MockTransport(members))  # type: ignore[union-attr]  # noqa: SLF001
    await notifier.run_once(person_token="person-token", requested_by="u-carol")
    assert mailer.sent == [] and world.hooks == []
    assert world.reports[0][1]["task_only_groups"] == 2  # noqa: PLR2004


async def test_without_the_person_token_a_group_gets_only_the_task_entry() -> None:
    world = _World([_shared()], members=["u-ben"])
    notifier, mailer, _ = _notifier(world)
    await notifier.run_once()
    assert world.people_calls == [] and mailer.sent == []
    assert world.reports[0][1]["task_only_groups"] == 1
    # The background run leaves notices of a decision to its own request first.
    assert world.claims == [{"limit": 20, "min_age_seconds": 120}]


async def test_without_the_group_lookup_a_group_gets_only_the_task_entry() -> None:
    world = _World([_shared()], members=["u-ben"])
    notifier, mailer, _ = _notifier(world, people=False)
    await notifier.run_once(person_token="person-token", requested_by="u-carol")
    assert world.people_calls == [] and mailer.sent == []
    assert world.reports[0][1]["task_only_groups"] == 1


async def test_owners_and_the_whole_organisation_are_not_notified() -> None:
    world = _World([_shared(organisation=True)], members=["u-alice", "u-ben"])
    notifier, mailer, _ = _notifier(world)
    await notifier.run_once(person_token="person-token", requested_by="u-carol")
    assert [m["To"] for m in mailer.sent] == ["ben@example.org"]
    assert world.reports[0][1]["task_only_groups"] == 1


# -- wording (PLT-78 with Ä-32, oberflaeche 3.5, S-26) -----------------------------------------


async def test_the_share_mail_follows_the_template() -> None:
    world = _World([_shared(groups=[], persons=["u-ben"])])
    notifier, mailer, _ = _notifier(world)
    await notifier.run_once()
    (mail,) = mailer.sent
    assert mail["Subject"] == "Aufgabe: App ‚Urlaubsplan‘ ansehen"
    assert mail["From"].startswith("Café Müller")
    text = mail.get_content()
    assert text.splitlines()[0] == "Aus Studio"
    assert "Alice Autorin hat die App ‚Urlaubsplan‘ mit Ihnen geteilt." in text
    assert "https://studio.example.org/a/urlaubsplan" in text
    assert "Sie erhalten diese Mail von Studio" in text
    assert "https://me.example.org/notifications" in text


async def test_a_rejection_mail_carries_no_reason() -> None:
    world = _World([_result("rejected")])
    notifier, mailer, _ = _notifier(world)
    await notifier.run_once()
    (mail,) = mailer.sent
    assert mail["Subject"] == "Aufgabe: Prüfung Urlaubsplan"
    text = mail.get_content()
    assert text.splitlines()[0] == "Aus Studio"
    assert "Carla Prüferin hat Version 3 von ‚Urlaubsplan‘ abgelehnt." in text
    assert "Die Begründung steht in Studio." in text
    assert REASON not in text
    assert f"https://studio.example.org/apps/{APP}/versions" in text


def test_an_approval_names_the_group_it_is_now_shared_with() -> None:
    subject, body, _ = compose(_result("approved"), SETTINGS)
    assert subject == "Aufgabe: Prüfung Urlaubsplan"
    assert body == (
        "Carla Prüferin hat Version 3 von ‚Urlaubsplan‘ geprüft und freigegeben. "
        "Sie ist jetzt mit Vertrieb geteilt."
    )
    subject, body, _ = compose(_result("approved", shared_with=None), SETTINGS)
    assert body == "Carla Prüferin hat Version 3 von ‚Urlaubsplan‘ geprüft und freigegeben."


def test_titles_become_one_plain_line() -> None:
    subject, body, link = compose(_shared(title="Plan\r\nBcc: x@evil.example"), SETTINGS)
    assert "\n" not in subject and "\r" not in subject
    assert subject == "Aufgabe: App ‚Plan Bcc: x@evil.example‘ ansehen"
    assert link == "https://studio.example.org/a/urlaubsplan"


def test_an_approval_that_waits_for_an_owner_says_that_the_version_does_not_run() -> None:
    notice = _result("approved", shared_with=None, waits_for_owner=True)
    _, body, _ = compose(notice, SETTINGS)
    assert "Sie läuft noch nicht" in body
    _, body, _ = compose({**notice, "waits_for_owner": False}, SETTINGS)
    assert "läuft noch nicht" not in body


def test_the_whole_organisation_is_worded_in_the_installation_language() -> None:
    notice = _result("approved", shared_with=None, shared_with_organisation=True)
    _, body, _ = compose(notice, SETTINGS)
    assert body.endswith("Sie ist jetzt mit der ganzen Organisation geteilt.")
    _, body, _ = compose({**notice, "shared_with": "Vertrieb"}, SETTINGS)
    assert body.endswith("Sie ist jetzt mit Vertrieb und der ganzen Organisation geteilt.")
    english = NotifySettings(
        installation_name="Acme", console_url="https://s.example", me_url=None, locale="en"
    )
    _, body, _ = compose(notice, english)
    assert body.endswith("It is now shared with the whole organisation.")


def test_english_texts_follow_the_installation_language() -> None:
    english = NotifySettings(
        installation_name="Acme", console_url="https://s.example", me_url=None, locale="en"
    )
    subject, body, _ = compose(_shared(), english)
    assert subject == "Task: View app ‘Urlaubsplan’"
    assert body == "Alice Autorin shared the app ‘Urlaubsplan’ with you."


# -- channels after the preference (PLT-84, S-14 no. 6) ----------------------------------------


async def test_the_chat_window_gets_a_signed_hint_without_content() -> None:
    world = _World([_result("rejected")], prefs={"u-alice": _pref("chat_window", "mail")})
    notifier, mailer, _ = _notifier(world)
    await notifier.run_once()
    assert mailer.sent == []
    (hook,) = world.hooks
    body = hook.content
    event = json.loads(body)
    assert event["specversion"] == "1.0"
    assert event["type"] == "studio.notification"
    assert event["data"] == {
        "person": "u-alice",
        "kind": "review_result",
        "title": "Aufgabe: Prüfung Urlaubsplan",
        "link": f"https://studio.example.org/apps/{APP}/versions",
    }
    assert REASON not in body.decode()
    webhook_id, stamp = hook.headers["webhook-id"], hook.headers["webhook-timestamp"]
    assert webhook_id == event["id"]
    expected = hmac.new(
        b"k" * 32, f"{webhook_id}.{stamp}.".encode() + body, hashlib.sha256
    ).digest()
    assert hook.headers["webhook-signature"] == "v1," + base64.b64encode(expected).decode()
    # The same person and notice give the same delivery id: a retry shows once.
    again = StudioHint(
        httpx.AsyncClient(transport=httpx.MockTransport(world.handler)),
        "http://assist-api:8080/hooks/studio",
        HOOK_KEY,
        clock=lambda: NOON,
    )
    await again.send(NOTICE, "u-alice", "review_result", "Aufgabe: Prüfung Urlaubsplan", None)
    assert json.loads(world.hooks[-1].content)["id"] == webhook_id


async def test_a_failing_preferred_channel_hands_over_at_once() -> None:
    world = _World([_result("rejected")])
    notifier, mailer, _ = _notifier(world, _Mailer(fail=True))
    await notifier.run_once()
    assert len(world.hooks) == 1
    assert world.reports[0][1]["chat_window"] == 1


async def test_without_a_verified_address_mail_hands_over_to_the_fallback() -> None:
    world = _World([_shared(groups=[], persons=["u-eve"])])
    notifier, mailer, _ = _notifier(world)
    await notifier.run_once()
    assert mailer.sent == []
    assert json.loads(world.hooks[0].content)["data"]["person"] == "u-eve"


async def test_no_channel_left_counts_as_failed() -> None:
    world = _World(
        [_shared(groups=[], persons=["u-eve"])],
        prefs={"u-eve": _pref("mail", "none")},
        hook_status=404,
    )
    notifier, _, _ = _notifier(world)
    await notifier.run_once()
    assert world.hooks == []
    assert world.reports[0][1]["failed"] == 1


async def test_quiet_hours_hand_named_people_back_until_their_end() -> None:
    world = _World([_result("rejected")], prefs={"u-alice": _pref(quiet=True)})
    notifier, mailer, _ = _notifier(world, now=NIGHT)
    await notifier.run_once()
    assert mailer.sent == [] and world.hooks == []
    report = world.reports[0][1]
    assert report["deferred"] == ["u-alice"]
    assert report["not_before"] == "2026-11-25T06:00:00+00:00"  # 07:00 in Berlin


async def test_group_members_in_quiet_hours_keep_only_the_task_entry() -> None:
    world = _World([_shared()], members=["u-ben"], prefs={"u-ben": _pref(quiet=True)})
    notifier, mailer, _ = _notifier(world, now=NIGHT)
    await notifier.run_once(person_token="person-token", requested_by="u-carol")
    report = world.reports[0][1]
    # The member list is not kept for later: the task entry stays.
    assert report["deferred"] == [] and report["task_only"] == 1
    assert mailer.sent == []


def test_quiet_hours_follow_days_and_the_time_zone() -> None:
    weekdays = parse_preference(
        {
            **_pref(quiet=True),
            "quiet_hours": {
                "enabled": True,
                "start": "20:00",
                "end": "07:00",
                "days": ["mo", "di", "mi", "do", "fr"],
            },
        }
    )
    # Tuesday 22:30 in Berlin: quiet until Wednesday 07:00.
    assert quiet_until(weekdays, NIGHT) == datetime(2026, 11, 25, 6, 0, tzinfo=UTC)
    # Wednesday 06:30 in Berlin started on Tuesday evening: still quiet.
    assert quiet_until(weekdays, datetime(2026, 11, 25, 5, 30, tzinfo=UTC)) is not None
    # Saturday 22:30 is not a listed day.
    assert quiet_until(weekdays, datetime(2026, 11, 28, 21, 30, tzinfo=UTC)) is None
    assert quiet_until(parse_preference(_pref()), NIGHT) is None


@pytest.mark.parametrize(
    "answer",
    [
        {**_pref(), "locale": "de"},
        {k: v for k, v in _pref().items() if k != "time_zone"},
        {**_pref(), "preferred_channel": "sms"},
        {**_pref(), "time_zone": "Mars/Olympus"},
        {**_pref(), "fallback_after": 7},
        {**_pref(), "quiet_hours": {"enabled": True, "start": "25:00", "end": "07:00", "days": []}},
    ],
)
def test_an_answer_outside_the_five_fields_is_refused(answer: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match="preference"):
        parse_preference(answer)


async def test_without_a_usable_preference_the_defaults_apply() -> None:
    world = _World([_result("rejected")], prefs={"u-alice": {**_pref("mail"), "email": "x"}})
    notifier, mailer, _ = _notifier(world)
    await notifier.run_once()
    # Default of a person who never saved: chat window first, mail second.
    assert mailer.sent == [] and len(world.hooks) == 1


async def test_the_preference_is_read_with_the_service_account_and_cached() -> None:
    world = _World([_result("rejected"), _result("approved", id=NOTICE.replace("aa", "ab"))])
    notifier, _, _ = _notifier(world)
    await notifier.run_once()
    (call,) = world.prefs_calls
    assert call.headers["authorization"] == "Bearer svc-token"
    assert call.url.path == "/api/v1/preferences/u-alice"


async def test_a_sub_with_dot_segments_is_never_put_into_the_path() -> None:
    world = _World([])
    http = httpx.AsyncClient(transport=httpx.MockTransport(world.handler))

    async def service_token() -> str:
        return "svc-token"

    reader = PrefsReader(http, "http://prefs:8080", service_token)
    for sub in ("..", ".", "a/b"):
        assert (await reader.get(sub)).preferred_channel == "chat_window"
    assert world.prefs_calls == []
    await reader.get("u-a:b|c@d")
    (call,) = world.prefs_calls
    assert call.url.raw_path == b"/api/v1/preferences/u-a%3Ab%7Cc%40d"


# -- the service account's token endpoint (ISB) ------------------------------------------------

TOKEN_ENDPOINT = "https://idp.example.org/realms/acme/protocol/openid-connect/token"


def _service_token(endpoint: str, sent: list[httpx.Request]) -> ServiceToken:
    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(200, json={"access_token": "svc-token", "expires_in": 300})

    return ServiceToken(
        httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        endpoint,
        "svc-studio-notify",
        lambda: "client-secret",
        allowlist=TokenEndpointAllowlist([TOKEN_ENDPOINT]),
    )


async def test_the_service_secret_goes_only_to_an_allowlisted_https_endpoint() -> None:
    sent: list[httpx.Request] = []
    assert await _service_token(TOKEN_ENDPOINT, sent)() == "svc-token"
    assert len(sent) == 1
    for endpoint in (
        "https://other.example.org/token",
        "http://idp.example.org/realms/acme/protocol/openid-connect/token",
    ):
        with pytest.raises(ServiceTokenError, match="allowlist"):
            await _service_token(endpoint, sent)()
    # Refused before anything was sent: the secret never left the gateway.
    assert len(sent) == 1


def _notice_env(**overrides: str) -> dict[str, str]:
    values = {
        "PAPAIA_STUDIO_SHARE_NOTICES_ENABLED": "true",
        "PAPAIA_STUDIO_INSTALLATION_NAME": "Acme",
        "PAPAIA_STUDIO_ME_URL": "https://me.example.org",
        "PAPAIA_STUDIO_PREFS_URL": "http://prefs:8080",
        "PAPAIA_STUDIO_NOTIFY_TOKEN_ENDPOINT": TOKEN_ENDPOINT,
        "PAPAIA_STUDIO_NOTIFY_CLIENT_SECRET_REF": "env:PAPAIA_STUDIO_SECRET_NOTIFY",
    }
    values.update(overrides)
    return _env(**values)


def test_notice_settings_need_https_and_the_me_link() -> None:
    assert load_settings(_notice_env()).share_notices_enabled
    with pytest.raises(ConfigError):
        load_settings(
            _notice_env(PAPAIA_STUDIO_NOTIFY_TOKEN_ENDPOINT="http://idp.example.org/token")
        )
    # Every mail links "Benachrichtigungen" in Mein Bereich (PLT-65-A1, ASS-42-A6).
    env = _notice_env()
    del env["PAPAIA_STUDIO_ME_URL"]
    with pytest.raises(ConfigError, match="me_url"):
        load_settings(env)


# -- addresses and routes ----------------------------------------------------------------------


def test_the_address_book_keeps_only_plain_addresses() -> None:
    book = AddressBook()
    book.remember("u-ben", "ben@example.org")
    book.remember("u-eve", "eve@example.org\r\nBcc: x@evil.example")
    book.remember("u-zoe", "not an address")
    assert book.get("u-ben") == "ben@example.org"
    assert book.get("u-eve") is None and book.get("u-zoe") is None
    book.forget("u-ben")
    assert book.get("u-ben") is None


async def test_an_address_this_gateway_has_not_seen_comes_from_the_running_session() -> None:
    asked: list[str] = []
    held = {"u-eve": "eve@example.org", "u-bad": "a@example.org\r\nBcc: x@evil.example"}

    async def stored(sub: str) -> str | None:
        asked.append(sub)
        if sub == "u-down":
            raise RuntimeError("database away")
        return held.get(sub)

    book = AddressBook(stored=stored)
    book.remember("u-ben", "ben@example.org")
    assert await book.find("u-ben") == "ben@example.org"
    assert asked == []
    assert await book.find("u-eve") == "eve@example.org"
    # The session is asked again each time: after a sign-out there is no address left.
    held.clear()
    assert await book.find("u-eve") is None
    assert [await book.find(s) for s in ("u-bad", "u-down", "u-none")] == [None, None, None]


async def test_a_notice_reaches_a_person_who_used_another_gateway() -> None:
    world = _World([_shared(persons=["u-zoe"], groups=[])])
    notifier, mailer, _ = _notifier(world)

    async def stored(sub: str) -> str | None:
        return "zoe@example.org" if sub == "u-zoe" else None

    notifier.addresses = AddressBook(stored=stored)
    await notifier.run_once()
    assert [m["To"] for m in mailer.sent] == ["zoe@example.org"]


@pytest.mark.parametrize(
    ("method", "path", "expected"),
    [
        ("POST", f"reviews/{APP}:approve", True),
        ("POST", f"reviews/{APP}:reject", True),
        ("GET", f"reviews/{APP}:approve", False),
        ("POST", f"reviews/{APP}:claim", False),
        ("POST", f"reviews/{APP}/x:approve", False),
        ("POST", "apps/x/shares", False),
    ],
)
def test_only_review_decisions_trigger_delivery(method: str, path: str, *, expected: bool) -> None:
    assert is_decision_route(method, path) is expected


# -- trigger in the proxy ----------------------------------------------------------------------


class _Recorder:
    """Stands in for the notifier inside the gateway."""

    def __init__(self) -> None:
        self.addresses = AddressBook()
        self.runs: list[dict[str, Any]] = []

    async def run_once(self, **kwargs: Any) -> None:
        self.runs.append(kwargs)


async def test_a_decision_through_the_console_delivers_with_the_persons_token() -> None:
    from gateway_testkit import FakeControlPlane, build_harness, default_identity  # noqa: PLC0415

    from papaia_studio_gateway.web import CSRF_HEADER  # noqa: PLC0415

    h = build_harness(FakeControlPlane())
    recorder = _Recorder()
    h.gateway.share_notices = recorder  # type: ignore[assignment]
    await h.login(default_identity(sub="u-carol", email="carol@example.org"))
    response = await h.client.post(
        f"/api/v1/reviews/{APP}:approve",
        json={"role": "team_reviewer"},
        headers={CSRF_HEADER: h.csrf},
    )
    assert response.is_success, response.text
    for task in list(h.gateway.pending_notices):
        await task
    assert recorder.runs == [{"person_token": h.idp_token, "requested_by": "u-carol"}]
    assert recorder.addresses.get("u-carol") == "carol@example.org"
    # Any other call starts nothing.
    await h.client.get("/api/v1/apps", headers={CSRF_HEADER: h.csrf})
    assert len(recorder.runs) == 1
