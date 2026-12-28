"""``/api/v1/me/section``: Studio's module API for the personal area (S-23, contract version 2).

======================================================  =========================================
``GET  /me/section``                                    every group the person may use
``PUT  /me/section/{group}``                            replace a settings group
``GET  /me/section/data/summary``                       counts per category, never content
``GET  /me/section/data/export``                        the person's own data (fresh sign-in)
``POST /me/section/data/{category}/erase``              delete a list (fresh sign-in, receipt)
``POST /me/section/data/{category}/erasure-request``    ask for deletion or correction (receipt)
======================================================  =========================================

Only the channel ``me`` reaches these routes (the gateway verified a person
token of the audience ``papaia-studio-me``; the control plane checks the
channel again from the signed assertion). The person is always the
assertion's subject. Every answer is ``no-store``; errors are contract errors
(``application/problem+json`` with the contract ``code``).
"""

from __future__ import annotations

import json
import re
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any, Final, Literal

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.api.my_data import MAX_NOTE, open_self_request, store_row_counts
from papaia_studio_control_plane.auth import Actor
from papaia_studio_control_plane.context import ActorDep, AppContext, ContextDep, SessionDep
from papaia_studio_control_plane.errors import ProblemError
from papaia_studio_control_plane.models import (
    App,
    AppOwner,
    LegacyTool,
    PrincipalRecord,
    ProblemReport,
    QualificationEvidence,
    ReviewerDeputy,
    SubjectRequest,
)
from papaia_studio_control_plane.services import flow_requests, personal_apps
from papaia_studio_control_plane.services import me_section as section
from papaia_studio_control_plane.services.me_declaration import DECLARATION, MODULE
from papaia_studio_control_plane.services.me_section import MeError, Stored
from papaia_studio_control_plane.services.runner import problem_message, visible_apps

__all__ = ["router"]

router = APIRouter(prefix="/me/section", tags=["people"])

_NO_STORE: Final = {"Cache-Control": "no-store"}
_PROBLEM: Final = "application/problem+json"
_CORRELATION: Final = re.compile(r"[A-Za-z0-9-]{1,64}")
_CONTROL: Final = re.compile(
    "[\x00-\x09\x0b-\x1f\x7f<>\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff]"
)
_SELF_ERASED: Final = ("favourites", "recent_apps", "started_processes")

