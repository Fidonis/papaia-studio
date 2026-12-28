"""Mail digest of the works-council feed (M8, ADR-0056).

Members of the works council asked to learn about new presentations without
checking the console every day. The digest is deliberately thin:

* **What may be seen.** App name, purpose category in words, status and
  deadline. The number of users of the app is shown only from the k minimum
  on (``metrics_k_min``, at least 5), so a mail never narrows a group to a
  handful of people. No objection reasons, no names of members or authors, no
  sources or data classes: the mail links to the feed, where the console shows
  the details to signed-in members only.
* **Who receives it.** Holders of ``works_council`` or
  ``works_council_reader`` whose IdP-verified address reached the control
  plane with one of their works-council requests. The address is sealed with
  the data encryption key, outside ``internal_mail_domains`` it is not used,
  and the row is deleted when the person loses the role or is deactivated.
* **Exactly once per period.** The job runs under the job-leader advisory
  lock, and every mail has a period key that is unique per member
  (``weekly:<ISO week>``, ``daily:<date>``, ``new:<publication time>``), so
  replicas and repeated ticks cannot compose a mail twice.
* **No new network path.** The control plane only composes; the gateway
  claims mails over the internal API and submits them with its SMTP settings.

The purpose-category labels repeat the console's (``features/workscouncil``);
a test keeps both lists in step.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from typing import Any, Literal

from sqlalchemy import delete, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.auth import Actor
from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.crypto import DecryptionError
from papaia_studio_control_plane.governance_trail import TrailEventType
from papaia_studio_control_plane.models import (
    App,
    PrincipalRecord,
    WcDigestMail,
    WcDigestSubscription,
    WcFeedItem,
)
from papaia_studio_control_plane.roles import Role
from papaia_studio_control_plane.services.tenant_settings import load_tenant_settings
from papaia_studio_control_plane.services.works_council import waits_for_nobody

__all__ = [
    "CLAIM_LEASE",
    "MAX_ATTEMPTS",
    "PURPOSE_LABELS",
    "ClaimedMail",
    "DigestRecord",
    "DigestSettings",
    "capture_contact",
    "claim_mails",
    "load_settings",
    "mask_address",
    "my_data_record",
    "record_result",
    "run_digest",
    "update_settings",
]

Locale = Literal["de", "en"]
Cadence = Literal["weekly", "daily"]

#: Roles whose holders may read the feed and therefore receive the digest.
MEMBER_ROLES = frozenset({Role.WORKS_COUNCIL.value, Role.WORKS_COUNCIL_READER.value})
#: How long a claimed mail is reserved for one gateway replica.
CLAIM_LEASE = timedelta(minutes=5)
#: Attempts after which a mail is given up (its address and text are dropped).
MAX_ATTEMPTS = 5
#: Rows of the outbox are kept this long as the record that a period was served.
RETENTION = timedelta(days=30)
_PENDING = ("open", "objected", "awaiting_decision")
_ADDRESS_PURPOSE = "wc-digest-address"
_FEED_PATH = "/compliance/works-council"

PURPOSE_LABELS: dict[Locale, dict[str, str]] = {
    "en": {
        "absence_statistics_aggregated": "Absence statistics (aggregated)",
        "training_overview_aggregated": "Training overview (aggregated)",
        "shift_coverage_aggregated": "Shift coverage (aggregated)",
        "workforce_planning": "Workforce planning",
        "volunteer_scheduling": "Volunteer scheduling",
        "employee_ranking": "Ranking of employees",
        "employee_scoring": "Scoring of employees",
        "llm_employee_evaluation": "Evaluation of employees by a language model",
        "emotion_inference": "Inferring emotions",
        "recruitment_screening": "Screening of applicants",
        "performance_reporting": "Performance reporting",
        "access_monitoring": "Access monitoring",
        "behaviour_monitoring": "Behaviour monitoring",
    },
    "de": {
        "absence_statistics_aggregated": "Abwesenheitsstatistik (zusammengefasst)",
        "training_overview_aggregated": "Schulungsübersicht (zusammengefasst)",
        "shift_coverage_aggregated": "Schichtbesetzung (zusammengefasst)",
        "workforce_planning": "Personalplanung",
        "volunteer_scheduling": "Einsatzplanung Ehrenamt",
        "employee_ranking": "Rangfolge von Beschäftigten",
        "employee_scoring": "Bewertung von Beschäftigten",
        "llm_employee_evaluation": "Bewertung von Beschäftigten durch ein Sprachmodell",
        "emotion_inference": "Ableiten von Gefühlen",
        "recruitment_screening": "Vorauswahl von Bewerbungen",
        "performance_reporting": "Leistungsberichte",
        "access_monitoring": "Zugangsüberwachung",
        "behaviour_monitoring": "Verhaltensüberwachung",
    },
}

_TEXTS: dict[Locale, dict[str, str]] = {
    "en": {
        "subject_weekly": "Works council: weekly overview of presented apps ({count})",
        "subject_daily": "Works council: daily overview of presented apps ({count})",
        "subject_new_one": "Works council: new presentation with objection period: {app}",
        "subject_new_many": "Works council: {count} new presentations with objection period",
        "greeting": "Hello,",
        "intro_weekly": "this is the weekly overview of the works-council feed in {org}.",
        "intro_daily": "this is the daily overview of the works-council feed in {org}.",
        "intro_new": "new apps were presented to the works council in {org}. "
        "You can object until the end of the period.",
        "open": "Objection period running",
        "objected": "Objection raised",
        "awaiting_decision": "Decision of the works council needed",
        "decided": "Decided in the last {days} days: {count}",
        "deadline": "period ends {date} ({days} days left)",
        "deadline_today": "period ends {date} (last day)",
        "users": "users of the app: {count}",
        "users_few": "users of the app: fewer than {k}",
        "users_unknown": "users of the app: not known",
        "link": "Details and actions in the feed (sign-in required):",
        "footer": "You receive this mail as a member of the works council. "
        "Change or switch it off in the feed under “Mail reminder”.",
        "automatic": "Automatic message, please do not reply.",
        "org_default": "papaia Studio",
    },
    "de": {
        "subject_weekly": "Betriebsrat: Wochenübersicht der vorgelegten Apps ({count})",
        "subject_daily": "Betriebsrat: Tagesübersicht der vorgelegten Apps ({count})",
        "subject_new_one": "Betriebsrat: neue Vorlage mit Einspruchsfrist: {app}",
        "subject_new_many": "Betriebsrat: {count} neue Vorlagen mit Einspruchsfrist",
        "greeting": "Guten Tag,",
        "intro_weekly": "hier ist die Wochenübersicht des Betriebsrats-Feeds in {org}.",
        "intro_daily": "hier ist die Tagesübersicht des Betriebsrats-Feeds in {org}.",
        "intro_new": "dem Betriebsrat in {org} wurden neue Apps vorgelegt. "
        "Sie können bis zum Ende der Frist widersprechen.",
        "open": "Einspruchsfrist läuft",
        "objected": "Widerspruch eingelegt",
        "awaiting_decision": "Entscheidung des Betriebsrats nötig",
        "decided": "In den letzten {days} Tagen entschieden: {count}",
        "deadline": "Frist endet am {date} (noch {days} Tage)",
        "deadline_today": "Frist endet am {date} (letzter Tag)",
        "users": "Nutzende der App: {count}",
        "users_few": "Nutzende der App: weniger als {k}",
        "users_unknown": "Nutzende der App: nicht bekannt",
        "link": "Einzelheiten und Aktionen im Feed (Anmeldung nötig):",
        "footer": "Sie erhalten diese Mail als Mitglied des Betriebsrats. "
        "Ändern oder abbestellen im Feed unter „Erinnerung per Mail“.",
        "automatic": "Automatische Nachricht, bitte nicht antworten.",
        "org_default": "papaia Studio",
    },
}


@dataclass(frozen=True, slots=True)
class DigestSettings:
    """A member's digest settings as the console shows them."""

    available: bool
    address_known: bool
    address_hint: str | None
    address_refused: bool
    enabled: bool
    cadence: Cadence
    immediate: bool
    locale: Locale | None
    effective_locale: Locale
    last_sent_at: datetime | None


