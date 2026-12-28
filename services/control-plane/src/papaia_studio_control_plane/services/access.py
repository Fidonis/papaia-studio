"""Effective access of a principal to an app release (spec section 5.3).

One place turns a stored release into the core's
:class:`~papaia_studio_core.policy.ReleaseContext` and asks
:func:`papaia_studio_core.policy.evaluate` per scope. The launch descriptor, the
access simulator and the data-flow register all use it, so the console, the
administrators' "why" and the gateway's enforcement can never disagree: they
run the same rule order on the same facts.

Two questions are answered separately because the gateway answers them
separately:

* **Visibility** (may the principal open the app at all?) follows the
  release's reach, groups and test group, plus the owners' right to see their
  own app. The gateway asks the control plane this through
  ``/internal/v1/releases/resolve``.
* **Per-scope decisions** follow the core rule order: kill switch, declared,
  approved, user right, author ceiling, data-class policy, constraints.

Constraints on call arguments can only be decided per call. A scope whose
only failing rule is ``constraint`` (because no arguments were given) is
reported as ``granted_with_constraints``: the gateway will allow calls whose
arguments satisfy the manifest constraints and deny the others.
"""

from __future__ import annotations

import uuid
from collections import OrderedDict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.crypto import AttributeSigner
from papaia_studio_control_plane.models import App, AppOwner, PrincipalRecord, Release
from papaia_studio_control_plane.services.principals import is_team_member
from papaia_studio_control_plane.services.qualifications import load_valid_evidence
from papaia_studio_control_plane.services.shares import ShareFacts, share_verdict
from papaia_studio_core.catalog import CatalogView
from papaia_studio_core.classes import DataClass, parse_data_class
from papaia_studio_core.decision import Decision, ReasonCode
from papaia_studio_core.manifest import Manifest, MediaCapture, Reach, manifest_from_mapping
from papaia_studio_core.policy import CallRequest, KillSwitchSet, ReleaseContext, evaluate
from papaia_studio_core.presets import Preset
from papaia_studio_core.principal import AccountType, Principal
from papaia_studio_core.qualification import Evidence, EvidenceSource, QualificationLevel
from papaia_studio_core.scopes import Scope, ScopeError, ScopeKind, format_scope, parse_scope

__all__ = [
    "RULE_ORDER",
    "CurrentFacts",
    "CurrentRelease",
    "Feature",
    "PublishedContent",
    "PublishedContents",
    "ReleaseFacts",
    "ScopeVerdict",
    "cached_principal",
    "decide_scopes",
    "load_current_facts",
    "load_release_facts",
    "principal_from_snapshot",
    "principal_sees",
    "release_features",
    "rule_trace",
]

#: Rules of :func:`papaia_studio_core.policy.evaluate` in their order, with the
#: reason code each one produces when it denies.
RULE_ORDER: tuple[tuple[str, ReasonCode], ...] = (
    ("tenant", ReasonCode.TENANT_MISMATCH),
    ("kill_switch", ReasonCode.KILLED),
    ("declared", ReasonCode.UNDECLARED),
    ("approved", ReasonCode.UNAPPROVED),
    ("schema_pinned", ReasonCode.SCHEMA_DRIFT),
    ("user_right", ReasonCode.USER_FORBIDDEN),
    ("author_ceiling", ReasonCode.AUTHOR_CEILING),
    ("class_policy", ReasonCode.CLASS_POLICY),
    ("constraints", ReasonCode.CONSTRAINT),
    ("rate_limit", ReasonCode.RATE_LIMITED),
)


@dataclass(frozen=True, slots=True)
class ReleaseFacts:
    """A stored release with everything the policy evaluation needs."""

    app: App
    release: Release
    manifest: Manifest
    context: ReleaseContext
    owners: frozenset[str]


#: What sets a release apart for its users.
Feature = Literal["display", "voice"]


@dataclass(frozen=True, slots=True)
class CurrentRelease:
    """The columns of an app's current release a list shows, read for every request."""

    id: uuid.UUID
    app_id: uuid.UUID
    number: int
    digest: str
    tier: str
    data_class: str
    reviewed: bool
    self_approved: bool
    promoted_at: datetime | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class PublishedContent:
    """What a release says about itself: the same for everyone, and it never changes."""

    manifest: Manifest
    features: tuple[Feature, ...]


@dataclass(frozen=True, slots=True)
class CurrentFacts:
    """An app's current release as the catalog and the app lists need it."""

    release: CurrentRelease
    content: PublishedContent
    owners: frozenset[str]

    @property
    def manifest(self) -> Manifest:
        """The validated manifest."""
        return self.content.manifest


#: Tenant, release and digest of its files.
ContentKey = tuple[str, uuid.UUID, str]