#: Purpose and retention of each category, as the summary shows them.
_CATEGORY_TEXTS: Final[dict[str, dict[str, Any]]] = {
    "favourites": {
        "title": {"de": "Favoriten", "en": "Favourites"},
        "purpose": {
            "de": "Damit Sie Ihre Apps schnell wiederfinden.",
            "en": "So you find your apps again quickly.",
        },
        "retention": {
            "de": "Bis Sie den Stern entfernen oder die App gelöscht wird.",
            "en": "Until you remove the star or the app is deleted.",
        },
    },
    "recent_apps": {
        "title": {"de": "Zuletzt genutzte Apps", "en": "Recently used apps"},
        "purpose": {
            "de": "Zeigt die Apps, die Sie zuletzt geöffnet haben, ohne Zeitpunkt.",
            "en": "Shows the apps you opened last, without any time.",
        },
        "retention": {
            "de": "Die letzten acht; bis Sie die Liste löschen oder ausschalten.",
            "en": "The last eight; until you delete the list or switch it off.",
        },
    },
    "started_processes": {
        "title": {"de": "Gestartete Abläufe", "en": "Started workflows"},
        "purpose": {
            "de": "Zeigt Ihnen in Apps, was aus Ihren Anträgen geworden ist.",
            "en": "Shows you in apps what became of your requests.",
        },
        "retention": {
            "de": "90 Tage oder bis Sie die Liste löschen; der Ablauf bleibt in Flow.",
            "en": "90 days or until you delete the list; the workflow run stays in Flow.",
        },
    },
    "process_requests": {
        "title": {"de": "Angefragte Abläufe", "en": "Requested workflows"},
        "purpose": {
            "de": "Damit die Verwaltung einen Ablauf für Apps freischaltet und Ihnen antwortet.",
            "en": "So the administration enables a workflow for apps and answers you.",
        },
        "retention": {
            "de": "Offen höchstens 90 Tage, nach der Antwort noch 90 Tage.",
            "en": "Open for at most 90 days, and 90 more days after the answer.",
        },
    },
    "owned_apps": {
        "title": {"de": "Apps in Ihrer Verantwortung", "en": "Apps you are responsible for"},
        "purpose": {
            "de": "Jede App hat Verantwortliche für Prüfung und Rückfragen.",
            "en": "Every app has responsible people for review and questions.",
        },
        "retention": {
            "de": "Solange die App besteht; das Team übergibt die Verantwortung.",
            "en": "As long as the app exists; the team hands the responsibility over.",
        },
    },
    "app_rows": {
        "title": {"de": "Einträge in Apps", "en": "Entries in apps"},
        "purpose": {
            "de": "Apps Ihres Teams speichern Einträge, die Sie nennen.",
            "en": "Apps of your team store entries that name you.",
        },
        "retention": {
            "de": "Wie die App es festlegt; Löschung auf Antrag beim Datenschutz.",
            "en": "As the app decides; deletion on request to data protection.",
        },
    },
    "profile": {
        "title": {"de": "Profil", "en": "Profile"},
        "purpose": {
            "de": "Name, Abteilung, Rollen und Gruppen aus der Anmeldung, für Rechte.",
            "en": "Name, department, roles and groups from your sign-in, for access rights.",
        },
        "retention": {
            "de": "Bis zum Austritt; Änderungen kommen aus der zentralen Anmeldung.",
            "en": "Until you leave; changes come from the central sign-in.",
        },
    },
    "qualifications": {
        "title": {"de": "Qualifikationen", "en": "Qualifications"},
        "purpose": {
            "de": "Nachweise, welche Apps Sie bauen und prüfen dürfen.",
            "en": "Evidence of which apps you may build and review.",
        },
        "retention": {
            "de": "Bis zum Ablauf des Nachweises oder bis zum Austritt.",
            "en": "Until the evidence expires or you leave.",
        },
    },
    "legacy_tools": {
        "title": {"de": "Altwerkzeuge in Ihrer Verantwortung", "en": "Legacy tools you look after"},
        "purpose": {
            "de": "Jedes erfasste Altwerkzeug hat Verantwortliche und Vertretung.",
            "en": "Every registered legacy tool has a responsible person and a deputy.",
        },
        "retention": {
            "de": "Bis das Werkzeug abgelöst ist; das Team übergibt die Verantwortung.",
            "en": "Until the tool is retired; the team hands the responsibility over.",
        },
    },
    "problem_reports": {
        "title": {"de": "Ihre Problemmeldungen", "en": "Your problem reports"},
        "purpose": {
            "de": "Damit die Verantwortlichen einer App Fehler beheben und Ihnen antworten.",
            "en": "So the people responsible for an app fix problems and answer you.",
        },
        "retention": {
            "de": "Solange die App besteht; die Meldung trägt nur ein Pseudonym.",
            "en": "As long as the app exists; the report carries only a pseudonym.",
        },
    },
    "deputies": {
        "title": {"de": "Vertretungen", "en": "Deputies"},
        "purpose": {
            "de": "Wer Sie bei Prüfungen vertritt und wen Sie vertreten.",
            "en": "Who stands in for you in reviews and for whom you stand in.",
        },
        "retention": {
            "de": "Für den eingetragenen Zeitraum; änderbar in der Konsole.",
            "en": "For the period entered; you change it in the console.",
        },
    },
}


def _answer(status: int, body: dict[str, Any], *, etag: str | None = None) -> JSONResponse:
    headers = dict(_NO_STORE)
    if etag is not None:
        headers["ETag"] = etag
    return JSONResponse(body, status_code=status, headers=headers)


