"""Delivery of review and share notices (modul-studio S-14 no. 5, 6; ADR-0080).

The control plane queues one notice per decided review (ADR-0056 path: it has
no network path of its own). The gateway claims it, reaches every person at
most once and reports counts:

1. **Recipients.** Named people come with the notice. Members of a group are
   asked at ``papaia-people`` (``GET /v1/people/group-members``) with the
   token of the person who just decided the review, exchanged for the
   audience ``papaia-people`` (security 1.4, RE-98). More than 50 people in
   the target group, the whole organisation, no person token or no lookup
   configured: nobody gets a channel notice, everybody keeps the entry
   "App ansehen" in "Meine Aufgaben". The member list lives only in this
   function's memory: never stored, logged or reported.
2. **Preference.** ``GET /api/v1/preferences/{sub}`` at ``prefs`` with the
   service account ``svc-studio-notify`` (role ``prefs-read``, audience
   ``papaia-prefs``, W-16). The answer must hold exactly the five fields;
   anything else counts as no answer, and the defaults of a person who never
   saved apply. Values are kept at most 300 s.
3. **Quiet hours.** A named person in quiet hours is handed back to the
   control plane until they end; a group member keeps only the task entry,
   because the member list is not kept for later.
4. **Channel.** The preferred channel, and at once the fallback channel when
   the preferred one fails (no verified address, relay error, hint refused).
   Mail: the notification template (subject "Aufgabe: …", first line
   "Aus Studio", footer with the way to "Benachrichtigungen"; sender name is
   the installation's name, PLT-78 with Ä-32). Chat window: a signed hint at
   ``assist-api /hooks/studio`` (Standard Webhooks, own key, W-30) with the
   title line and the link only. A rejection's reason never reaches either:
   the control plane does not even hand it out.

Addresses are the IdP-verified ``email`` of people's own sessions, kept in
memory (like assist-api, ADR 0052 there); without one, mail hands over to
the fallback channel.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import re
import time
import uuid
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, Protocol
from urllib.parse import quote
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx

from papaia_studio_gateway.allowlist import TokenEndpointAllowlist, normalize_endpoint
from papaia_studio_gateway.controlplane import ControlPlaneClient, ControlPlaneError
from papaia_studio_gateway.halt import Effect, HaltGuard
from papaia_studio_gateway.mail import MailDeliveryError
from papaia_studio_gateway.token_exchange import TokenExchangeError, TokenExchanger

__all__ = [
    "GROUP_LIMIT",
    "AddressBook",
    "GroupMembers",
    "NotifyResult",
    "NotifySettings",
    "Preference",
    "PrefsReader",
    "StudioHint",
    "StudioNotifier",
    "compose",
    "is_decision_route",
    "parse_preference",
    "quiet_until",
]

_LOG = logging.getLogger("papaia_studio.gateway.share_notices")


class _NoPersonUrls(logging.Filter):
    """Drops the HTTP client's request lines that name a person in the URL.

    ``prefs`` takes the person's ``sub`` in the path; a group's members must
    never reach a log (RE-98), so those lines are not written at all.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        return "/api/v1/preferences/" not in message and "/v1/people/" not in message


logging.getLogger("httpx").addFilter(_NoPersonUrls())

#: More members than this: only the task entry (RE-98, ISB-G3).
GROUP_LIMIT = 50
#: Readers keep preference values at most this long (D-02, RE-08).
PREFS_CACHE_SECONDS = 300.0
#: The background run leaves fresh notices to the request that decided the review.
BACKGROUND_MIN_AGE = 120
NOTICE_KIND = "studio-notice"
_TIMEOUT = 5.0
_CHANNELS = ("chat_window", "mail")
_FALLBACK_AFTER = (2, 5, 10, 30, 60)
_DAYS = ("mo", "di", "mi", "do", "fr", "sa", "so")
_FIELDS = frozenset(
    {"preferred_channel", "fallback_channel", "fallback_after", "quiet_hours", "time_zone"}
)
_TIME = re.compile(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]")
_SUB = re.compile(r"^[A-Za-z0-9._@:|-]{1,255}$")
_GROUP = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,63}$")
_ADDRESS = re.compile(r"^[^@\s<>,;\"]{1,64}@[A-Za-z0-9.-]{1,253}$")
_DECISION = re.compile(r"^reviews/[0-9a-fA-F-]{36}:(approve|reject)$")