@dataclass(frozen=True, slots=True)
class ClaimedMail:
    """A mail handed to the gateway for delivery."""

    id: uuid.UUID
    to: str
    subject: str
    text: str


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _locale(value: str | None) -> Locale | None:
    if not value:
        return None
    lang = value.strip().lower()[:2]
    return lang if lang in {"de", "en"} else None  # type: ignore[return-value]


def mask_address(address: str) -> str:
    """``w…@example.com``: enough to recognise one's own address, not to read it."""
    local, _, domain = address.partition("@")
    return f"{local[:1]}…@{domain}" if local and domain else "…"


def _domain_allowed(address: str, internal_domains: Sequence[str]) -> bool:
    if not internal_domains:
        return True
    domain = address.rsplit("@", 1)[-1].lower().rstrip(".")
    return domain in {d.lower().rstrip(".") for d in internal_domains}


def _is_member(roles: Iterable[Any]) -> bool:
    return bool(MEMBER_ROLES & {str(r) for r in roles})


def _seal(ctx: AppContext, tenant: str, address: str) -> tuple[bytes, bytes]:
    return ctx.data_sealer.seal(address.encode("utf-8"), tenant=tenant, purpose=_ADDRESS_PURPOSE)


def _open(ctx: AppContext, tenant: str, nonce: bytes | None, cipher: bytes | None) -> str | None:
    if nonce is None or cipher is None:
        return None
    try:
        return ctx.data_sealer.open(nonce, cipher, tenant=tenant, purpose=_ADDRESS_PURPOSE).decode(
            "utf-8"
        )
    except DecryptionError:
        return None