def _problem(error: MeError) -> JSONResponse:
    return JSONResponse(
        error.body(), status_code=error.status, media_type=_PROBLEM, headers=dict(_NO_STORE)
    )


def _correlation(request: Request) -> str | None:
    value = request.headers.get("x-papaia-correlation-id")
    return value if value is not None and _CORRELATION.fullmatch(value) else None


async def _json_object(request: Request) -> dict[str, Any]:
    raw = await request.body()
    try:
        value = json.loads(raw or b"null")
    except (ValueError, RecursionError):
        raise MeError(400, "malformed_request", detail="The body is not JSON.") from None
    if not isinstance(value, dict):
        raise MeError(400, "malformed_request", detail="The body must be a JSON object.")
    return value


async def _once(
    request: Request,
    session: SessionDep,
    actor: Actor,
    key: str,
    work: Callable[[], Awaitable[Stored]],
) -> Stored:
    """Run ``work`` once per key: a repeat answers the first answer, another request 409."""
    digest = section.request_digest(request.method, request.url.path, await request.body())
    stored = await section.recall(session, actor, key, digest)
    if stored is not None:
        return stored
    answer = await work()
    await section.remember(session, actor, key, digest, answer)
    return answer


# --------------------------------------------------------------------- groups


@router.get("", include_in_schema=False)
async def read_all(ctx: ContextDep, session: SessionDep, actor: ActorDep) -> Response:
    """Every group the person may use, with values and ETag."""
    groups = await section.read_groups(ctx, session, actor)
    return _answer(
        200,
        {
            "contract": 2,
            "module": MODULE,
            "groups": {gid: {"etag": g.etag, "values": g.values} for gid, g in groups.items()},
        },
    )