class PublishedContents:
    """Parsed contents of published releases, kept in memory (the least recently used go first).

    A release is immutable, so its manifest is parsed and checked once instead of
    for every catalog request of every person. Nothing else belongs in here: who
    may see an app, its owners, shares, state, review and switches are read for
    each request.
    """

    def __init__(self, limit: int = 2_000) -> None:
        self._limit = limit
        self._kept: OrderedDict[ContentKey, PublishedContent] = OrderedDict()

    def __len__(self) -> int:
        return len(self._kept)

    def get(self, key: ContentKey) -> PublishedContent | None:
        """The content of one release, if it is kept."""
        content = self._kept.get(key)
        if content is not None:
            self._kept.move_to_end(key)
        return content

    def put(self, key: ContentKey, content: PublishedContent) -> None:
        """Keep the content of one release."""
        self._kept[key] = content
        self._kept.move_to_end(key)
        while len(self._kept) > self._limit:
            self._kept.popitem(last=False)


_CONTENTS = PublishedContents()


@dataclass(frozen=True, slots=True)
class ScopeVerdict:
    """Decision for one declared scope."""

    scope: Scope
    data_class: DataClass
    decision: Decision
    #: ``granted``, ``granted_with_constraints`` or ``denied``.
    outcome: str
    trace: tuple[tuple[str, str], ...] = field(default_factory=tuple)

    @property
    def granted(self) -> bool:
        """True when calls may succeed (possibly subject to argument constraints)."""
        return self.outcome != "denied"


def principal_from_snapshot(snapshot: Mapping[str, Any]) -> Principal:
    """Rebuild the author principal stored on a release (``author_snapshot``)."""
    evidence: list[Evidence] = []
    for item in snapshot.get("qualifications") or []:
        try:
            evidence.append(
                Evidence(
                    level=QualificationLevel(int(item["level"])),
                    source=EvidenceSource(str(item["source"])),
                    achieved_at=datetime.fromisoformat(str(item["achieved_at"])),
                    valid_until=(
                        datetime.fromisoformat(str(item["valid_until"]))
                        if item.get("valid_until")
                        else None
                    ),
                    module_version=item.get("module_version"),
                )
            )
        except (KeyError, TypeError, ValueError):
            continue
    try:
        account_type = AccountType(str(snapshot.get("account_type", "personal")))
    except ValueError:
        account_type = AccountType.SHARED
    return Principal(
        sub=str(snapshot["sub"]),
        tenant=str(snapshot["tenant"]),
        groups=frozenset(str(g) for g in snapshot.get("groups") or []),
        roles=frozenset(str(r) for r in snapshot.get("roles") or []),
        qualifications=tuple(evidence),
        attributes={str(k): str(v) for k, v in (snapshot.get("attributes") or {}).items()},
        person_id=snapshot.get("person_id"),
        account_type=account_type,
    )


async def cached_principal(
    session: AsyncSession, signer: AttributeSigner, tenant: str, sub: str
) -> tuple[Principal, PrincipalRecord] | None:
    """Principal of a known (active or inactive) subject from the principal cache.

    Qualification evidence comes from the signed attribute store only. The
    level the IdP named at the last sign-in is kept for calls of other modules
    (ADR-0091) and does not count here, which the simulator states.
    """
    record = (
        await session.execute(
            select(PrincipalRecord).where(
                PrincipalRecord.tenant_id == tenant, PrincipalRecord.sub == sub
            )
        )
    ).scalar_one_or_none()
    if record is None:
        return None
    evidence = await load_valid_evidence(session, signer, tenant, sub)
    try:
        account_type = AccountType(record.account_type)
    except ValueError:
        account_type = AccountType.SHARED
    attributes = {"department": record.department} if record.department else {}
    principal = Principal(
        sub=sub,
        tenant=tenant,
        groups=frozenset(str(g) for g in record.groups),
        roles=frozenset(str(r) for r in record.roles),
        qualifications=evidence,
        attributes=attributes,
        person_id=record.person_id,
        account_type=account_type,
    )
    return principal, record


async def load_release_facts(
    session: AsyncSession, app: App, release_id: uuid.UUID | None = None
) -> ReleaseFacts | None:
    """Facts of ``release_id`` (default: the current release) of ``app``."""
    target = release_id or app.current_release_id
    if target is None:
        return None
    release = (
        await session.execute(
            select(Release).where(
                Release.tenant_id == app.tenant_id, Release.app_id == app.id, Release.id == target
            )
        )
    ).scalar_one_or_none()
    if release is None:
        return None
    owners = frozenset(
        (
            await session.execute(
                select(AppOwner.sub).where(
                    AppOwner.tenant_id == app.tenant_id, AppOwner.app_id == app.id
                )
            )
        ).scalars()
    )
    return _facts(app, release, owners)