async def _subscription(
    session: AsyncSession, tenant: str, sub: str, *, for_update: bool = False
) -> WcDigestSubscription | None:
    query = select(WcDigestSubscription).where(
        WcDigestSubscription.tenant_id == tenant, WcDigestSubscription.sub == sub
    )
    if for_update:
        query = query.with_for_update()
    return (await session.execute(query)).scalar_one_or_none()


async def _effective_locale(
    session: AsyncSession, tenant: str, row: WcDigestSubscription | None
) -> Locale:
    if row is not None:
        chosen = _locale(row.locale) or _locale(row.idp_locale)
        if chosen is not None:
            return chosen
    return (await load_tenant_settings(session, tenant)).default_locale


# ---------------------------------------------------------------------------
# Member side: address capture and settings
# ---------------------------------------------------------------------------


async def capture_contact(ctx: AppContext, session: AsyncSession, actor: Actor) -> None:
    """Remember the member's verified address and locale from this request.

    Called by the works-council routes only. Without an address in the
    assertion (IdP does not mark it verified) an earlier one is kept; an
    address outside the organisation's mail domains is not stored.
    """
    if not _is_member(actor.principal.roles):
        return
    address = (actor.claims.email or "").strip()
    idp_locale = actor.claims.locale
    if not address and idp_locale is None:
        return
    tenant = actor.tenant
    internal = (await load_tenant_settings(session, tenant)).internal_mail_domains
    usable = bool(address) and "@" in address and _domain_allowed(address, internal)
    row = await _subscription(session, tenant, actor.sub, for_update=True)
    now = ctx.clock()
    if row is None:
        if not usable:
            return
        nonce, cipher = _seal(ctx, tenant, address)
        session.add(
            WcDigestSubscription(
                tenant_id=tenant,
                sub=actor.sub,
                address_nonce=nonce,
                address_ciphertext=cipher,
                idp_locale=idp_locale,
                announced_until=now,
                created_at=now,
                updated_at=now,
            )
        )
        await session.flush()
        return
    changed = False
    if usable and _open(ctx, tenant, row.address_nonce, row.address_ciphertext) != address:
        row.address_nonce, row.address_ciphertext = _seal(ctx, tenant, address)
        changed = True
    if idp_locale is not None and row.idp_locale != idp_locale:
        row.idp_locale = idp_locale
        changed = True
    if changed:
        row.updated_at = now
        await session.flush()


