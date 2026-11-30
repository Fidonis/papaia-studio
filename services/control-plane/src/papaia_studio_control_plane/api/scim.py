"""Minimal SCIM 2.0 (RFC 7643/7644) for joiner-mover-leaver events.

Supported: ``Users`` and ``Groups`` with create, read, list (``eq`` filter on
``userName``, ``externalId`` or ``displayName``), replace (PUT), PATCH
(``add``/``remove``/``replace``) and delete, plus ``ServiceProviderConfig``.
Bulk, sorting, ETags and password changes are not supported and advertised as
such.

Mapping: a SCIM user is a principal-cache row whose ``sub`` is the SCIM
``externalId`` (the IdP object id the gateway puts into ``sub``), falling back
to ``userName``. The IdP's SCIM mapping must therefore send the claim the
gateway maps to ``sub`` as ``externalId`` (Entra ID: ``objectId``, not the
default ``mailNickname``); a leaver whose subject never signed in raises the
security event ``scim.leaver_subject_never_seen`` (RT-08). ``employeeNumber``
from the enterprise extension becomes the ``person_id`` used for separation
of duties. A SCIM group is a team.

Effects: ``active=false`` or ``DELETE`` on a user is a *leaver* (principal
deactivated, handover tasks opened); removing a user from a group is a
*mover* for items owned by that team. Authentication: per-tenant bearer
tokens (``PAPAIA_STUDIO_CP_SCIM_TOKENS``).
"""

from __future__ import annotations

import re
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.auth import check_scim_token
from papaia_studio_control_plane.context import AppContext, ContextDep, SessionDep
from papaia_studio_control_plane.models import PrincipalRecord, Team, TeamMember
from papaia_studio_control_plane.roles import Role
from papaia_studio_control_plane.services import lifecycle, revocations, security_events
from papaia_studio_control_plane.services.notifications import notify_role

__all__ = ["ScimError", "router"]

SCIM_JSON = "application/scim+json"
USER_SCHEMA = "urn:ietf:params:scim:schemas:core:2.0:User"
GROUP_SCHEMA = "urn:ietf:params:scim:schemas:core:2.0:Group"
ENTERPRISE = "urn:ietf:params:scim:schemas:extension:enterprise:2.0:User"
LIST_SCHEMA = "urn:ietf:params:scim:api:messages:2.0:ListResponse"
PATCH_SCHEMA = "urn:ietf:params:scim:api:messages:2.0:PatchOp"
ERROR_SCHEMA = "urn:ietf:params:scim:api:messages:2.0:Error"
_FILTER = re.compile(r'^\s*(userName|externalId|displayName)\s+eq\s+"([^"]{1,255})"\s*$', re.I)
_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
_MAX_COUNT = 200


class ScimError(Exception):
    """An error rendered in the SCIM error format."""

    def __init__(self, status: int, detail: str, scim_type: str | None = None) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail
        self.scim_type = scim_type


def scim_error_response(exc: ScimError) -> JSONResponse:
    """Render a :class:`ScimError`."""
    body: dict[str, Any] = {
        "schemas": [ERROR_SCHEMA],
        "status": str(exc.status),
        "detail": exc.detail,
    }
    if exc.scim_type:
        body["scimType"] = exc.scim_type
    return JSONResponse(body, status_code=exc.status, media_type=SCIM_JSON)


def scim_tenant(request: Request, ctx: ContextDep) -> str:
    """Tenant of the presented SCIM token."""
    return check_scim_token(ctx.settings, request.headers.get("authorization"))


router = APIRouter(prefix="/scim/v2", tags=["scim"])


def _json(body: dict[str, Any], status: int = 200) -> JSONResponse:
    return JSONResponse(body, status_code=status, media_type=SCIM_JSON)


async def _body(request: Request) -> dict[str, Any]:
    try:
        data = await request.json()
    except ValueError as exc:
        raise ScimError(400, "Body is not valid JSON.", "invalidSyntax") from exc
    if not isinstance(data, dict):
        raise ScimError(400, "Body must be a JSON object.", "invalidSyntax")
    return data