@router.put("/{group_id}", include_in_schema=False)
async def replace_group(
    group_id: str, request: Request, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> Response:
    """Replace a settings group (``If-Match`` and ``Idempotency-Key`` required)."""
    try:
        spec = section.group_spec(group_id)
        if spec is None:
            raise MeError(404, "unknown_group")
        groups = await section.read_groups(ctx, session, actor)
        if group_id not in groups:
            raise MeError(403, "forbidden")
        if_match = request.headers.get("if-match")
        if if_match is None:
            raise MeError(428, "precondition_required")
        key = section.checked_key(request.headers.get("idempotency-key"))

        async def work() -> Stored:
            body = await _json_object(request)
            values, errors = section.validate_settings(spec, body)
            if errors:
                raise MeError(422, "invalid", errors=errors)
            operation_id = section.new_operation_id()
            state = await section.write_group(
                ctx,
                session,
                actor,
                group_id,
                values,
                expected_etag=if_match,
                operation_id=operation_id,
                correlation_id=_correlation(request),
            )
            return Stored(
                200, {"etag": state.etag, "values": state.values, "operation_id": operation_id}
            )

        answer = await _once(request, session, actor, key, work)
    except MeError as error:
        return _problem(error)
    return _answer(answer.status, answer.body, etag=str(answer.body["etag"]))


# ----------------------------------------------------------------------- data


async def _owned(session: SessionDep, actor: Actor) -> list[dict[str, str]]:
    rows = (
        await session.execute(
            select(App.slug, App.name, AppOwner.role)
            .join(AppOwner, AppOwner.app_id == App.id)
            .where(AppOwner.tenant_id == actor.tenant, AppOwner.sub == actor.sub)
            .order_by(App.slug)
        )
    ).all()
    return [{"slug": slug, "name": name, "role": role} for slug, name, role in rows]


async def _profile(session: AsyncSession, actor: Actor) -> PrincipalRecord | None:
    return (
        await session.execute(
            select(PrincipalRecord).where(
                PrincipalRecord.tenant_id == actor.tenant, PrincipalRecord.sub == actor.sub
            )
        )
    ).scalar_one_or_none()


async def _qualifications(session: AsyncSession, actor: Actor) -> list[QualificationEvidence]:
    return list(
        (
            await session.execute(
                select(QualificationEvidence)
                .where(
                    QualificationEvidence.tenant_id == actor.tenant,
                    QualificationEvidence.sub == actor.sub,
                )
                .order_by(QualificationEvidence.achieved_at, QualificationEvidence.id)
            )
        ).scalars()
    )


async def _legacy_tools(session: AsyncSession, actor: Actor) -> list[LegacyTool]:
    return list(
        (
            await session.execute(
                select(LegacyTool)
                .where(
                    LegacyTool.tenant_id == actor.tenant,
                    or_(
                        LegacyTool.accountable_sub == actor.sub, LegacyTool.deputy_sub == actor.sub
                    ),
                )
                .order_by(LegacyTool.name, LegacyTool.id)
            )
        ).scalars()
    )


async def _problem_reports(
    ctx: AppContext, session: AsyncSession, actor: Actor
) -> list[ProblemReport]:
    """Every report the person filed (found by their trail pseudonym), newest first."""
    pseudonym = await ctx.trail.pseudonymize(session, actor.tenant, actor.sub)
    return list(
        (
            await session.execute(
                select(ProblemReport)
                .where(
                    ProblemReport.tenant_id == actor.tenant,
                    ProblemReport.reporter_pseudonym == pseudonym,
                )
                .order_by(ProblemReport.created_at.desc(), ProblemReport.id)
            )
        ).scalars()
    )


async def _deputies(session: AsyncSession, actor: Actor) -> list[ReviewerDeputy]:
    return list(
        (
            await session.execute(
                select(ReviewerDeputy)
                .where(
                    ReviewerDeputy.tenant_id == actor.tenant,
                    or_(
                        ReviewerDeputy.principal_sub == actor.sub,
                        ReviewerDeputy.deputy_sub == actor.sub,
                    ),
                )
                .order_by(ReviewerDeputy.valid_from, ReviewerDeputy.id)
            )
        ).scalars()
    )


@router.get("/data/summary", include_in_schema=False)
async def summary(ctx: ContextDep, session: SessionDep, actor: ActorDep) -> Response:
    """Counts per category with purpose and retention; never content."""
    favourites, recent = await personal_apps.counts(session, actor)
    rows = await store_row_counts(ctx, session, actor)
    counts = {
        "favourites": favourites,
        "recent_apps": recent,
        "started_processes": len(await flow_requests.runs_of(session, actor.tenant, actor.sub)),
        "process_requests": len(
            await flow_requests.enable_requests_of(session, actor.tenant, actor.sub)
        ),
        "owned_apps": len(await _owned(session, actor)),
        "app_rows": sum(int(str(r["rows"])) for r in rows),
        "profile": 0 if await _profile(session, actor) is None else 1,
        "qualifications": len(await _qualifications(session, actor)),
        "legacy_tools": len(await _legacy_tools(session, actor)),
        "problem_reports": len(await _problem_reports(ctx, session, actor)),
        "deputies": len(await _deputies(session, actor)),
    }
    categories = [
        {
            "id": category["id"],
            "title": _CATEGORY_TEXTS[category["id"]]["title"],
            "count": counts[category["id"]],
            "data_class": "personal",
            "purpose": _CATEGORY_TEXTS[category["id"]]["purpose"],
            "retention": _CATEGORY_TEXTS[category["id"]]["retention"],
        }
        for category in DECLARATION["data"]["categories"]
    ]
    return _answer(200, {"contract": 2, "categories": categories})


def _iso(value: datetime) -> str:
    return value.isoformat().replace("+00:00", "Z")


def _iso_or_none(value: datetime | None) -> str | None:
    return None if value is None else _iso(value)


def _profile_out(record: PrincipalRecord | None) -> dict[str, Any] | None:
    if record is None:
        return None
    return {
        "display_name": record.display_name,
        "user_name": record.user_name,
        "department": record.department,
        "account_type": record.account_type,
        "roles": sorted(str(r) for r in record.roles),
        "groups": sorted(str(g) for g in record.groups),
        "qualification": record.qualification,
        "active": record.active,
        "created_at": _iso(record.created_at),
        "last_seen_at": _iso_or_none(record.last_seen_at),
    }


async def _personal_records(ctx: AppContext, session: AsyncSession, actor: Actor) -> dict[str, Any]:
    """Profile, qualifications, legacy tools, problem reports and deputies for the export."""
    names = {item.app.id: item.app.name for item in await visible_apps(session, actor)}
    deputies = await _deputies(session, actor)
    others = {d.deputy_sub if d.principal_sub == actor.sub else d.principal_sub for d in deputies}
    display = {
        sub: name
        for sub, name in await session.execute(
            select(PrincipalRecord.sub, PrincipalRecord.display_name).where(
                PrincipalRecord.tenant_id == actor.tenant, PrincipalRecord.sub.in_(others)
            )
        )
    }
    return {
        "profile": _profile_out(await _profile(session, actor)),
        "qualifications": [
            {
                "level": q.level,
                "source": q.source,
                "achieved_at": _iso(q.achieved_at),
                "valid_until": _iso_or_none(q.valid_until),
                "revoked_at": _iso_or_none(q.revoked_at),
            }
            for q in await _qualifications(session, actor)
        ],
        "legacy_tools": [
            {
                "name": t.name,
                "kind": t.kind,
                "team": t.team,
                "status": t.status,
                "role": "accountable" if t.accountable_sub == actor.sub else "deputy",
            }
            for t in await _legacy_tools(session, actor)
        ],
        "problem_reports": [
            {
                "support_code": r.support_code,
                "category": r.category,
                "status": r.status,
                # the app is named only while the person can still open it
                "app_name": names.get(r.app_id),
                "message": problem_message(ctx, r),
                "created_at": _iso(r.created_at),
            }
            for r in await _problem_reports(ctx, session, actor)
        ],
        "deputies": [
            {
                "as": "principal" if d.principal_sub == actor.sub else "deputy",
                # the other person as the console shows them, never their subject
                "other": display.get(
                    d.deputy_sub if d.principal_sub == actor.sub else d.principal_sub
                ),
                "roles": sorted(str(r) for r in d.roles),
                "valid_from": _iso(d.valid_from),
                "valid_until": _iso(d.valid_until),
            }
            for d in deputies
        ],
    }


@router.get("/data/export", include_in_schema=False)
async def export(ctx: ContextDep, session: SessionDep, actor: ActorDep) -> Response:
    """The person's own data, built on every call and never stored (fresh sign-in)."""
    now = ctx.clock()
    try:
        section.require_fresh_sign_in(actor, now)
    except MeError as error:
        return _problem(error)
    groups = await section.read_groups(ctx, session, actor)
    settings = {gid: g.values for gid, g in groups.items()}
    if "works_council_digest" not in settings:
        # Hidden while the operator has the digest off, but still kept.
        stored_choice = await section.stored_digest_choice(ctx, session, actor)
        if stored_choice is not None:
            settings["works_council_digest"] = stored_choice
    lists = await personal_apps.lists(session, actor)
    requests = (
        (
            await session.execute(
                select(SubjectRequest)
                .where(
                    SubjectRequest.tenant_id == actor.tenant,
                    SubjectRequest.origin == "self",
                    SubjectRequest.subject_sub == actor.sub,
                )
                .order_by(SubjectRequest.created_at.desc())
            )
        )
        .scalars()
        .all()
    )
    body = {
        "contract": 2,
        "module": MODULE,
        "exported_at": _iso(now),
        "settings": settings,
        "favourites": [{"slug": v.app.slug, "name": v.app.name} for v in lists.favourites],
        "recent_apps": [{"slug": v.app.slug, "name": v.app.name} for v in lists.recent],
        "started_processes": await flow_requests.runs_of(session, actor.tenant, actor.sub),
        "process_requests": await flow_requests.enable_requests_of(
            session, actor.tenant, actor.sub
        ),
        "owned_apps": await _owned(session, actor),
        "app_rows": await store_row_counts(ctx, session, actor),
        **await _personal_records(ctx, session, actor),
        "requests": [
            {
                "reference": r.reference,
                "kind": r.kind,
                "status": r.status,
                "created_at": _iso(r.created_at),
                # the coordinators' reason, written for this person (ADR-0100)
                "answer": r.answer,
            }
            for r in requests
        ],
    }
    return _answer(200, body)


@router.post("/data/{category}/erase", include_in_schema=False)
async def erase(
    category: str, request: Request, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> Response:
    """Delete one of the person's lists (fresh sign-in, idempotent, receipt)."""
    try:
        if category not in _SELF_ERASED:
            raise MeError(404, "unknown_operation")
        key = section.checked_key(request.headers.get("idempotency-key"))
        section.require_fresh_sign_in(actor, ctx.clock())

        async def work() -> Stored:
            if await _json_object(request):
                raise MeError(400, "malformed_request", detail="The body must be {}.")
            operation_id, correlation_id = section.new_operation_id(), _correlation(request)
            if category == "started_processes":
                receipt = await section.erase_started_processes(
                    ctx,
                    session,
                    actor,
                    operation_id=operation_id,
                    correlation_id=correlation_id,
                )
                return Stored(200, receipt)
            chosen: Literal["favourites", "recent_apps"] = (
                "favourites" if category == "favourites" else "recent_apps"
            )
            receipt = await section.erase_list(
                ctx,
                session,
                actor,
                chosen,
                operation_id=operation_id,
                correlation_id=correlation_id,
            )
            return Stored(200, receipt)

        answer = await _once(request, session, actor, key, work)
    except MeError as error:
        return _problem(error)
    return _answer(answer.status, answer.body)


def _request(body: dict[str, Any]) -> tuple[Literal["erasure", "rectification"], str]:
    """Kind and note (plain text) of a request; anything else is a contract error."""
    if set(body) - {"kind", "note"}:
        raise MeError(400, "malformed_request", detail="Only kind and note are allowed.")
    kind, note = body.get("kind", "erasure"), body.get("note", "")
    if not isinstance(kind, str) or not isinstance(note, str):
        raise MeError(400, "malformed_request", detail="kind and note are text.")
    errors = []
    if kind not in ("erasure", "rectification"):
        errors.append({"pointer": "/kind", "code": "not_an_option"})
    if len(note) > MAX_NOTE:
        errors.append({"pointer": "/note", "code": "too_long"})
    elif _CONTROL.search(note):
        errors.append({"pointer": "/note", "code": "not_allowed"})
    if errors:
        raise MeError(422, "invalid", errors=errors)
    return ("rectification" if kind == "rectification" else "erasure"), note.strip()


@router.post("/data/{category}/erasure-request", include_in_schema=False)
async def erasure_request(
    category: str, request: Request, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> Response:
    """Ask the privacy coordinators to delete or correct entries that name the person."""
    try:
        if category != "app_rows":
            raise MeError(404, "unknown_operation")
        key = section.checked_key(request.headers.get("idempotency-key"))

        async def work() -> Stored:
            kind, note = _request(await _json_object(request))
            try:
                opened, _ = await open_self_request(ctx, session, actor, kind, note)
            except ProblemError as exc:
                if exc.code != "corrections_open_limit":
                    raise
                raise MeError(409, "not_allowed_now", detail=exc.detail) from exc
            return Stored(
                202,
                {
                    "receipt_id": opened.reference,
                    "operation_id": section.new_operation_id(),
                    "mode": "request",
                    "state": "registered",
                },
            )

        answer = await _once(request, session, actor, key, work)
    except MeError as error:
        return _problem(error)
    return _answer(answer.status, answer.body)