async def load_settings(ctx: AppContext, session: AsyncSession, actor: Actor) -> DigestSettings:
    """The caller's settings (defaults when no row exists yet)."""
    row = await _subscription(session, actor.tenant, actor.sub)
    address = _open(ctx, actor.tenant, row.address_nonce, row.address_ciphertext) if row else None
    claimed = (actor.claims.email or "").strip()
    refused = False
    if address is None and claimed:
        internal = (await load_tenant_settings(session, actor.tenant)).internal_mail_domains
        refused = not _domain_allowed(claimed, internal)
    return DigestSettings(
        available=ctx.settings.wc_digest_enabled,
        address_known=address is not None,
        address_hint=mask_address(address) if address else None,
        address_refused=refused,
        enabled=row.enabled if row else True,
        cadence=row.cadence if row else "weekly",  # type: ignore[arg-type]
        immediate=row.immediate if row else True,
        locale=_locale(row.locale) if row else None,
        effective_locale=await _effective_locale(session, actor.tenant, row),
        last_sent_at=row.last_sent_at if row else None,
    )


async def update_settings(  # noqa: PLR0913 - one argument per setting
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    *,
    enabled: bool,
    cadence: Cadence,
    immediate: bool,
    locale: Locale | None,
) -> DigestSettings:
    """Change the caller's settings; the trail records what changed, not the address."""
    actor.require_role(Role.WORKS_COUNCIL, Role.WORKS_COUNCIL_READER)
    row = await _subscription(session, actor.tenant, actor.sub, for_update=True)
    now = ctx.clock()
    if row is None:
        # No address yet: keep the choice so it applies once one arrives.
        row = WcDigestSubscription(
            tenant_id=actor.tenant, sub=actor.sub, announced_until=now, created_at=now
        )
        session.add(row)
    before = (row.enabled, row.cadence, row.immediate, row.locale)
    row.enabled = enabled
    row.cadence = cadence
    row.immediate = immediate
    row.locale = locale
    row.updated_at = now
    await session.flush()
    if before != (enabled, cadence, immediate, locale):
        await ctx.trail.append(
            session,
            tenant=actor.tenant,
            event_type=TrailEventType.WC_DIGEST_SETTINGS_CHANGED,
            actor_sub=actor.sub,
            now=now,
            data={
                "enabled": enabled,
                "cadence": cadence,
                "immediate": immediate,
                "locale": locale,
            },
        )
    return await load_settings(ctx, session, actor)


@dataclass(frozen=True, slots=True)
class DigestRecord:
    """What the digest keeps about a person, for "My data" (S10, Art. 15 GDPR)."""

    address_hint: str | None
    enabled: bool
    cadence: Cadence
    immediate: bool
    locale: Locale | None
    idp_locale: str | None
    last_sent_at: datetime | None
    created_at: datetime
    pending_mails: int
    served_periods: int


async def my_data_record(
    ctx: AppContext, session: AsyncSession, actor: Actor
) -> DigestRecord | None:
    """The caller's digest subscription and outbox rows; ``None`` when none exist.

    Independent of the caller's current roles: a former member whose row the
    job has not removed yet still sees it. The address is masked like in the
    settings; the full copy comes with an access request.
    """
    row = await _subscription(session, actor.tenant, actor.sub)
    mails = (
        await session.execute(
            select(WcDigestMail.delivered_at, WcDigestMail.failed_at).where(
                WcDigestMail.tenant_id == actor.tenant, WcDigestMail.sub == actor.sub
            )
        )
    ).all()
    if row is None and not mails:
        return None
    pending = sum(1 for delivered, failed in mails if delivered is None and failed is None)
    address = _open(ctx, actor.tenant, row.address_nonce, row.address_ciphertext) if row else None
    return DigestRecord(
        address_hint=mask_address(address) if address else None,
        enabled=row.enabled if row else False,
        cadence=row.cadence if row else "weekly",  # type: ignore[arg-type]
        immediate=row.immediate if row else False,
        locale=_locale(row.locale) if row else None,
        idp_locale=row.idp_locale if row else None,
        last_sent_at=row.last_sent_at if row else None,
        created_at=row.created_at if row else ctx.clock(),
        pending_mails=pending,
        served_periods=len(mails) - pending,
    )