def _user_out(row: PrincipalRecord) -> dict[str, Any]:
    out: dict[str, Any] = {
        "schemas": [USER_SCHEMA, ENTERPRISE],
        "id": str(row.id),
        "userName": row.user_name or row.sub,
        "externalId": row.external_id,
        "active": row.active,
        "meta": {"resourceType": "User"},
        ENTERPRISE: {},
    }
    if row.display_name:
        out["displayName"] = row.display_name
    if row.department:
        out[ENTERPRISE]["department"] = row.department
    if row.person_id:
        out[ENTERPRISE]["employeeNumber"] = row.person_id
    return out


def _apply_user(row: PrincipalRecord, data: dict[str, Any]) -> bool | None:
    """Apply user attributes; returns the new ``active`` value when given."""
    if "userName" in data:
        row.user_name = str(data["userName"])[:255]
    if "displayName" in data:
        row.display_name = str(data["displayName"])[:255] if data["displayName"] else None
    enterprise = data.get(ENTERPRISE)
    if isinstance(enterprise, dict):
        if "department" in enterprise:
            row.department = str(enterprise["department"])[:255] or None
        if "employeeNumber" in enterprise:
            row.person_id = str(enterprise["employeeNumber"])[:255] or None
    # SCIM attribute names are case-insensitive (RFC 7643 section 2.1); a
    # leaver sent as ``Active`` must not be ignored silently.
    for key, value in data.items():
        if key.lower() == "active":
            return _parse_active(value)
    return None


def _parse_active(value: Any) -> bool:
    """Read SCIM ``active`` strictly (RT-01, third review round).

    ``bool("False")`` is ``True``: a lenient read would keep a leaver active
    when the IdP sends the boolean as a string, as Entra ID does in its
    non-compliant SCIM mode. Only JSON booleans and the case-insensitive strings
    ``true``/``false`` are accepted; anything else is refused with
    ``invalidValue`` so a provisioning error is visible instead of silent.
    """
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered == "true":
            return True
        if lowered == "false":
            return False
    raise ScimError(400, "active must be true or false.", "invalidValue")