def release_features(shows_only: object, approved_scopes: Collection[object]) -> list[Feature]:
    """What sets a release apart for its users: it only shows data, or it listens."""
    found: list[Feature] = []
    if shows_only is True:
        found.append("display")
    if format_scope(Scope.media(MediaCapture.SPEECH)) in approved_scopes:
        found.append("voice")
    return found


async def load_current_facts(
    session: AsyncSession,
    tenant: str,
    apps: Sequence[App],
    contents: PublishedContents = _CONTENTS,
) -> dict[uuid.UUID, CurrentFacts]:
    """The current release of many apps in at most three queries, by app id.

    A catalog page reads every app: one query per app would keep the service busy
    for as long as there are apps, and so would parsing every manifest again. The
    documents of a release are read only when ``contents`` does not have them yet.
    Apps without a current release are left out.
    """
    current = {app.current_release_id for app in apps if app.current_release_id is not None}
    if not current:
        return {}
    rows = await session.execute(
        select(
            Release.id,
            Release.app_id,
            Release.number,
            Release.digest,
            Release.tier,
            Release.data_class,
            Release.reviewed,
            Release.self_approved,
            Release.promoted_at,
            Release.created_at,
        ).where(Release.tenant_id == tenant, Release.id.in_(current))
    )
    releases = {row.id: CurrentRelease(**row._mapping) for row in rows}
    found = await _contents_of(session, tenant, releases, contents)
    owners: dict[uuid.UUID, set[str]] = {}
    for app_id, sub in await session.execute(
        select(AppOwner.app_id, AppOwner.sub).where(
            AppOwner.tenant_id == tenant, AppOwner.app_id.in_([app.id for app in apps])
        )
    ):
        owners.setdefault(app_id, set()).add(sub)
    facts: dict[uuid.UUID, CurrentFacts] = {}
    for app in apps:
        release = None if app.current_release_id is None else releases.get(app.current_release_id)
        if release is None or release.app_id != app.id or release.id not in found:
            continue
        facts[app.id] = CurrentFacts(release, found[release.id], frozenset(owners.get(app.id, ())))
    return facts


async def _contents_of(
    session: AsyncSession,
    tenant: str,
    releases: Mapping[uuid.UUID, CurrentRelease],
    contents: PublishedContents,
) -> dict[uuid.UUID, PublishedContent]:
    """The contents of ``releases``: kept ones, the others read and parsed now."""
    found: dict[uuid.UUID, PublishedContent] = {}
    missing: list[uuid.UUID] = []
    for release in releases.values():
        kept = contents.get((tenant, release.id, release.digest))
        if kept is None:
            missing.append(release.id)
        else:
            found[release.id] = kept
    if not missing:
        return found
    rows = await session.execute(
        select(
            Release.id,
            Release.manifest,
            Release.check_report["shows_only"],
            Release.approved_scopes,
        ).where(Release.tenant_id == tenant, Release.id.in_(missing))
    )
    for release_id, manifest, shows_only, approved in rows:
        content = PublishedContent(
            manifest_from_mapping(manifest), tuple(release_features(shows_only, approved))
        )
        found[release_id] = content
        contents.put((tenant, release_id, releases[release_id].digest), content)
    return found


def _facts(app: App, release: Release, owners: frozenset[str]) -> ReleaseFacts:
    manifest = manifest_from_mapping(release.manifest)
    approved: set[Scope] = set()
    for text in release.approved_scopes:
        try:
            approved.add(parse_scope(str(text)))
        except ScopeError:
            continue
    context = ReleaseContext(
        tenant=app.tenant_id,
        app_id=str(app.id),
        release_id=str(release.id),
        manifest=manifest,
        approved_scopes=frozenset(approved),
        reviewed=release.reviewed,
        author=principal_from_snapshot(release.author_snapshot),
        owners=owners,
    )
    return ReleaseFacts(app, release, manifest, context, owners)