# ---------------------------------------------------------------------------
# Composition (job)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Item:
    id: uuid.UUID
    app_name: str
    purpose_category: str
    status: str
    deadline: datetime | None
    audience_size: int | None
    published_at: datetime
    decided_at: datetime | None
    carried: bool


def _purpose(locale: Locale, code: str) -> str:
    label = PURPOSE_LABELS[locale].get(code)
    return label if label is not None else (code.replace("_", " ").strip() or "–")


def _line(item: _Item, locale: Locale, now: datetime, k_min: int) -> str:
    t = _TEXTS[locale]
    parts = [item.app_name, _purpose(locale, item.purpose_category)]
    if item.status in {"open", "objected"} and item.deadline is not None:
        days = max(0, (item.deadline - now).days)
        date = item.deadline.date().isoformat()
        key = "deadline" if days > 0 else "deadline_today"
        parts.append(t[key].format(date=date, days=days))
    if item.audience_size is None:
        parts.append(t["users_unknown"])
    elif item.audience_size < k_min:
        parts.append(t["users_few"].format(k=k_min))
    else:
        parts.append(t["users"].format(count=item.audience_size))
    return "- " + " · ".join(parts)


def _link(ctx: AppContext, item_id: uuid.UUID | None = None) -> str | None:
    base = ctx.settings.console_url or ctx.settings.principal_issuer
    if not base.startswith(("https://", "http://")):
        return None
    url = base.rstrip("/") + _FEED_PATH
    return f"{url}?item={item_id}" if item_id is not None else url


def _compose_overview(  # noqa: PLR0913 - mail facts
    ctx: AppContext,
    locale: Locale,
    cadence: Cadence,
    org: str,
    items: Sequence[_Item],
    now: datetime,
) -> tuple[str, str, int] | None:
    t = _TEXTS[locale]
    days = 7 if cadence == "weekly" else 1
    since = now - timedelta(days=days)
    pending = [i for i in items if i.status in _PENDING]
    decided = [i for i in items if i.decided_at is not None and i.decided_at > since]
    decided = [i for i in decided if i.status not in _PENDING and not i.carried]
    if not pending and not decided:
        return None
    k_min = ctx.settings.metrics_k_min
    lines = [t["greeting"], "", t[f"intro_{cadence}"].format(org=org)]
    for status in _PENDING:
        group = sorted(
            (i for i in pending if i.status == status),
            key=lambda i: (i.deadline or i.published_at, i.app_name),
        )
        if group:
            lines += ["", f"{t[status]} ({len(group)}):"]
            lines += [_line(i, locale, now, k_min) for i in group]
    if decided:
        lines += ["", t["decided"].format(days=days, count=len(decided))]
    link = _link(ctx)
    if link is not None:
        lines += ["", t["link"], link]
    lines += ["", "-- ", t["footer"], t["automatic"]]
    subject = t[f"subject_{cadence}"].format(count=len(pending))
    return subject, "\n".join(lines) + "\n", len(pending)


def _compose_new(
    ctx: AppContext, locale: Locale, org: str, items: Sequence[_Item], now: datetime
) -> tuple[str, str, int]:
    t = _TEXTS[locale]
    k_min = ctx.settings.metrics_k_min
    ordered = sorted(items, key=lambda i: i.published_at)
    lines = [t["greeting"], "", t["intro_new"].format(org=org), ""]
    lines += [_line(i, locale, now, k_min) for i in ordered]
    link = _link(ctx, ordered[0].id if len(ordered) == 1 else None)
    if link is not None:
        lines += ["", t["link"], link]
    lines += ["", "-- ", t["footer"], t["automatic"]]
    if len(ordered) == 1:
        subject = t["subject_new_one"].format(app=ordered[0].app_name)
    else:
        subject = t["subject_new_many"].format(count=len(ordered))
    return subject[:200], "\n".join(lines) + "\n", len(ordered)


def _period_key(cadence: Cadence, now: datetime, weekday: int, hour: int) -> str | None:
    """Key of the overview that is due at ``now``, or ``None`` before its slot."""
    day = now.astimezone(UTC).date()
    if cadence == "daily":
        slot = datetime.combine(day, time(hour), tzinfo=UTC)
        return f"daily:{day.isoformat()}" if now >= slot else None
    year, week, current = day.isocalendar()
    monday = day - timedelta(days=current - 1)
    slot = datetime.combine(monday + timedelta(days=weekday - 1), time(hour), tzinfo=UTC)
    return f"weekly:{year}-W{week:02d}" if now >= slot else None