def is_decision_route(method: str, path: str) -> bool:
    """Whether a proxied ``/api/v1/<path>`` call decides a review (and may queue notices)."""
    return method == "POST" and _DECISION.fullmatch(path) is not None


# -- preference -------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Preference:
    """The five notification fields of ``prefs`` (Ä-13)."""

    preferred_channel: str
    fallback_channel: str
    fallback_after: int
    quiet_hours: Mapping[str, Any]
    time_zone: str


#: A person who never saved: chat window first, mail second, no quiet hours.
DEFAULT_PREFERENCE = Preference(
    "chat_window",
    "mail",
    10,
    {"enabled": False, "start": "20:00", "end": "07:00", "days": list(_DAYS)},
    "Europe/Berlin",
)


def _quiet_ok(value: Any) -> bool:
    if not isinstance(value, dict) or set(value) != {"enabled", "start", "end", "days"}:
        return False
    days = value["days"]
    return (
        isinstance(value["enabled"], bool)
        and all(isinstance(value[k], str) and _TIME.fullmatch(value[k]) for k in ("start", "end"))
        and value["start"] != value["end"]
        and isinstance(days, list)
        and all(isinstance(d, str) and d in _DAYS for d in days)
        and len(set(days)) == len(days)
    )


def parse_preference(data: Any) -> Preference:
    """The answer of ``prefs``, checked strictly; raises ``ValueError`` otherwise."""
    if not isinstance(data, dict) or set(data) != _FIELDS:
        raise ValueError("preference answer has other fields")
    after = data["fallback_after"]
    zone = data["time_zone"]
    ok = (
        data["preferred_channel"] in _CHANNELS
        and data["fallback_channel"] in (*_CHANNELS, "none")
        and isinstance(after, int)
        and not isinstance(after, bool)
        and after in _FALLBACK_AFTER
        and _quiet_ok(data["quiet_hours"])
        and isinstance(zone, str)
        and 0 < len(zone) <= 64  # noqa: PLR2004
    )
    if ok:
        try:
            ZoneInfo(zone)
        except (ZoneInfoNotFoundError, ValueError):
            ok = False
    if not ok:
        raise ValueError("preference answer outside the contract")
    return Preference(
        data["preferred_channel"], data["fallback_channel"], after, data["quiet_hours"], zone
    )


def quiet_until(pref: Preference, now: datetime) -> datetime | None:
    """End of the quiet hours ``now`` falls in (UTC), or ``None``.

    ``days`` name the day a quiet period starts on; a period over midnight
    ends on the next day.
    """
    quiet = pref.quiet_hours
    if not quiet.get("enabled"):
        return None
    zone = ZoneInfo(pref.time_zone)
    local = now.astimezone(zone)
    start_h, start_m = (int(x) for x in str(quiet["start"]).split(":"))
    end_h, end_m = (int(x) for x in str(quiet["end"]).split(":"))
    for offset in (0, -1):
        day = (local + timedelta(days=offset)).date()
        if _DAYS[day.weekday()] not in quiet["days"]:
            continue
        begin = datetime(day.year, day.month, day.day, start_h, start_m, tzinfo=zone)
        end = datetime(day.year, day.month, day.day, end_h, end_m, tzinfo=zone)
        if end <= begin:
            end += timedelta(days=1)
        if begin <= local < end:
            return end.astimezone(UTC)
    return None