async def principal_sees(  # noqa: PLR0911 - one return per visibility rule
    session: AsyncSession,
    principal: Principal,
    app: App,
    manifest: Manifest,
    owners: frozenset[str],
    shares: Sequence[ShareFacts] | None = None,
    teams: Collection[str] | None = None,
) -> tuple[bool, str]:
    """Whether ``principal`` may open the app, with a stable reason.

    ``shares`` are the app's shares in force and ``teams`` the person's teams
    (:func:`~.principals.teams_of`) when the caller read them for many apps at
    once (catalog); otherwise they are read here.

    Reasons: ``owner``, ``shared``, ``reach_org``, ``group_member``,
    ``testgroup_member``, and for refusals ``not_shared``, ``private``,
    ``not_in_testgroup``, ``not_in_groups``, ``tenant_mismatch``. Once an app
    has shares in force they alone decide (spec S-09, S-13).
    """
    if principal.tenant != app.tenant_id:
        return False, "tenant_mismatch"
    if principal.sub in owners:
        return True, "owner"
    shared = await share_verdict(session, principal, app, shares)
    if shared is not None:
        return (True, "shared") if shared else (False, "not_shared")
    visibility = manifest.spec.visibility
    if visibility.reach is Reach.ORG:
        return True, "reach_org"
    if visibility.reach is Reach.PRIVATE:
        return False, "private"
    if visibility.reach is Reach.TESTGROUP:
        return (
            (True, "testgroup_member")
            if principal.sub in visibility.users
            else (
                False,
                "not_in_testgroup",
            )
        )
    if {app.team, *visibility.groups} & principal.groups:
        return True, "group_member"
    member = (
        app.team in teams
        if teams is not None
        else await is_team_member(session, app.tenant_id, app.team, principal)
    )
    if member:
        return True, "group_member"
    return False, "not_in_groups"


def rule_trace(reason: ReasonCode) -> tuple[tuple[str, str], ...]:
    """Pass/fail per rule for a decision (first deny wins, later rules not evaluated)."""
    trace: list[tuple[str, str]] = []
    failed = False
    for rule, code in RULE_ORDER:
        if failed:
            trace.append((rule, "not_evaluated"))
        elif code is reason:
            trace.append((rule, "fail"))
            failed = True
        else:
            trace.append((rule, "pass"))
    return tuple(trace)


def _scope_class(
    catalog: CatalogView, manifest: Manifest, scope: Scope, app_class: DataClass
) -> DataClass:
    if scope.kind in {ScopeKind.TOOL, ScopeKind.VIEW, ScopeKind.STORE}:
        return catalog.class_of(scope, manifest)
    if scope.kind is ScopeKind.LLM and not scope.with_data:
        return DataClass.PUBLIC
    return app_class


def decide_scopes(  # noqa: PLR0913 - the evaluation inputs of spec section 5.3
    principal: Principal,
    facts: ReleaseFacts,
    catalog: CatalogView,
    preset: Preset,
    kills: KillSwitchSet,
    now: datetime,
    *,
    scopes: Sequence[Scope] | None = None,
    arguments: Mapping[str, Mapping[str, Any]] | None = None,
    drifted: frozenset[str] = frozenset(),
) -> list[ScopeVerdict]:
    """Decide every declared scope (or ``scopes``) for ``principal``.

    ``arguments`` maps a scope string to call arguments for constraint
    checks; ``drifted`` lists ``connector/tool`` pins whose schema drifted.
    """
    app_class = catalog.data_class_of_manifest(facts.manifest)
    wanted = sorted(scopes if scopes is not None else facts.context.declared_scopes)
    verdicts: list[ScopeVerdict] = []
    for scope in wanted:
        text = format_scope(scope)
        args = dict((arguments or {}).get(text, {}))
        drift = scope.kind is ScopeKind.TOOL and f"{scope.connector}/{scope.tool_name}" in drifted
        decision = evaluate(
            principal,
            facts.context,
            catalog,
            CallRequest(scope=scope, arguments=args, schema_drift=drift),
            preset,
            now=now,
            kill_switches=kills,
        )
        if decision.allow:
            outcome = "granted"
        elif decision.reason_code is ReasonCode.CONSTRAINT and not args:
            outcome = "granted_with_constraints"
        else:
            outcome = "denied"
        verdicts.append(
            ScopeVerdict(
                scope=scope,
                data_class=_scope_class(catalog, facts.manifest, scope, app_class),
                decision=decision,
                outcome=outcome,
                trace=rule_trace(decision.reason_code),
            )
        )
    return verdicts


def session_label_ceiling(verdicts: Sequence[ScopeVerdict]) -> DataClass:
    """Highest class the app instance can receive for this principal (IFC session label).

    Labels only rise during a session (ADR-0020); the ceiling is the class of
    the most sensitive *source* (tool, view or store) the principal is
    granted. Sinks are checked against this ceiling in the data-flow
    register and the simulator.
    """
    sources = [
        v.data_class
        for v in verdicts
        if v.granted and v.scope.kind in {ScopeKind.TOOL, ScopeKind.VIEW, ScopeKind.STORE}
    ]
    return max(sources, default=DataClass.PUBLIC)


def parse_class(value: str | None) -> DataClass | None:
    """Data class from storage, ``None`` for ``None``."""
    return parse_data_class(value) if value else None