async def _items(session: AsyncSession, tenant: str) -> list[_Item]:
    rows = (
        await session.execute(
            select(WcFeedItem, App.name)
            .join(App, App.id == WcFeedItem.app_id)
            .where(
                WcFeedItem.tenant_id == tenant,
                or_(WcFeedItem.status.not_in(("open", "awaiting_decision")), ~waits_for_nobody()),
            )
        )
    ).all()
    return [
        _Item(
            id=item.id,
            app_name=" ".join(str(name).split())[:120],
            purpose_category=item.purpose_category,
            status=item.status,
            deadline=item.objection_deadline,
            audience_size=(item.summary or {}).get("audience_size"),
            published_at=item.published_at,
            decided_at=item.decided_at,
            carried=item.carried_from is not None,
        )
        for item, name in rows
    ]


async def _queue(  # noqa: PLR0913 - outbox row
    session: AsyncSession,
    row: WcDigestSubscription,
    *,
    key: str,
    kind: str,
    locale: Locale,
    mail: tuple[str, str, int],
    now: datetime,
) -> bool:
    subject, body, count = mail
    result = await session.execute(
        insert(WcDigestMail)
        .values(
            id=uuid.uuid4(),
            tenant_id=row.tenant_id,
            sub=row.sub,
            period_key=key,
            kind=kind,
            locale=locale,
            item_count=count,
            address_nonce=row.address_nonce,
            address_ciphertext=row.address_ciphertext,
            subject=subject,
            body=body,
            created_at=now,
        )
        .on_conflict_do_nothing(index_elements=["tenant_id", "sub", "period_key"])
        .returning(WcDigestMail.id)
    )
    return result.scalar_one_or_none() is not None


async def _forget_non_members(session: AsyncSession, now: datetime) -> None:
    """Data minimisation: no address of anyone who is no longer a member."""
    rows = (
        await session.execute(
            select(WcDigestSubscription, PrincipalRecord).outerjoin(
                PrincipalRecord,
                (PrincipalRecord.tenant_id == WcDigestSubscription.tenant_id)
                & (PrincipalRecord.sub == WcDigestSubscription.sub),
            )
        )
    ).all()
    for row, found in rows:
        principal: PrincipalRecord | None = found
        if principal is None or not principal.active or not _is_member(principal.roles or []):
            await session.delete(row)
    await session.execute(delete(WcDigestMail).where(WcDigestMail.created_at < now - RETENTION))


async def run_digest(ctx: AppContext, session: AsyncSession, now: datetime) -> int:
    """Job: compose due overviews and announcements; returns the number of new mails."""
    await _forget_non_members(session, now)
    if not ctx.settings.wc_digest_enabled:
        await session.flush()
        return 0
    subscriptions = (
        (
            await session.execute(
                select(WcDigestSubscription)
                .where(
                    WcDigestSubscription.enabled.is_(True),
                    WcDigestSubscription.address_ciphertext.is_not(None),
                )
                .order_by(WcDigestSubscription.tenant_id, WcDigestSubscription.sub)
                .with_for_update(skip_locked=True)
            )
        )
        .scalars()
        .all()
    )
    composed = 0
    items_by_tenant: dict[str, list[_Item]] = {}
    for row in subscriptions:
        tenant = row.tenant_id
        if tenant not in items_by_tenant:
            items_by_tenant[tenant] = await _items(session, tenant)
        items = items_by_tenant[tenant]
        tenant_settings = await load_tenant_settings(session, tenant)
        org = tenant_settings.display_name or _TEXTS["en"]["org_default"]
        locale = await _effective_locale(session, tenant, row)
        cadence: Cadence = "daily" if row.cadence == "daily" else "weekly"
        if row.immediate:
            new = [
                i
                for i in items
                if i.status == "open"
                and i.deadline is not None
                and not i.carried
                and i.published_at > row.announced_until
            ]
            if new:
                newest = max(i.published_at for i in new)
                new_key = f"new:{newest.astimezone(UTC):%Y%m%dT%H%M%S%f}"
                mail = _compose_new(ctx, locale, org, new, now)
                composed += await _queue(
                    session, row, key=new_key, kind="new_items", locale=locale, mail=mail, now=now
                )
                row.announced_until = newest
        else:
            # Switching announcements back on must not announce old items.
            row.announced_until = max(row.announced_until, now)
        key = _period_key(cadence, now, ctx.settings.wc_digest_weekday, ctx.settings.wc_digest_hour)
        if key is None:
            continue
        overview = _compose_overview(ctx, locale, cadence, org, items, now)
        if overview is not None:
            composed += await _queue(
                session, row, key=key, kind=cadence, locale=locale, mail=overview, now=now
            )
    await session.flush()
    return composed