class PrefsReader:
    """Reads preferences with the service account ``svc-studio-notify``; caches 300 s."""

    def __init__(
        self,
        http: httpx.AsyncClient,
        base_url: str,
        service_token: Callable[[], Awaitable[str]],
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._http = http
        self._base = base_url.rstrip("/")
        self._token = service_token
        self._clock = clock
        self._cache: OrderedDict[str, tuple[float, Preference]] = OrderedDict()

    async def get(self, sub: str) -> Preference:
        """The person's preference, or the defaults when ``prefs`` gives none."""
        if not _SUB.fullmatch(sub) or sub in {".", ".."}:
            # Defence in depth: a dot segment would change the path at ``prefs``.
            return DEFAULT_PREFERENCE
        cached = self._cache.get(sub)
        now = self._clock()
        if cached is not None and cached[0] > now:
            return cached[1]
        pref = DEFAULT_PREFERENCE
        try:
            response = await self._http.get(
                f"{self._base}/api/v1/preferences/{quote(sub, safe='')}",
                headers={"Authorization": f"Bearer {await self._token()}"},
                timeout=_TIMEOUT,
                follow_redirects=False,
            )
            if response.status_code == 200:  # noqa: PLR2004
                pref = parse_preference(response.json())
        except (httpx.HTTPError, ValueError, ServiceTokenError):
            _LOG.warning("notification preference not readable; defaults apply")
        self._cache[sub] = (now + PREFS_CACHE_SECONDS, pref)
        while len(self._cache) > 10_000:  # noqa: PLR2004 - memory bound
            self._cache.popitem(last=False)
        return pref


class ServiceTokenError(RuntimeError):
    """The token of ``svc-studio-notify`` could not be obtained."""


@dataclass
class ServiceToken:
    """Client credentials of ``svc-studio-notify`` for ``papaia-prefs``; kept until near expiry.

    Like every token exchange of the gateway, the endpoint must be an absolute
    https URL on the operator's allowlist; otherwise nothing is sent and the
    secret is not even resolved.
    """

    http: httpx.AsyncClient
    token_endpoint: str
    client_id: str
    secret: Callable[[], str]
    allowlist: TokenEndpointAllowlist
    audience: str = "papaia-prefs"
    clock: Callable[[], float] = time.time
    _token: str | None = field(default=None, repr=False)
    _expires: float = 0.0

    async def __call__(self) -> str:
        now = self.clock()
        if self._token is not None and self._expires - 30 > now:
            return self._token
        endpoint = normalize_endpoint(self.token_endpoint)
        if (
            endpoint is None
            or endpoint[0] != "https"
            or not await self.allowlist.allows(self.token_endpoint)
        ):
            raise ServiceTokenError("token endpoint is not on the allowlist")
        try:
            response = await self.http.post(
                self.token_endpoint,
                data={"grant_type": "client_credentials", "audience": self.audience},
                auth=(self.client_id, self.secret()),
                timeout=_TIMEOUT,
                follow_redirects=False,
            )
            body = response.json() if response.status_code == 200 else {}  # noqa: PLR2004
        except (httpx.HTTPError, ValueError) as exc:
            raise ServiceTokenError(type(exc).__name__) from None
        token = body.get("access_token") if isinstance(body, dict) else None
        if not isinstance(token, str) or not token:
            raise ServiceTokenError("no access token")
        lifetime = body.get("expires_in")
        self._token = token
        self._expires = now + (float(lifetime) if isinstance(lifetime, (int, float)) else 60.0)
        return token


# -- recipients ------------------------------------------------------------------------


class GroupMembers:
    """``papaia-people`` group lookup with the person's exchanged token (RE-98)."""

    def __init__(self, http: httpx.AsyncClient, base_url: str, exchanger: TokenExchanger) -> None:
        self._http = http
        self._base = base_url.rstrip("/")
        self._exchanger = exchanger

    async def members(self, group: str, person_token: str) -> list[str] | None:
        """At most 50 ``sub`` values, or ``None`` for "too many" or any failure."""
        if not _GROUP.fullmatch(group):
            return None
        try:
            token = await self._exchanger.exchange(person_token)
            response = await self._http.get(
                f"{self._base}/v1/people/group-members",
                params={"group": group, "role": "studio-member"},
                headers={"Authorization": f"Bearer {token.access_token}"},
                timeout=_TIMEOUT,
                follow_redirects=False,
            )
            body = response.json() if response.status_code == 200 else None  # noqa: PLR2004
        except (httpx.HTTPError, ValueError, TokenExchangeError):
            _LOG.warning("group members not readable; task entries only")
            return None
        if not isinstance(body, dict) or set(body) != {"members"}:
            return None
        members = body["members"]
        if (
            not isinstance(members, list)
            or len(members) > GROUP_LIMIT
            or not all(isinstance(m, str) and _SUB.fullmatch(m) for m in members)
        ):
            return None
        return list(members)


class AddressBook:
    """IdP-verified addresses from people's own sessions.

    Kept in memory for people this gateway has seen. Somebody who used another
    gateway of the installation, or this one before a restart, is looked up with
    ``stored``: the address in their running session. Nothing is stored for it.
    """

    def __init__(
        self,
        limit: int = 50_000,
        stored: Callable[[str], Awaitable[str | None]] | None = None,
    ) -> None:
        self._limit = limit
        self._stored = stored
        self._rows: OrderedDict[str, str] = OrderedDict()

    def remember(self, sub: str, address: str | None) -> None:
        """Keep ``address`` for ``sub`` when it is one plain address."""
        if address is None or not _ADDRESS.fullmatch(address):
            return
        self._rows[sub] = address
        self._rows.move_to_end(sub)
        while len(self._rows) > self._limit:
            self._rows.popitem(last=False)

    def get(self, sub: str) -> str | None:
        """The verified address, if the person signed in since the gateway started."""
        return self._rows.get(sub)

    async def find(self, sub: str) -> str | None:
        """The verified address from memory or from the person's running session."""
        known = self.get(sub)
        if known is not None or self._stored is None:
            return known
        try:
            found = await self._stored(sub)
        except Exception as exc:  # noqa: BLE001 - a notice falls back, it never breaks the batch
            _LOG.warning("session address not readable", extra={"error": type(exc).__name__})
            return None
        return found if found is not None and _ADDRESS.fullmatch(found) else None

    def forget(self, sub: str) -> None:
        """Drop the address (deprovisioning)."""
        self._rows.pop(sub, None)


# -- texts -----------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class NotifySettings:
    """Fixed parts of every notice."""

    installation_name: str
    #: Studio's public origin; notice links are paths below it.
    console_url: str
    #: Mein Bereich (footer link to "Benachrichtigungen"). The settings require
    #: it while notices are on; ``None`` only in tests of the texts.
    me_url: str | None
    locale: Literal["de", "en"] = "de"


_TEXTS = {
    "de": {
        "module": "Aus Studio",
        "review": "Aufgabe: Prüfung {app}",
        "approved": "{actor} hat Version {n} von ‚{app}‘ geprüft und freigegeben.",
        "shared_now": " Sie ist jetzt mit {group} geteilt.",
        "waits": (
            " Sie läuft noch nicht. Die Verantwortlichen der App schalten sie bei Bedarf frei."
        ),
        "organisation": "der ganzen Organisation",
        "and": " und ",
        "rejected": (
            "{actor} hat Version {n} von ‚{app}‘ abgelehnt. Die Begründung steht in Studio."
        ),
        "shared": "Aufgabe: App ‚{app}‘ ansehen",
        "shared_body": "{actor} hat die App ‚{app}‘ mit Ihnen geteilt.",
        "someone": "Eine Person",
        "open": "Öffnen: {link}",
        "footer": (
            "Sie erhalten diese Mail von Studio, weil Sie Mail als Vorzugs- oder "
            "Ausweichkanal für Benachrichtigungen gewählt haben. Ändern können Sie das "
            "in Mein Bereich unter ‚Benachrichtigungen‘"
        ),
    },
    "en": {
        "module": "From Studio",
        "review": "Task: Review {app}",
        "approved": "{actor} reviewed and approved version {n} of ‘{app}’.",
        "shared_now": " It is now shared with {group}.",
        "waits": " It does not run yet. The app's owners can put it live.",
        "organisation": "the whole organisation",
        "and": " and ",
        "rejected": "{actor} rejected version {n} of ‘{app}’. The reason is in Studio.",
        "shared": "Task: View app ‘{app}’",
        "shared_body": "{actor} shared the app ‘{app}’ with you.",
        "someone": "Someone",
        "open": "Open: {link}",
        "footer": (
            "You receive this mail from Studio because you chose mail as the preferred "
            "or fallback channel for notifications. You can change this in My area "
            "under ‘Notifications’"
        ),
    },
}


def _line(value: Any, limit: int = 120) -> str:
    """One plain line: control characters become spaces, runs of space collapse."""
    text = "".join(" " if ord(c) < 0x20 or ord(c) == 0x7F else c for c in str(value or ""))  # noqa: PLR2004
    return " ".join(text.split())[:limit]


def compose(notice: Mapping[str, Any], settings: NotifySettings) -> tuple[str, str, str]:
    """``(subject, sentence, link)`` of a notice in the installation's language."""
    t = _TEXTS[settings.locale]
    app = _line(notice["title"])
    actor = _line(notice.get("actor_name")) or t["someone"]
    link = settings.console_url.rstrip("/") + str(notice["link"])
    if notice["kind"] == "review_result":
        subject = t["review"].format(app=app)
        if notice.get("decision") == "approved":
            body = t["approved"].format(actor=actor, n=int(notice["version"]), app=app)
            reach = [_line(notice.get("shared_with"), 200)]
            if notice.get("shared_with_organisation"):
                reach.append(t["organisation"])
            if notice.get("waits_for_owner"):
                body += t["waits"]
            reach = [part for part in reach if part]
            if reach:
                body += t["shared_now"].format(group=t["and"].join(reach))
        else:
            body = t["rejected"].format(actor=actor, n=int(notice["version"]), app=app)
    else:
        subject = t["shared"].format(app=app)
        body = t["shared_body"].format(actor=actor, app=app)
    return subject, body, link


def _mail_text(sentence: str, link: str, settings: NotifySettings) -> str:
    t = _TEXTS[settings.locale]
    footer = t["footer"]
    footer += f": {settings.me_url.rstrip('/')}/notifications" if settings.me_url else "."
    return "\n".join(
        [
            t["module"],
            "",
            sentence,
            "",
            t["open"].format(link=link),
            "",
            "-- ",
            footer,
            settings.installation_name,
            "",
        ]
    )


# -- channels --------------------------------------------------------------------------


class StudioHint:
    """Signed hint at ``assist-api /hooks/studio`` (W-30, Standard Webhooks)."""

    def __init__(
        self,
        http: httpx.AsyncClient,
        url: str,
        secret: str,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        key = secret.removeprefix("whsec_")
        self._key = base64.b64decode(key, validate=True)
        if len(self._key) < 32:  # noqa: PLR2004
            raise ValueError("the hint key needs at least 32 bytes")
        self._http = http
        self._url = url
        self._clock = clock

    async def send(
        self, notice_id: str, person: str, kind: str, title: str, link: str | None
    ) -> bool:
        """Whether the assistant showed (or had shown) the hint; one id per notice and person."""
        delivery = str(uuid.uuid5(uuid.NAMESPACE_URL, f"studio-notice:{notice_id}:{person}"))
        now = self._clock()
        data: dict[str, Any] = {"person": person, "kind": kind, "title": title}
        if link:
            data["link"] = link
        body = json.dumps(
            {
                "specversion": "1.0",
                "id": delivery,
                "type": "studio.notification",
                "source": "papaia-studio",
                "time": now.isoformat().replace("+00:00", "Z"),
                "datacontenttype": "application/json",
                "data": data,
            },
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
        stamp = str(int(now.timestamp()))
        signature = hmac.new(
            self._key, f"{delivery}.{stamp}.".encode() + body, hashlib.sha256
        ).digest()
        try:
            response = await self._http.post(
                self._url,
                content=body,
                headers={
                    "content-type": "application/json",
                    "webhook-id": delivery,
                    "webhook-timestamp": stamp,
                    "webhook-signature": "v1," + base64.b64encode(signature).decode(),
                },
                timeout=_TIMEOUT,
                follow_redirects=False,
            )
        except httpx.HTTPError:
            return False
        return response.status_code in {200, 201, 202}


class NoticeMailer(Protocol):
    """The part of :class:`~papaia_studio_gateway.mail.Mailer` notices use."""

    @property
    def configured(self) -> bool: ...

    def build_notice(  # noqa: PLR0913 - the parts of one notice
        self,
        *,
        recipient: str,
        subject: str,
        text: str,
        kind: str,
        sender_name: str | None = None,
    ) -> Any: ...

    async def send(self, message: Any, *, notice: bool = False) -> None: ...


# -- the run ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class NotifyResult:
    """Outcome of one run (for tests and the log)."""

    claimed: int = 0
    notified: int = 0


@dataclass
class _Tally:
    mail: int = 0
    chat_window: int = 0
    failed: int = 0
    task_only: int = 0
    task_only_groups: int = 0
    deferred: list[str] = field(default_factory=list)
    not_before: datetime | None = None

    def report(self) -> dict[str, Any]:
        return {
            "mail": self.mail,
            "chat_window": self.chat_window,
            "failed": self.failed,
            "task_only": self.task_only,
            "task_only_groups": self.task_only_groups,
            "deferred": sorted(self.deferred),
            "not_before": self.not_before.isoformat() if self.not_before else None,
        }


class StudioNotifier:
    """Claims notices, reaches each person once, reports counts."""

    def __init__(  # noqa: PLR0913 - the peers of one delivery
        self,
        *,
        control_plane: ControlPlaneClient,
        prefs: PrefsReader,
        mailer: NoticeMailer,
        hint: StudioHint | None,
        addresses: AddressBook,
        settings: NotifySettings,
        groups: GroupMembers | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        batch: int = 20,
        halt: HaltGuard | None = None,
    ) -> None:
        self._cp = control_plane
        self._prefs = prefs
        self._mailer = mailer
        self._hint = hint
        self._groups = groups
        self.addresses = addresses
        self._settings = settings
        self._clock = clock
        self._batch = batch
        self._halt = halt if halt is not None else HaltGuard()

    async def run_once(
        self, *, person_token: str | None = None, requested_by: str | None = None
    ) -> NotifyResult:
        """Deliver one batch: after a decision (with the person's token) or in the background."""
        if self._halt.stops(Effect.DELIVERY) is not None:
            # Nothing is claimed during a halt (spec S-06) or an update (ADR-0100):
            # the notices stay queued in the control plane and go out afterwards.
            return NotifyResult()
        claim: dict[str, Any] = {"limit": self._batch}
        if requested_by is not None:
            claim["requested_by"] = requested_by
        else:
            claim["min_age_seconds"] = BACKGROUND_MIN_AGE
        try:
            notices = await self._cp.claim_studio_notices(claim)
        except ControlPlaneError:
            _LOG.warning("studio notices could not be claimed")
            return NotifyResult()
        notified = 0
        for notice in notices:
            if self._halt.stops(Effect.DELIVERY) is not None:
                # Set while this batch went out: the rest is not reported, so its
                # lease runs out and the control plane hands it out again.
                break
            tally = await self._deliver(notice, person_token)
            notified += tally.mail + tally.chat_window
            try:
                await self._cp.report_studio_notice(str(notice["id"]), tally.report())
            except ControlPlaneError:
                # The lease runs out and the notice is handed out again.
                _LOG.warning("studio notice outcome could not be reported")
        return NotifyResult(claimed=len(notices), notified=notified)

    async def _recipients(
        self, notice: Mapping[str, Any], person_token: str | None, tally: _Tally
    ) -> tuple[list[str], set[str]]:
        """``(people, named)``: named people first, then group members (memory only)."""
        skip = set(notice.get("skip") or [])
        named = [p for p in notice.get("persons") or [] if p not in skip]
        groups = list(notice.get("groups") or [])
        if notice.get("organisation"):
            tally.task_only_groups += 1
        members: list[str] = []
        resolved = 0
        if groups and (person_token is None or self._groups is None):
            tally.task_only_groups += len(groups)
            groups = []
        for group in groups:
            found = await self._groups.members(group, person_token) if self._groups else None  # type: ignore[arg-type]
            if found is None:
                tally.task_only_groups += 1
                continue
            resolved += 1
            members += found
        people = list(dict.fromkeys([*named, *(m for m in members if m not in skip)]))
        if len(people) > GROUP_LIMIT:
            # More than 50 in the target group: no single notices (S-14 no. 6).
            tally.task_only_groups += resolved
            people = list(dict.fromkeys(named))
            if len(people) > GROUP_LIMIT:
                return [], set()
        return people, set(named)

    async def _deliver(self, notice: Mapping[str, Any], person_token: str | None) -> _Tally:
        tally = _Tally()
        people, named = await self._recipients(notice, person_token, tally)
        subject, sentence, link = compose(notice, self._settings)
        now = self._clock()
        for sub in people:
            pref = await self._prefs.get(sub)
            until = quiet_until(pref, now)
            if until is not None:
                if sub in named:
                    tally.deferred.append(sub)
                    tally.not_before = min(tally.not_before or until, until)
                else:
                    tally.task_only += 1
                continue
            order = [pref.preferred_channel]
            if pref.fallback_channel not in {"none", pref.preferred_channel}:
                order.append(pref.fallback_channel)
            for channel in order:
                if await self._send(
                    channel=channel,
                    notice=notice,
                    sub=sub,
                    subject=subject,
                    sentence=sentence,
                    link=link,
                ):
                    setattr(tally, channel, getattr(tally, channel) + 1)
                    break
            else:
                tally.failed += 1
        return tally

    async def _send(  # noqa: PLR0913 - one notice to one person
        self,
        *,
        channel: str,
        notice: Mapping[str, Any],
        sub: str,
        subject: str,
        sentence: str,
        link: str,
    ) -> bool:
        if channel == "chat_window":
            if self._hint is None:
                return False
            return await self._hint.send(str(notice["id"]), sub, notice["kind"], subject, link)
        address = await self.addresses.find(sub)
        if address is None or not self._mailer.configured:
            return False
        try:
            message = self._mailer.build_notice(
                recipient=address,
                subject=subject,
                text=_mail_text(sentence, link, self._settings),
                kind=NOTICE_KIND,
                sender_name=self._settings.installation_name,
            )
            await self._mailer.send(message, notice=True)
        except (MailDeliveryError, ValueError) as exc:
            _LOG.warning("studio notice mail not delivered", extra={"error": type(exc).__name__})
            return False
        return True