async def _user(session: AsyncSession, tenant: str, user_id: str) -> PrincipalRecord:
    try:
        key = uuid.UUID(user_id)
    except ValueError as exc:
        raise ScimError(404, "User not found.") from exc
    row = (
        await session.execute(
            select(PrincipalRecord).where(
                PrincipalRecord.tenant_id == tenant, PrincipalRecord.id == key
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise ScimError(404, "User not found.")
    return row


async def _warn_unmatched(ctx: AppContext, session: AsyncSession, row: PrincipalRecord) -> None:
    """Warn when a leaver's subject has never signed in through the gateway (RT-08).

    The revocation feed ends sessions and grants by ``sub``. When the IdP's
    SCIM mapping sends something else than the claim the gateway maps to
    ``sub`` (Entra's default sends ``mailNickname`` and the UPN, not the
    object id), the leaver is marked inactive here but no gateway session or
    grant matches, and nothing would say so. A subject never seen in a sign-in
    is such a mismatch (or a person who never used the platform); the security
    centre and the platform administrators learn about it.
    """
    if row.last_seen_at is not None:
        return
    now = ctx.clock()
    await security_events.record_events(
        ctx,
        session,
        row.tenant_id,
        [
            security_events.EventIn(
                occurred_at=now,
                kind="scim.leaver_subject_never_seen",
                severity="warn",
                source="control_plane",
                reason_code="scim_subject_unmatched",
                details={"scim_id": str(row.id)},
            )
        ],
    )
    await notify_role(
        session,
        row.tenant_id,
        Role.PLATFORM_ADMIN,
        "scim.subject_unmatched",
        data={"scim_id": str(row.id)},
    )


async def _set_active(
    ctx: AppContext,
    session: AsyncSession,
    row: PrincipalRecord,
    active: bool | None,
    *,
    deleted: bool = False,
) -> None:
    if deleted:
        await _warn_unmatched(ctx, session, row)
        # Deletion always reaches the feed, also for an already inactive user,
        # so grants issued in between end as well (M6).
        if row.active:
            await lifecycle.handle_leaver(ctx, session, row.tenant_id, row.sub, ctx.clock())
        await revocations.record(
            ctx, session, row.tenant_id, row.sub, "deleted", reason="scim", created_by="scim"
        )
        return
    if active is None or active == row.active:
        return
    if active:
        row.active = True
        row.deactivated_at = None
    else:
        await _warn_unmatched(ctx, session, row)
        await lifecycle.handle_leaver(ctx, session, row.tenant_id, row.sub, ctx.clock())
        # Ends sessions, CLI and builder grants at the gateway within one poll (M6).
        await revocations.record(
            ctx, session, row.tenant_id, row.sub, "deactivated", reason="scim", created_by="scim"
        )


@router.get("/ServiceProviderConfig")
async def service_provider_config(tenant: str = Depends(scim_tenant)) -> JSONResponse:
    """Capabilities of this SCIM endpoint."""
    return _json(
        {
            "schemas": ["urn:ietf:params:scim:schemas:core:2.0:ServiceProviderConfig"],
            "patch": {"supported": True},
            "bulk": {"supported": False, "maxOperations": 0, "maxPayloadSize": 0},
            "filter": {"supported": True, "maxResults": _MAX_COUNT},
            "changePassword": {"supported": False},
            "sort": {"supported": False},
            "etag": {"supported": False},
            "authenticationSchemes": [
                {"type": "oauthbearertoken", "name": "Bearer token", "primary": True}
            ],
        }
    )


@router.get("/Users")
async def list_users(
    session: SessionDep,
    tenant: str = Depends(scim_tenant),
    filter: str | None = None,
    start_index: Annotated[int, Query(alias="startIndex")] = 1,
    count: int = 100,
) -> JSONResponse:
    """List users (``userName eq`` / ``externalId eq`` filters)."""
    query = select(PrincipalRecord).where(PrincipalRecord.tenant_id == tenant)
    if filter:
        match = _FILTER.match(filter)
        if not match or match.group(1).lower() == "displayname":
            raise ScimError(400, "Unsupported filter.", "invalidFilter")
        attr, value = match.group(1).lower(), match.group(2)
        column = PrincipalRecord.user_name if attr == "username" else PrincipalRecord.external_id
        query = query.where(column == value)
    total = (await session.execute(select(func.count()).select_from(query.subquery()))).scalar_one()
    start = max(1, start_index)
    size = min(max(0, count), _MAX_COUNT)
    rows = (
        (
            await session.execute(
                query.order_by(PrincipalRecord.created_at, PrincipalRecord.id)
                .offset(start - 1)
                .limit(size)
            )
        )
        .scalars()
        .all()
    )
    return _json(
        {
            "schemas": [LIST_SCHEMA],
            "totalResults": int(total),
            "startIndex": start,
            "itemsPerPage": len(rows),
            "Resources": [_user_out(r) for r in rows],
        }
    )


@router.post("/Users")
async def create_user(
    request: Request, ctx: ContextDep, session: SessionDep, tenant: str = Depends(scim_tenant)
) -> JSONResponse:
    """Provision a user (joiner)."""
    data = await _body(request)
    user_name = data.get("userName")
    if not isinstance(user_name, str) or not user_name:
        raise ScimError(400, "userName is required.", "invalidValue")
    external = data.get("externalId")
    sub = str(external) if external else user_name
    existing = (
        await session.execute(
            select(PrincipalRecord).where(
                PrincipalRecord.tenant_id == tenant, PrincipalRecord.sub == sub
            )
        )
    ).scalar_one_or_none()
    if existing is not None and existing.user_name is not None:
        raise ScimError(409, "User already exists.", "uniqueness")
    row = existing or PrincipalRecord(tenant_id=tenant, sub=sub, groups=[], roles=[], active=True)
    row.external_id = str(external) if external else None
    active = _apply_user(row, data)
    if existing is None:
        session.add(row)
    await session.flush()
    await _set_active(ctx, session, row, active)
    return _json(_user_out(row), 201)


@router.get("/Users/{user_id}")
async def get_user(
    user_id: str, session: SessionDep, tenant: str = Depends(scim_tenant)
) -> JSONResponse:
    """One user."""
    return _json(_user_out(await _user(session, tenant, user_id)))


@router.put("/Users/{user_id}")
async def replace_user(
    user_id: str,
    request: Request,
    ctx: ContextDep,
    session: SessionDep,
    tenant: str = Depends(scim_tenant),
) -> JSONResponse:
    """Replace user attributes."""
    row = await _user(session, tenant, user_id)
    data = await _body(request)
    active = _apply_user(row, data)
    await _set_active(ctx, session, row, active)
    return _json(_user_out(row))


def _operations(data: dict[str, Any]) -> list[dict[str, Any]]:
    ops = data.get("Operations")
    if not isinstance(ops, list) or not all(isinstance(op, dict) for op in ops):
        raise ScimError(400, "Operations must be a list.", "invalidSyntax")
    return ops


@router.patch("/Users/{user_id}")
async def patch_user(
    user_id: str,
    request: Request,
    ctx: ContextDep,
    session: SessionDep,
    tenant: str = Depends(scim_tenant),
) -> JSONResponse:
    """PATCH user (``replace`` of attributes, notably ``active``)."""
    row = await _user(session, tenant, user_id)
    active: bool | None = None
    for op in _operations(await _body(request)):
        kind = str(op.get("op", "")).lower()
        if kind not in {"replace", "add"}:
            raise ScimError(400, "Only add and replace are supported for users.", "invalidValue")
        path = op.get("path")
        value = op.get("value")
        if path:
            value = (
                {str(path): value} if ":" not in str(path) else _enterprise_path(str(path), value)
            )
        if not isinstance(value, dict):
            raise ScimError(400, "Operation value must be an object.", "invalidValue")
        result = _apply_user(row, value)
        if result is not None:
            active = result
    await _set_active(ctx, session, row, active)
    return _json(_user_out(row))


def _enterprise_path(path: str, value: Any) -> dict[str, Any]:
    prefix, _, attribute = path.rpartition(":")
    if prefix != ENTERPRISE or not attribute:
        raise ScimError(400, "Unsupported path.", "invalidPath")
    return {ENTERPRISE: {attribute: value}}


@router.delete("/Users/{user_id}", status_code=204)
async def delete_user(
    user_id: str, ctx: ContextDep, session: SessionDep, tenant: str = Depends(scim_tenant)
) -> Response:
    """Deprovision: the principal is deactivated (kept for history), handover starts."""
    row = await _user(session, tenant, user_id)
    await _set_active(ctx, session, row, False, deleted=True)
    return Response(status_code=204)


# -- groups ----------------------------------------------------------------------------


def _team_name(display: str) -> str:
    if _NAME_RE.match(display):
        return display
    slug = re.sub(r"[^a-z0-9]+", "-", display.lower()).strip("-")[:64]
    return slug or "team"


async def _group_out(session: AsyncSession, team: Team) -> dict[str, Any]:
    members = (
        await session.execute(
            select(PrincipalRecord.id, PrincipalRecord.sub)
            .join(TeamMember, TeamMember.sub == PrincipalRecord.sub)
            .where(
                TeamMember.tenant_id == team.tenant_id,
                PrincipalRecord.tenant_id == team.tenant_id,
                TeamMember.team_id == team.id,
            )
            .order_by(PrincipalRecord.sub)
        )
    ).all()
    return {
        "schemas": [GROUP_SCHEMA],
        "id": str(team.id),
        "displayName": team.display_name,
        "externalId": team.external_id,
        "members": [{"value": str(pid), "display": sub} for pid, sub in members],
        "meta": {"resourceType": "Group"},
        "urn:papaia-studio:team": {"name": team.name},
    }


async def _group(session: AsyncSession, tenant: str, group_id: str) -> Team:
    try:
        key = uuid.UUID(group_id)
    except ValueError as exc:
        raise ScimError(404, "Group not found.") from exc
    team = (
        await session.execute(select(Team).where(Team.tenant_id == tenant, Team.id == key))
    ).scalar_one_or_none()
    if team is None:
        raise ScimError(404, "Group not found.")
    return team


async def _member_subs(session: AsyncSession, tenant: str, values: list[Any]) -> list[str]:
    ids: list[uuid.UUID] = []
    for item in values:
        raw = item.get("value") if isinstance(item, dict) else None
        try:
            ids.append(uuid.UUID(str(raw)))
        except ValueError as exc:
            raise ScimError(400, "Member values must be user ids.", "invalidValue") from exc
    if not ids:
        return []
    rows = (
        (
            await session.execute(
                select(PrincipalRecord.sub).where(
                    PrincipalRecord.tenant_id == tenant, PrincipalRecord.id.in_(ids)
                )
            )
        )
        .scalars()
        .all()
    )
    if len(rows) != len(set(ids)):
        raise ScimError(400, "Unknown member.", "invalidValue")
    return list(rows)


async def _current_members(session: AsyncSession, team: Team) -> set[str]:
    return set(
        (
            await session.execute(
                select(TeamMember.sub).where(
                    TeamMember.tenant_id == team.tenant_id, TeamMember.team_id == team.id
                )
            )
        ).scalars()
    )


async def _set_members(
    ctx: AppContext, session: AsyncSession, team: Team, wanted: set[str]
) -> None:
    current = await _current_members(session, team)
    for sub in sorted(wanted - current):
        session.add(TeamMember(tenant_id=team.tenant_id, team_id=team.id, sub=sub))
    removed = current - wanted
    if removed:
        await session.execute(
            delete(TeamMember).where(
                TeamMember.tenant_id == team.tenant_id,
                TeamMember.team_id == team.id,
                TeamMember.sub.in_(sorted(removed)),
            )
        )
    await session.flush()
    for sub in sorted(removed):
        await lifecycle.handle_mover(ctx, session, team.tenant_id, sub, {team.name}, ctx.clock())
    # Grants carry a snapshot of groups; the gateway refreshes them (M6).
    changed = sorted((wanted - current) | removed)
    if changed:
        await revocations.record_many(
            ctx,
            session,
            team.tenant_id,
            changed,
            "groups_changed",
            reason="scim",
            created_by="scim",
        )


@router.get("/Groups")
async def list_groups(
    session: SessionDep,
    tenant: str = Depends(scim_tenant),
    filter: str | None = None,
    start_index: Annotated[int, Query(alias="startIndex")] = 1,
    count: int = 100,
) -> JSONResponse:
    """List groups (``displayName eq`` / ``externalId eq`` filters)."""
    query = select(Team).where(Team.tenant_id == tenant)
    if filter:
        match = _FILTER.match(filter)
        if not match or match.group(1).lower() == "username":
            raise ScimError(400, "Unsupported filter.", "invalidFilter")
        column = Team.display_name if match.group(1).lower() == "displayname" else Team.external_id
        query = query.where(column == match.group(2))
    total = (await session.execute(select(func.count()).select_from(query.subquery()))).scalar_one()
    start = max(1, start_index)
    rows = (
        (
            await session.execute(
                query.order_by(Team.created_at, Team.id)
                .offset(start - 1)
                .limit(min(max(0, count), _MAX_COUNT))
            )
        )
        .scalars()
        .all()
    )
    return _json(
        {
            "schemas": [LIST_SCHEMA],
            "totalResults": int(total),
            "startIndex": start,
            "itemsPerPage": len(rows),
            "Resources": [await _group_out(session, t) for t in rows],
        }
    )


@router.post("/Groups")
async def create_group(
    request: Request, ctx: ContextDep, session: SessionDep, tenant: str = Depends(scim_tenant)
) -> JSONResponse:
    """Create a team."""
    data = await _body(request)
    display = data.get("displayName")
    if not isinstance(display, str) or not display.strip():
        raise ScimError(400, "displayName is required.", "invalidValue")
    name = _team_name(display.strip())
    exists = (
        await session.execute(select(Team.id).where(Team.tenant_id == tenant, Team.name == name))
    ).first()
    if exists is not None:
        raise ScimError(409, "Group already exists.", "uniqueness")
    team = Team(
        tenant_id=tenant,
        name=name,
        display_name=display.strip()[:255],
        external_id=str(data["externalId"])[:255] if data.get("externalId") else None,
    )
    session.add(team)
    await session.flush()
    members = data.get("members") or []
    if not isinstance(members, list):
        raise ScimError(400, "members must be a list.", "invalidValue")
    await _set_members(ctx, session, team, set(await _member_subs(session, tenant, members)))
    return _json(await _group_out(session, team), 201)


@router.get("/Groups/{group_id}")
async def get_group(
    group_id: str, session: SessionDep, tenant: str = Depends(scim_tenant)
) -> JSONResponse:
    """One group."""
    return _json(await _group_out(session, await _group(session, tenant, group_id)))


@router.put("/Groups/{group_id}")
async def replace_group(
    group_id: str,
    request: Request,
    ctx: ContextDep,
    session: SessionDep,
    tenant: str = Depends(scim_tenant),
) -> JSONResponse:
    """Replace display name and members (removed members are movers)."""
    team = await _group(session, tenant, group_id)
    data = await _body(request)
    if isinstance(data.get("displayName"), str) and data["displayName"].strip():
        team.display_name = data["displayName"].strip()[:255]
    members = data.get("members") or []
    if not isinstance(members, list):
        raise ScimError(400, "members must be a list.", "invalidValue")
    await _set_members(ctx, session, team, set(await _member_subs(session, tenant, members)))
    return _json(await _group_out(session, team))


_MEMBER_FILTER = re.compile(r'^members\[value eq "([0-9a-fA-F-]{36})"\]$')


@router.patch("/Groups/{group_id}")
async def patch_group(
    group_id: str,
    request: Request,
    ctx: ContextDep,
    session: SessionDep,
    tenant: str = Depends(scim_tenant),
) -> JSONResponse:
    """PATCH members (add/remove/replace) or displayName."""
    team = await _group(session, tenant, group_id)
    wanted = await _current_members(session, team)
    for op in _operations(await _body(request)):
        kind = str(op.get("op", "")).lower()
        path = str(op.get("path") or "")
        value = op.get("value")
        if path == "displayName" or (
            not path and isinstance(value, dict) and "displayName" in value
        ):
            text = value if isinstance(value, str) else (value or {}).get("displayName")
            if isinstance(text, str) and text.strip():
                team.display_name = text.strip()[:255]
            continue
        filtered = _MEMBER_FILTER.match(path)
        if kind == "remove" and filtered:
            wanted -= set(await _member_subs(session, tenant, [{"value": filtered.group(1)}]))
            continue
        if path != "members" and not (not path and isinstance(value, dict) and "members" in value):
            raise ScimError(400, "Unsupported path.", "invalidPath")
        items = (
            value
            if isinstance(value, list)
            else (value or {}).get("members", [])
            if isinstance(value, dict)
            else []
        )
        subs = set(await _member_subs(session, tenant, list(items)))
        if kind == "add":
            wanted |= subs
        elif kind == "remove":
            wanted = wanted - subs if items else set()
        elif kind == "replace":
            wanted = subs
        else:
            raise ScimError(400, "Unsupported operation.", "invalidValue")
    await _set_members(ctx, session, team, wanted)
    return _json(await _group_out(session, team))


@router.delete("/Groups/{group_id}", status_code=204)
async def delete_group(
    group_id: str, ctx: ContextDep, session: SessionDep, tenant: str = Depends(scim_tenant)
) -> Response:
    """Delete a team: every member becomes a mover for the team's items."""
    team = await _group(session, tenant, group_id)
    await _set_members(ctx, session, team, set())
    await session.delete(team)
    return Response(status_code=204)
