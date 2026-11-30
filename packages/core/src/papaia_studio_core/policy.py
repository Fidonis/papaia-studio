"""Effective-rights evaluation (spec section 5.3).

``effective rights = user rights ∩ app permissions ∩ data-class policy
∩ (author ceiling while unreviewed)``

:func:`evaluate` applies the rules of the specification in their exact order,
first deny wins:

0. principal and release belong to different tenants -> ``tenant_mismatch``
   (precondition, see ADR-0006)
1. kill switch active for tenant/app/release/owner/connector/view/scope -> ``killed``
2. scope not declared in the release manifest -> ``undeclared``
3. scope not approved for this release -> ``unapproved``
   (pinned tool schema drifted -> ``schema_drift``, gateway supplied)
4. user lacks the downstream right -> ``user_forbidden``
5. release unreviewed and the author lacks the right -> ``author_ceiling``

   release 0.2 checks, in this order (contract section 2.5):

   a. a ``view:`` scope on a ``service`` view above
      ``preset.service_view_max_class`` -> ``service_view_class`` (S5)
   b. in a kiosk session, egress and offline inserts -> ``kiosk_not_allowed`` (S9)
   c. an offline-queued insert into a table not declared offline or above
      ``preset.offline_max_class`` -> ``offline_not_allowed`` (C2)

6. data-class policy of the preset forbids the channel -> ``class_policy``
   (or allows it with obligations such as local-only LLM routing)
7. call arguments violate a manifest constraint -> ``constraint``
8. rate limit exceeded (gateway supplied) -> ``rate_limited``

Unknown catalog entries are never trusted: an unpinned tool or view is
denied as ``user_forbidden`` (indistinguishable from a missing right, so that
denials do not reveal which resources exist) and an unknown class is the
highest class.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any, Literal

from papaia_studio_core.catalog import (
    CLASSED_SCOPE_KINDS,
    AuthMode,
    CatalogView,
    IdentityMode,
    LlmLocation,
    LlmModelEntry,
)
from papaia_studio_core.classes import DataClass
from papaia_studio_core.decision import Decision, Obligation, ObligationKind, ReasonCode
from papaia_studio_core.manifest import (
    Access,
    ArgumentConstraint,
    Manifest,
    ToolPermission,
    ViewPermission,
)
from papaia_studio_core.platform_services import origin_matches
from papaia_studio_core.presets import ExportRule, Preset
from papaia_studio_core.principal import Principal
from papaia_studio_core.qualification import (
    AuthorAction,
    authorize_author_action,
)
from papaia_studio_core.scopes import Scope, ScopeKind, format_scope, scopes_from_manifest

__all__ = [
    "CallRequest",
    "ConstraintResult",
    "KillLevel",
    "KillSwitch",
    "KillSwitchSet",
    "LlmRoute",
    "ReleaseContext",
    "SessionKind",
    "check_constraint",
    "evaluate",
    "evaluate_constraints",
    "route_llm",
]


#: ``kiosk`` sessions run on shared terminals (S9, ADR-0042).
SessionKind = Literal["personal", "kiosk"]

#: Scope kinds refused in kiosk sessions. Exports are decided by the gateway,
#: which knows whether the device allows them (``allow_export``); copying and
#: opening links are shell methods without a scope.
_KIOSK_REFUSED: frozenset[ScopeKind] = frozenset({ScopeKind.EGRESS, ScopeKind.OFFLINE})

# ---------------------------------------------------------------------------
# Kill switches (spec section 6.5)
# ---------------------------------------------------------------------------


class KillLevel(StrEnum):
    """Levels of the kill-switch hierarchy, broadest first."""

    TENANT = "tenant"
    APP = "app"
    RELEASE = "release"
    OWNER = "owner"
    CONNECTOR = "connector"
    #: Every connector connected from one platform service or add-on (ADR-0070).
    SOURCE = "source"
    VIEW = "view"
    SCOPE = "scope"


@dataclass(frozen=True, slots=True)
class KillSwitch:
    """An active kill switch.

    ``target`` is the tenant id, app id, release id, owner subject, connector
    id, platform source (``platform:<addon>[/<id>]``), view name or scope
    pattern depending on ``level``. A scope pattern
    matches the scope itself and everything below it: ``llm:default`` also
    stops ``llm:default:data``, ``egress:workflow`` every workflow target and
    ``egress`` every egress scope.
    """

    tenant: str
    level: KillLevel
    target: str

    def __post_init__(self) -> None:
        if not self.tenant or not self.target or any(c.isspace() for c in self.target):
            raise ValueError("kill switch needs a tenant and a non-empty target without spaces")


def _scope_pattern_matches(pattern: str, scope_text: str) -> bool:
    return (
        scope_text == pattern
        or scope_text.startswith(pattern + ":")
        or scope_text.startswith(pattern + "/")
    )


@dataclass(frozen=True, slots=True)
class KillSwitchSet:
    """The set of active kill switches with a monotonic version.

    The gateway polls the version and refetches the set when it changes, so
    the set is replaced as a whole rather than mutated.
    """

    switches: frozenset[KillSwitch] = frozenset()
    version: int = 0

    @classmethod
    def of(cls, switches: Iterable[KillSwitch], version: int = 0) -> KillSwitchSet:
        """Build a set from any iterable."""
        return cls(frozenset(switches), version)

    def match(
        self,
        *,
        tenant: str,
        app_id: str,
        release_id: str,
        owners: Iterable[str],
        scope: Scope,
        source: str | None = None,
    ) -> KillSwitch | None:
        """First switch (broadest level first) that applies to the call, if any.

        ``source`` is the origin of the scope's connector (ADR-0070), if any.
        """
        owner_set = frozenset(owners)
        scope_text = format_scope(scope)
        candidates = sorted(
            (s for s in self.switches if s.tenant == tenant),
            key=lambda s: (list(KillLevel).index(s.level), s.target),
        )
        for switch in candidates:
            level, target = switch.level, switch.target
            if (
                (level is KillLevel.TENANT and target == tenant)
                or (level is KillLevel.APP and target == app_id)
                or (level is KillLevel.RELEASE and target == release_id)
                or (level is KillLevel.OWNER and target in owner_set)
                or (level is KillLevel.CONNECTOR and target == scope.connector)
                or (level is KillLevel.SOURCE and origin_matches(target, source))
                or (
                    level is KillLevel.VIEW
                    and scope.kind is ScopeKind.VIEW
                    and target == scope.resource
                )
                or (level is KillLevel.SCOPE and _scope_pattern_matches(target, scope_text))
            ):
                return switch
        return None


# ---------------------------------------------------------------------------
# Inputs
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ReleaseContext:
    """What the gateway knows about the release that issues a call.

    ``approved_scopes`` is the scope set covered by the release approval (for
    tier-G releases the control plane records the auto-approved set).
    ``reviewed`` is ``False`` for drafts, previews and auto-inventoried
    releases that no human reviewed; the author ceiling applies to them.
    ``author`` is the snapshot of the principal who requested the release.
    """

    tenant: str
    app_id: str
    release_id: str
    manifest: Manifest
    approved_scopes: frozenset[Scope]
    reviewed: bool
    author: Principal
    owners: frozenset[str] = frozenset()
    declared_scopes: frozenset[Scope] = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "declared_scopes", scopes_from_manifest(self.manifest))


@dataclass(frozen=True, slots=True)
class CallRequest:
    """One call from an app through the SDK bridge.

    ``data_class`` is the highest class of data the gateway attaches to an
    LLM prompt, export or egress payload (``None`` = derive conservatively
    from the app). ``rate_limited`` and ``schema_drift`` are facts only the
    gateway can establish; they are passed in so that the decision order stays
    in one place.
    """

    scope: Scope
    arguments: Mapping[str, Any] = field(default_factory=dict)
    data_class: DataClass | None = None
    rate_limited: bool = False
    schema_drift: bool = False
    #: The insert was queued by the shell while offline (C2). Only ``store:``
    #: scopes can be offline; the table must be declared in ``spec.offline``.
    offline: bool = False


# ---------------------------------------------------------------------------
# Constraints
# ---------------------------------------------------------------------------

_MISSING = object()


def _lookup(arguments: Mapping[str, Any], path: str) -> Any:
    current: Any = arguments
    for part in path.split("."):
        if not isinstance(current, Mapping) or part not in current:
            return _MISSING
        current = current[part]
    return current


def _is_scalar(value: Any) -> bool:
    return isinstance(value, str | int | bool) and not isinstance(value, float)


def _same(left: Any, right: Any) -> bool:
    """Equality that does not conflate ``True`` with ``1`` or ``"1"`` with ``1``."""
    return type(left) is type(right) and left == right


def _safe_prefix_value(value: str) -> bool:
    if "\x00" in value or value != unicodedata.normalize("NFC", value):
        return False
    segments = value.replace("\\", "/").split("/")
    return ".." not in segments


def check_constraint(constraint: ArgumentConstraint, value: Any) -> bool:
    """Check one argument value (``_MISSING`` sentinel aside) against a constraint.

    List values are allowed for ``in``/``prefix`` and must be non-empty with
    every element passing; this covers filter arguments like ``tags: [a, b]``.
    """
    if constraint.max_rows is not None and not (
        isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= constraint.max_rows
    ):
        return False
    if constraint.eq is not None and not (_is_scalar(value) and _same(value, constraint.eq)):
        return False
    if constraint.in_ is not None:
        allowed = constraint.in_
        items = list(value) if isinstance(value, list | tuple) else [value]
        if not items or not all(
            _is_scalar(item) and any(_same(item, a) for a in allowed) for item in items
        ):
            return False
    if constraint.prefix is not None:
        prefix = constraint.prefix
        items = list(value) if isinstance(value, list | tuple) else [value]
        if not items or not all(
            isinstance(item, str) and _safe_prefix_value(item) and item.startswith(prefix)
            for item in items
        ):
            return False
    return True


@dataclass(frozen=True, slots=True)
class ConstraintResult:
    """Outcome of constraint evaluation; ``max_rows`` becomes an obligation."""

    ok: bool
    max_rows: int | None = None


def evaluate_constraints(
    constraints: Mapping[str, ArgumentConstraint], arguments: Mapping[str, Any]
) -> ConstraintResult:
    """Evaluate all constraints of one permission entry against call arguments.

    Keys are argument names or dotted paths into nested objects. A missing
    argument fails ``in``/``eq``/``prefix`` (an absent filter means an
    unfiltered call) but passes a pure ``max_rows`` constraint, because the
    gateway then enforces the cap on the result instead.
    """
    caps: list[int] = []
    for path, constraint in constraints.items():
        value = _lookup(arguments, path)
        if constraint.max_rows is not None:
            caps.append(constraint.max_rows)
        if value is _MISSING:
            pure_row_cap = (
                constraint.in_ is None and constraint.eq is None and constraint.prefix is None
            )
            if not pure_row_cap:
                return ConstraintResult(ok=False)
            continue
        if not check_constraint(constraint, value):
            return ConstraintResult(ok=False)
    return ConstraintResult(ok=True, max_rows=min(caps) if caps else None)


def _tool_constraints(
    manifest: Manifest, scope: Scope, arguments: Mapping[str, Any]
) -> ConstraintResult:
    """A scope may be granted by several entries; the call must satisfy one."""
    passing: list[ConstraintResult] = []
    for permission in manifest.permissions_of(ToolPermission):
        if (
            permission.connector == scope.connector
            and scope.tool_name in permission.tools
            and permission.access is scope.access
        ):
            result = evaluate_constraints(permission.constraints, arguments)
            if result.ok:
                passing.append(result)
    if not passing:
        return ConstraintResult(ok=False)
    if any(r.max_rows is None for r in passing):
        return ConstraintResult(ok=True)
    return ConstraintResult(ok=True, max_rows=max(r.max_rows or 0 for r in passing))


def _view_params_ok(
    manifest: Manifest, scope: Scope, principal: Principal, arguments: Mapping[str, Any]
) -> bool:
    """Bound view parameters cannot be overridden by the app."""
    for permission in manifest.permissions_of(ViewPermission):
        if permission.view != scope.resource:
            continue
        for name, binding in permission.params.items():
            if binding.from_claim is not None:
                expected: Any = principal.attributes.get(binding.from_claim)
                if expected is None:
                    return False
            else:
                expected = binding.value
            if name in arguments and not _same(arguments[name], expected):
                return False
    return True


# ---------------------------------------------------------------------------
# LLM routing
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class LlmRoute:
    """Routing decision: the chosen model (if any) and the permitted locations."""

    model: LlmModelEntry | None
    allowed_locations: frozenset[LlmLocation]

    @property
    def obligations(self) -> tuple[Obligation, ...]:
        """Routing obligations for the gateway."""
        if self.allowed_locations == {LlmLocation.LOCAL}:
            return (Obligation(ObligationKind.ROUTE_LLM_LOCAL_ONLY),)
        locations = ",".join(sorted(loc.value for loc in self.allowed_locations))
        return (Obligation(ObligationKind.ROUTE_LLM_LOCATIONS, locations),)


def route_llm(
    candidates: Iterable[LlmModelEntry], data_class: DataClass, preset: Preset
) -> LlmRoute:
    """Pick the first candidate whose location and ``max_class`` fit ``data_class``.

    The gateway routes by the highest class present in the request context
    (spec section 9); candidates are tried in the caller's preference order.
    A candidate closed by the platform catalog never qualifies, whatever the class.
    """
    allowed = preset.allowed_llm_locations(data_class)
    for entry in candidates:
        if entry.closed:
            continue
        if entry.location in allowed and entry.max_class >= data_class:
            return LlmRoute(entry, allowed)
    return LlmRoute(None, allowed)


# ---------------------------------------------------------------------------
# Evaluation
# ---------------------------------------------------------------------------


def _downstream_permits(principal: Principal, scope: Scope, catalog: CatalogView) -> bool:
    if scope.kind is ScopeKind.TOOL:
        entry = catalog.tool(scope)
        access = scope.access or Access.READ
        order = list(Access)
        return (
            entry is not None
            and entry.permits(principal.groups)
            and order.index(access) <= order.index(entry.max_access)
        )
    if scope.kind is ScopeKind.VIEW:
        view = catalog.views.get(scope.resource)
        return view is not None and view.permits(principal.groups)
    if scope.kind is ScopeKind.LLM:
        model = catalog.llm_models.get(scope.resource)
        return model is not None and model.permits(principal.groups)
    return True


def _call_class(release: ReleaseContext, catalog: CatalogView, call: CallRequest) -> DataClass:
    scope = call.scope
    if scope.kind in CLASSED_SCOPE_KINDS:
        return catalog.class_of(scope, release.manifest)
    if call.data_class is not None:
        return call.data_class
    if scope.kind is ScopeKind.LLM and not scope.with_data:
        return DataClass.PUBLIC
    # Export/egress/LLM-with-data without a stated class: assume the most
    # sensitive data the app can hold.
    return catalog.data_class_of_manifest(release.manifest)


def _class_policy(  # noqa: PLR0911, PLR0912 - one branch per channel
    release: ReleaseContext,
    catalog: CatalogView,
    call: CallRequest,
    data_class: DataClass,
    preset: Preset,
) -> Decision:
    scope = call.scope
    obligations: list[Obligation] = []
    if scope.kind is ScopeKind.TOOL:
        if data_class is DataClass.EMPLOYEE and preset.employee_data_views_only:
            return Decision.deny(ReasonCode.CLASS_POLICY)
        connector = catalog.connector_for(scope)
        if (
            connector is not None
            and connector.auth_mode is AuthMode.LEGACY_PASSTHROUGH
            and data_class >= DataClass.PERSONAL
        ):
            return Decision.deny(ReasonCode.CLASS_POLICY)
        if scope.is_mutating:
            obligations.append(Obligation(ObligationKind.LOG_DETAIL))
        if scope.access is Access.DELETE:
            obligations.append(Obligation(ObligationKind.CONFIRM_DESTRUCTIVE))
    elif scope.kind is ScopeKind.VIEW:
        view = catalog.views.get(scope.resource)
        if data_class is DataClass.EMPLOYEE:
            if view is None or not view.aggregating:
                return Decision.deny(ReasonCode.CLASS_POLICY)
            k = max(preset.k_min, view.k_min or 0)
            obligations.append(Obligation(ObligationKind.AGGREGATE_MIN_K, k))
    elif scope.kind is ScopeKind.LLM:
        if not scope.with_data and data_class > DataClass.PUBLIC:
            return Decision.deny(ReasonCode.CLASS_POLICY)
        model = catalog.llm_models.get(scope.resource)
        route = route_llm([model] if model is not None else [], data_class, preset)
        if route.model is None:
            return Decision.deny(ReasonCode.CLASS_POLICY)
        obligations.extend(route.obligations)
        if scope.with_data:
            obligations.append(Obligation(ObligationKind.LOG_DETAIL))
    elif scope.kind is ScopeKind.EXPORT:
        rule = preset.export_rule(data_class)
        if rule is ExportRule.DENY:
            return Decision.deny(ReasonCode.CLASS_POLICY)
        if rule is ExportRule.AGGREGATE_ONLY:
            obligations.append(Obligation(ObligationKind.AGGREGATE_MIN_K, preset.k_min))
    elif scope.kind is ScopeKind.EGRESS:
        if data_class > preset.egress_max_class:
            return Decision.deny(ReasonCode.CLASS_POLICY)
        obligations.append(Obligation(ObligationKind.LOG_DETAIL))
    return Decision.permit(tuple(obligations))


def _release_02_rules(
    release: ReleaseContext,
    catalog: CatalogView,
    call: CallRequest,
    preset: Preset,
    *,
    data_class: DataClass,
    session_kind: SessionKind,
) -> Decision | None:
    """Rules 5a-5c (contract section 2.5); ``None`` when none applies.

    They run after the author ceiling so that an unreviewed release still
    reports the more general refusal first, and before the class policy so
    that its obligations are never attached to a call these rules refuse.
    """
    scope = call.scope
    if scope.kind is ScopeKind.VIEW:
        view = catalog.views.get(scope.resource)
        # Only service views run with the platform's login; user_context and
        # user_token views carry the person's identity to the source (S5).
        if (
            view is not None
            and view.identity_mode is IdentityMode.SERVICE
            and data_class > preset.service_view_max_class
        ):
            return Decision.deny(ReasonCode.SERVICE_VIEW_CLASS)
    if session_kind == "kiosk" and (scope.kind in _KIOSK_REFUSED or call.offline):
        return Decision.deny(ReasonCode.KIOSK_NOT_ALLOWED)
    if call.offline:
        offline_scope = Scope.offline(scope.resource) if scope.kind is ScopeKind.STORE else None
        if (
            offline_scope is None
            or offline_scope not in release.declared_scopes
            or offline_scope not in release.approved_scopes
            or data_class > preset.offline_max_class
        ):
            return Decision.deny(ReasonCode.OFFLINE_NOT_ALLOWED)
    return None


def evaluate(  # noqa: PLR0911, PLR0912 - the spec rule order, one return per rule
    principal: Principal,
    release: ReleaseContext,
    catalog: CatalogView,
    call: CallRequest,
    preset: Preset,
    *,
    now: datetime,
    kill_switches: KillSwitchSet | None = None,
    session_kind: SessionKind = "personal",
) -> Decision:
    """Decide one gateway call. See the module docstring for the rule order."""
    scope = call.scope
    if principal.tenant != release.tenant or release.author.tenant != release.tenant:
        return Decision.deny(ReasonCode.TENANT_MISMATCH)

    # 1. kill switch
    switches = kill_switches or KillSwitchSet()
    connector = catalog.connectors.get(scope.connector) if scope.connector else None
    if switches.match(
        tenant=release.tenant,
        app_id=release.app_id,
        release_id=release.release_id,
        owners=release.owners,
        scope=scope,
        source=connector.origin if connector is not None else None,
    ):
        return Decision.deny(ReasonCode.KILLED)
    # 1a. the platform service behind the connector is gone (fail closed)
    if connector is not None and connector.source_missing:
        return Decision.deny(ReasonCode.SOURCE_MISSING)

    # 2. declared, 3. approved (and pinned schema intact)
    if scope not in release.declared_scopes:
        return Decision.deny(ReasonCode.UNDECLARED)
    if scope not in release.approved_scopes:
        return Decision.deny(ReasonCode.UNAPPROVED)
    if call.schema_drift:
        return Decision.deny(ReasonCode.SCHEMA_DRIFT)

    # 4. user right downstream
    if not _downstream_permits(principal, scope, catalog):
        return Decision.deny(ReasonCode.USER_FORBIDDEN)

    data_class = _call_class(release, catalog, call)

    # 5. author ceiling (confused-deputy protection for unreviewed releases)
    if not release.reviewed:
        author_ok = (
            _downstream_permits(release.author, scope, catalog)
            and authorize_author_action(
                release.author,
                AuthorAction.request_scope(scope, data_class),
                preset.author_context(now),
            ).allow
        )
        if not author_ok:
            return Decision.deny(ReasonCode.AUTHOR_CEILING)

    # 5a-5c. platform identity cap, kiosk restrictions, offline inserts
    refused = _release_02_rules(
        release, catalog, call, preset, data_class=data_class, session_kind=session_kind
    )
    if refused is not None:
        return refused

    # 6. data-class policy
    class_decision = _class_policy(release, catalog, call, data_class, preset)
    if not class_decision.allow:
        return class_decision
    obligations = list(class_decision.obligations)

    # 7. constraints on arguments
    if scope.kind is ScopeKind.TOOL:
        result = _tool_constraints(release.manifest, scope, call.arguments)
        if not result.ok:
            return Decision.deny(ReasonCode.CONSTRAINT)
        if result.max_rows is not None:
            obligations.append(Obligation(ObligationKind.MAX_ROWS, result.max_rows))
    elif scope.kind is ScopeKind.VIEW and not _view_params_ok(
        release.manifest, scope, principal, call.arguments
    ):
        return Decision.deny(ReasonCode.CONSTRAINT)

    # 8. rate limit
    if call.rate_limited:
        return Decision.deny(ReasonCode.RATE_LIMITED)
    return Decision.permit(tuple(obligations))