# ---------------------------------------------------------------------------
# Delivery (internal API for the gateway)
# ---------------------------------------------------------------------------


def _drop_content(mail: WcDigestMail) -> None:
    mail.address_nonce = None
    mail.address_ciphertext = None
    mail.subject = None
    mail.body = None
    mail.claimed_until = None


async def claim_mails(
    ctx: AppContext, session: AsyncSession, limit: int, now: datetime
) -> list[ClaimedMail]:
    """Lease up to ``limit`` undelivered mails to the calling gateway replica.

    Membership and the member's choice are checked again here: someone who
    left the works council or switched the digest off after the mail was
    composed does not receive it.
    """
    rows = (
        (
            await session.execute(
                select(WcDigestMail)
                .where(
                    WcDigestMail.delivered_at.is_(None),
                    WcDigestMail.failed_at.is_(None),
                    WcDigestMail.address_ciphertext.is_not(None),
                    (WcDigestMail.claimed_until.is_(None)) | (WcDigestMail.claimed_until < now),
                )
                .order_by(WcDigestMail.created_at)
                .limit(limit)
                .with_for_update(skip_locked=True)
            )
        )
        .scalars()
        .all()
    )
    out: list[ClaimedMail] = []
    for mail in rows:
        principal = (
            await session.execute(
                select(PrincipalRecord).where(
                    PrincipalRecord.tenant_id == mail.tenant_id, PrincipalRecord.sub == mail.sub
                )
            )
        ).scalar_one_or_none()
        subscription = await _subscription(session, mail.tenant_id, mail.sub)
        address = _open(ctx, mail.tenant_id, mail.address_nonce, mail.address_ciphertext)
        if (
            principal is None
            or not principal.active
            or not _is_member(principal.roles or [])
            or subscription is None
            or not subscription.enabled
            or address is None
            or mail.subject is None
            or mail.body is None
        ):
            mail.failed_at = now
            _drop_content(mail)
            continue
        mail.claimed_until = now + CLAIM_LEASE
        mail.attempts += 1
        out.append(ClaimedMail(id=mail.id, to=address, subject=mail.subject, text=mail.body))
    await session.flush()
    return out


async def record_result(
    ctx: AppContext, session: AsyncSession, mail_id: uuid.UUID, *, delivered: bool, now: datetime
) -> bool:
    """Record the gateway's outcome; ``False`` when the mail is unknown or settled."""
    mail = (
        await session.execute(
            select(WcDigestMail).where(WcDigestMail.id == mail_id).with_for_update()
        )
    ).scalar_one_or_none()
    if mail is None or mail.delivered_at is not None or mail.failed_at is not None:
        return False
    if delivered:
        mail.delivered_at = now
        _drop_content(mail)
        subscription = await _subscription(session, mail.tenant_id, mail.sub)
        if subscription is not None:
            subscription.last_sent_at = now
        await ctx.trail.append(
            session,
            tenant=mail.tenant_id,
            event_type=TrailEventType.WC_DIGEST_SENT,
            actor_sub=None,
            now=now,
            subject={"mail_id": str(mail.id)},
            data={"kind": mail.kind, "items": mail.item_count, "locale": mail.locale},
        )
    elif mail.attempts >= MAX_ATTEMPTS:
        mail.failed_at = now
        _drop_content(mail)
    else:
        mail.claimed_until = None
    await session.flush()
    return True
