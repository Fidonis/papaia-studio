"""Effective-rights evaluation (spec section 5.3)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

import pytest

from papaia_studio_core.catalog import CatalogView, LlmLocation, LlmModelEntry
from papaia_studio_core.classes import DataClass
from papaia_studio_core.decision import Decision, Obligation, ObligationKind, ReasonCode
from papaia_studio_core.manifest import ArgumentConstraint, Manifest
from papaia_studio_core.policy import (
    CallRequest,
    KillLevel,
    KillSwitch,
    KillSwitchSet,
    ReleaseContext,
    check_constraint,
    evaluate,
    evaluate_constraints,
    route_llm,
)
from papaia_studio_core.presets import Preset, load_preset
from papaia_studio_core.principal import Principal
from papaia_studio_core.qualification import QualificationLevel as Q
from papaia_studio_core.scopes import Scope, parse_scope, scopes_from_manifest

PERMS: list[dict[str, Any]] = [
    {
        "kind": "tool",
        "connector": "paperless",
        "tools": ["search_documents"],
        "constraints": {"tag": {"in": ["purchasing", "finance"]}, "limit": {"max_rows": 100}},
    },
    {"kind": "tool", "connector": "paperless", "tools": ["delete_document"], "access": "delete"},
    {"kind": "tool", "connector": "crm", "tools": ["customers"]},
    {"kind": "tool", "connector": "crm", "tools": ["update_customer"], "access": "write"},
    {"kind": "tool", "connector": "hr", "tools": ["employees"]},
    {"kind": "tool", "connector": "legacy", "tools": ["orders", "customers"]},
    {"kind": "view", "view": "open-orders", "params": {"region": {"from_claim": "department"}}},
    {"kind": "view", "view": "absence-stats"},
    {"kind": "view", "view": "salary-list"},
    {"kind": "llm", "models": ["default", "local", "frontier", "restricted"], "with_data": True},
    {"kind": "export", "formats": ["csv"]},
    {"kind": "egress", "channel": "workflow", "targets": ["n8n:approve"]},
    {"kind": "store", "tables": ["requests"]},
]
STORE = {"tables": [{"name": "requests", "columns": [{"name": "title", "type": "text"}]}]}


@pytest.fixture
def manifest(make_manifest: Any) -> Manifest:
    result: Manifest = make_manifest(
        PERMS, reach="team", spec={"store": STORE}, metadata={"retention_days": 30}
    )
    return result


def _user(**kwargs: Any) -> Principal:
    defaults: dict[str, Any] = {
        "sub": "u-user",
        "tenant": "acme",
        "groups": frozenset({"sales", "hr"}),
        "attributes": {"department": "north"},
    }
    defaults.update(kwargs)
    return Principal(**defaults)


def _release(
    manifest: Manifest,
    *,
    reviewed: bool = True,
    author: Principal | None = None,
    approved: frozenset[Scope] | None = None,
    tenant: str = "acme",
) -> ReleaseContext:
    return ReleaseContext(
        tenant=tenant,
        app_id="app-1",
        release_id="rel-7",
        manifest=manifest,
        approved_scopes=approved if approved is not None else scopes_from_manifest(manifest),
        reviewed=reviewed,
        author=author or Principal(sub="u-author", tenant="acme"),
        owners=frozenset({"u-owner", "u-deputy"}),
    )


def _call(scope: str, **kwargs: Any) -> CallRequest:
    return CallRequest(scope=parse_scope(scope), **kwargs)


SEARCH = "tool:paperless/search_documents:read"
OK_ARGS = {"tag": "purchasing", "limit": 10}


def _eval(
    release: ReleaseContext,
    call: CallRequest,
    catalog: CatalogView,
    now: datetime,
    *,
    user: Principal | None = None,
    preset: Preset | None = None,
    kills: KillSwitchSet | None = None,
) -> Decision:
    return evaluate(
        user or _user(),
        release,
        catalog,
        call,
        preset or load_preset(),
        now=now,
        kill_switches=kills,
    )


def test_allowed_call_carries_obligations(
    manifest: Manifest, catalog: CatalogView, now: datetime
) -> None:
    decision = _eval(_release(manifest), _call(SEARCH, arguments=OK_ARGS), catalog, now)
    assert decision.allow
    assert decision.reason_code is ReasonCode.OK
    assert decision.obligation(ObligationKind.MAX_ROWS) == Obligation(ObligationKind.MAX_ROWS, 100)
    assert decision.message_key == "policy.ok"


# --- rule order: each later rule must not mask an earlier one ---------------


def test_rule_order_first_deny_wins(
    manifest: Manifest, catalog: CatalogView, now: datetime
) -> None:
    """A call that violates every rule reports the first one, then the next..."""
    stranger = _user(groups=frozenset())
    bad_args = {"tag": "hr"}
    undeclared = _call("tool:crm/contracts:read", arguments=bad_args, rate_limited=True)
    kills = KillSwitchSet.of([KillSwitch("acme", KillLevel.APP, "app-1")])
    release = _release(manifest, reviewed=False, approved=frozenset())
    assert (
        _eval(release, undeclared, catalog, now, user=stranger, kills=kills).reason_code
        is ReasonCode.KILLED
    )
    assert (
        _eval(release, undeclared, catalog, now, user=stranger).reason_code is ReasonCode.UNDECLARED
    )
    call = _call("tool:crm/customers:read", rate_limited=True)
    assert _eval(release, call, catalog, now, user=stranger).reason_code is ReasonCode.UNAPPROVED
    release = _release(manifest, reviewed=False)
    assert (
        _eval(release, call, catalog, now, user=stranger).reason_code is ReasonCode.USER_FORBIDDEN
    )
    assert _eval(release, call, catalog, now).reason_code is ReasonCode.AUTHOR_CEILING
    release = _release(manifest)
    employee_call = _call("tool:hr/employees:read", rate_limited=True)
    assert _eval(release, employee_call, catalog, now).reason_code is ReasonCode.CLASS_POLICY
    search = _call(SEARCH, arguments=bad_args, rate_limited=True)
    assert _eval(release, search, catalog, now).reason_code is ReasonCode.CONSTRAINT
    search = _call(SEARCH, arguments=OK_ARGS, rate_limited=True)
    assert _eval(release, search, catalog, now).reason_code is ReasonCode.RATE_LIMITED


def test_tenant_mismatch_precedes_everything(
    manifest: Manifest, catalog: CatalogView, now: datetime
) -> None:
    decision = _eval(
        _release(manifest),
        _call(SEARCH, arguments=OK_ARGS),
        catalog,
        now,
        user=_user(tenant="other"),
    )
    assert decision.reason_code is ReasonCode.TENANT_MISMATCH
    foreign_author = _release(manifest, author=Principal(sub="a", tenant="other"))
    assert (
        _eval(foreign_author, _call(SEARCH, arguments=OK_ARGS), catalog, now).reason_code
        is ReasonCode.TENANT_MISMATCH
    )


def test_schema_drift(manifest: Manifest, catalog: CatalogView, now: datetime) -> None:
    decision = _eval(
        _release(manifest), _call(SEARCH, arguments=OK_ARGS, schema_drift=True), catalog, now
    )
    assert decision.reason_code is ReasonCode.SCHEMA_DRIFT


def test_access_mode_must_be_declared_exactly(
    manifest: Manifest, catalog: CatalogView, now: datetime
) -> None:
    # Declared read, called with write: different scope, therefore undeclared.
    call = _call("tool:crm/customers:write")
    assert _eval(_release(manifest), call, catalog, now).reason_code is ReasonCode.UNDECLARED


# --- user rights ---------------------------------------------------------------


def test_unpinned_tool_is_indistinguishable_from_missing_right(
    make_manifest: Any, catalog: CatalogView, now: datetime
) -> None:
    manifest = make_manifest([{"kind": "tool", "connector": "ghost", "tools": ["x"]}])
    decision = _eval(_release(manifest), _call("tool:ghost/x:read"), catalog, now)
    assert decision.reason_code is ReasonCode.USER_FORBIDDEN


def test_access_beyond_tool_capability_is_forbidden(
    make_manifest: Any, catalog: CatalogView, now: datetime
) -> None:
    manifest = make_manifest(
        [{"kind": "tool", "connector": "crm", "tools": ["customers"], "access": "write"}]
    )
    decision = _eval(_release(manifest), _call("tool:crm/customers:write"), catalog, now)
    assert decision.reason_code is ReasonCode.USER_FORBIDDEN


def test_llm_model_group_requirement(
    manifest: Manifest, catalog: CatalogView, now: datetime
) -> None:
    assert (
        _eval(_release(manifest), _call("llm:restricted"), catalog, now).reason_code
        is ReasonCode.USER_FORBIDDEN
    )
    assert (
        _eval(_release(manifest), _call("llm:missing"), catalog, now).reason_code
        is ReasonCode.UNDECLARED
    )


# --- confused deputy (author ceiling) ----------------------------------------


def test_confused_deputy_unreviewed_app_cannot_use_users_rights(
    manifest: Manifest, catalog: CatalogView, now: datetime, make_principal: Any
) -> None:
    """A Q3 author without the sales group builds an unreviewed app for a sales user."""
    author = make_principal("u-author", level=Q.Q3, groups=frozenset())
    release = _release(manifest, reviewed=False, author=author)
    call = _call("tool:crm/customers:read")
    assert _eval(release, call, catalog, now).reason_code is ReasonCode.AUTHOR_CEILING
    reviewed = _release(manifest, reviewed=True, author=author)
    assert _eval(reviewed, call, catalog, now).allow


def test_author_ceiling_qualification(
    manifest: Manifest, catalog: CatalogView, now: datetime, make_principal: Any
) -> None:
    """The author has the group but only Q1: personal data is above the ceiling."""
    q1 = make_principal("u-author", level=Q.Q1, groups=frozenset({"sales"}))
    q3 = make_principal("u-author", level=Q.Q3, groups=frozenset({"sales"}))
    call = _call("tool:crm/customers:read")
    assert (
        _eval(_release(manifest, reviewed=False, author=q1), call, catalog, now).reason_code
        is ReasonCode.AUTHOR_CEILING
    )
    assert _eval(_release(manifest, reviewed=False, author=q3), call, catalog, now).allow
    search = _call(SEARCH, arguments=OK_ARGS)
    assert _eval(_release(manifest, reviewed=False, author=q1), search, catalog, now).allow


def test_author_ceiling_applies_to_llm_with_data(
    manifest: Manifest, catalog: CatalogView, now: datetime, make_principal: Any
) -> None:
    q2 = make_principal("u-author", level=Q.Q2)
    call = _call("llm:default:data", data_class=DataClass.INTERNAL)
    assert (
        _eval(_release(manifest, reviewed=False, author=q2), call, catalog, now).reason_code
        is ReasonCode.AUTHOR_CEILING
    )


# --- data-class policy ------------------------------------------------------------


def test_employee_data_only_through_aggregating_views(
    manifest: Manifest, catalog: CatalogView, now: datetime
) -> None:
    release = _release(manifest)
    assert (
        _eval(release, _call("tool:hr/employees:read"), catalog, now).reason_code
        is ReasonCode.CLASS_POLICY
    )
    assert (
        _eval(release, _call("view:salary-list"), catalog, now).reason_code
        is ReasonCode.CLASS_POLICY
    )
    decision = _eval(release, _call("view:absence-stats"), catalog, now)
    assert decision.allow
    assert decision.obligation(ObligationKind.AGGREGATE_MIN_K) == Obligation(
        ObligationKind.AGGREGATE_MIN_K, 10
    )


def test_legacy_passthrough_forbidden_for_personal(
    manifest: Manifest, catalog: CatalogView, now: datetime
) -> None:
    release = _release(manifest)
    assert _eval(release, _call("tool:legacy/orders:read"), catalog, now).allow
    assert (
        _eval(release, _call("tool:legacy/customers:read"), catalog, now).reason_code
        is ReasonCode.CLASS_POLICY
    )


def test_destructive_and_write_obligations(
    manifest: Manifest, catalog: CatalogView, now: datetime
) -> None:
    release = _release(manifest)
    delete = _eval(release, _call("tool:paperless/delete_document:delete"), catalog, now)
    assert {o.kind for o in delete.obligations} == {
        ObligationKind.CONFIRM_DESTRUCTIVE,
        ObligationKind.LOG_DETAIL,
    }
    write = _eval(release, _call("tool:crm/update_customer:write"), catalog, now)
    assert {o.kind for o in write.obligations} == {ObligationKind.LOG_DETAIL}


@pytest.mark.parametrize(
    ("scope", "data_class", "reason", "obligation"),
    [
        (
            "llm:default:data",
            DataClass.CONFIDENTIAL,
            ReasonCode.OK,
            Obligation(ObligationKind.ROUTE_LLM_LOCATIONS, "eu,local"),
        ),
        ("llm:default:data", DataClass.SPECIAL, ReasonCode.CLASS_POLICY, None),
        (
            "llm:local:data",
            DataClass.SPECIAL,
            ReasonCode.OK,
            Obligation(ObligationKind.ROUTE_LLM_LOCAL_ONLY),
        ),
        (
            "llm:frontier",
            None,
            ReasonCode.OK,
            Obligation(ObligationKind.ROUTE_LLM_LOCATIONS, "eu,local,third_country"),
        ),
        ("llm:frontier:data", DataClass.INTERNAL, ReasonCode.CLASS_POLICY, None),
        ("llm:frontier", DataClass.INTERNAL, ReasonCode.CLASS_POLICY, None),
        ("llm:local:data", None, ReasonCode.OK, Obligation(ObligationKind.LOG_DETAIL)),
    ],
)
def test_llm_routing(  # noqa: PLR0917 - parametrized test
    scope: str,
    data_class: DataClass | None,
    reason: ReasonCode,
    obligation: Obligation | None,
    manifest: Manifest,
    catalog: CatalogView,
    now: datetime,
) -> None:
    decision = _eval(_release(manifest), _call(scope, data_class=data_class), catalog, now)
    assert decision.reason_code is reason
    if obligation is not None:
        assert obligation in decision.obligations


def test_export_rules(manifest: Manifest, catalog: CatalogView, now: datetime) -> None:
    release = _release(manifest)
    assert _eval(release, _call("export:csv", data_class=DataClass.PERSONAL), catalog, now).allow
    aggregated = _eval(release, _call("export:csv", data_class=DataClass.EMPLOYEE), catalog, now)
    assert aggregated.obligation(ObligationKind.AGGREGATE_MIN_K) == Obligation(
        ObligationKind.AGGREGATE_MIN_K, 5
    )
    special = _eval(release, _call("export:csv", data_class=DataClass.SPECIAL), catalog, now)
    assert special.reason_code is ReasonCode.CLASS_POLICY
    # Without a stated class, the highest class the app can hold is assumed (employee here).
    assert _eval(release, _call("export:csv"), catalog, now).obligation(
        ObligationKind.AGGREGATE_MIN_K
    )


def test_egress_class_limit(manifest: Manifest, catalog: CatalogView, now: datetime) -> None:
    release = _release(manifest)
    ok = _eval(
        release, _call("egress:workflow/n8n:approve", data_class=DataClass.PERSONAL), catalog, now
    )
    assert ok.allow and ok.obligation(ObligationKind.LOG_DETAIL)
    deny = _eval(
        release,
        _call("egress:workflow/n8n:approve", data_class=DataClass.CONFIDENTIAL),
        catalog,
        now,
    )
    assert deny.reason_code is ReasonCode.CLASS_POLICY
    strict = load_preset("strict")
    assert (
        _eval(
            release,
            _call("egress:workflow/n8n:approve", data_class=DataClass.PERSONAL),
            catalog,
            now,
            preset=strict,
        ).reason_code
        is ReasonCode.CLASS_POLICY
    )


def test_store_scope(manifest: Manifest, catalog: CatalogView, now: datetime) -> None:
    assert _eval(_release(manifest), _call("store:requests"), catalog, now).allow


# --- view parameter binding -------------------------------------------------------


def test_view_params_bound_to_claims(
    manifest: Manifest, catalog: CatalogView, now: datetime
) -> None:
    release = _release(manifest)
    assert _eval(release, _call("view:open-orders"), catalog, now).allow
    assert _eval(
        release, _call("view:open-orders", arguments={"region": "north"}), catalog, now
    ).allow
    spoof = _call("view:open-orders", arguments={"region": "south"})
    assert _eval(release, spoof, catalog, now).reason_code is ReasonCode.CONSTRAINT
    no_claim = _user(attributes={})
    assert (
        _eval(release, _call("view:open-orders"), catalog, now, user=no_claim).reason_code
        is ReasonCode.CONSTRAINT
    )


def test_view_param_fixed_value(make_manifest: Any, catalog: CatalogView, now: datetime) -> None:
    manifest = make_manifest(
        [{"kind": "view", "view": "open-orders", "params": {"status": {"value": "open"}}}]
    )
    release = _release(manifest)
    assert _eval(
        release, _call("view:open-orders", arguments={"status": "open"}), catalog, now
    ).allow
    assert not _eval(
        release, _call("view:open-orders", arguments={"status": "closed"}), catalog, now
    ).allow


# --- constraints --------------------------------------------------------------------


def _c(**kwargs: Any) -> ArgumentConstraint:
    return ArgumentConstraint.model_validate(kwargs)


@pytest.mark.parametrize(
    ("constraint", "value", "ok"),
    [
        (_c(**{"in": ["a", "b"]}), "a", True),
        (_c(**{"in": ["a", "b"]}), "c", False),
        (_c(**{"in": ["a", "b"]}), ["a", "b"], True),
        (_c(**{"in": ["a", "b"]}), ["a", "x"], False),
        (_c(**{"in": ["a", "b"]}), [], False),
        (_c(**{"in": ["a"]}), {"a": 1}, False),
        (_c(**{"in": ["a"]}), None, False),
        (_c(**{"in": [1, 2]}), True, False),  # bool is not int
        (_c(**{"in": [1, 2]}), 1, True),
        (_c(**{"in": [1, 2]}), "1", False),
        (_c(**{"in": [1, 2]}), 1.0, False),
        (_c(eq="x"), "x", True),
        (_c(eq="x"), "X", False),
        (_c(eq="x"), ["x"], False),
        (_c(eq=True), 1, False),
        (_c(prefix="docs/"), "docs/a", True),
        (_c(prefix="docs/"), "docs/../hr/a", False),
        (_c(prefix="docs/"), "docs\\..\\hr", False),
        (_c(prefix="docs/"), "docs/a\x00", False),
        (_c(prefix="docs/"), "doc", False),
        (_c(prefix="docs/"), 5, False),
        (_c(prefix="docs/"), ["docs/a", "docs/b"], True),
        (_c(prefix="docs/"), ["docs/a", "hr/b"], False),
        (_c(prefix="café"), "café/x", False),  # non-NFC input
        (_c(max_rows=10), 10, True),
        (_c(max_rows=10), 11, False),
        (_c(max_rows=10), 0, False),
        (_c(max_rows=10), -1, False),
        (_c(max_rows=10), True, False),
        (_c(max_rows=10), "5", False),
    ],
)
def test_constraint_edge_cases(constraint: ArgumentConstraint, value: Any, ok: bool) -> None:
    assert check_constraint(constraint, value) is ok


def test_constraint_missing_and_nested_arguments() -> None:
    constraints = {"filter.tag": _c(**{"in": ["a"]}), "limit": _c(max_rows=50)}
    assert evaluate_constraints(constraints, {"filter": {"tag": "a"}}).max_rows == 50
    assert not evaluate_constraints(constraints, {}).ok
    assert not evaluate_constraints(constraints, {"filter": "a"}).ok
    assert not evaluate_constraints(constraints, {"filter": {"tag": "a"}, "limit": 51}).ok
    assert evaluate_constraints({}, {"anything": 1}).ok


def test_scope_granted_twice_needs_one_matching_entry(
    make_manifest: Any, catalog: CatalogView, now: datetime
) -> None:
    manifest = make_manifest(
        [
            {
                "kind": "tool",
                "connector": "paperless",
                "tools": ["search_documents"],
                "constraints": {"tag": {"eq": "a"}, "n": {"max_rows": 5}},
            },
            {
                "kind": "tool",
                "connector": "paperless",
                "tools": ["search_documents"],
                "constraints": {"tag": {"eq": "b"}, "n": {"max_rows": 9}},
            },
        ]
    )
    release = _release(manifest)
    a = _eval(release, _call(SEARCH, arguments={"tag": "a"}), catalog, now)
    assert a.obligation(ObligationKind.MAX_ROWS) == Obligation(ObligationKind.MAX_ROWS, 5)
    assert _eval(release, _call(SEARCH, arguments={"tag": "b"}), catalog, now).allow
    assert not _eval(release, _call(SEARCH, arguments={"tag": "c"}), catalog, now).allow
    unconstrained = make_manifest(
        [
            {
                "kind": "tool",
                "connector": "paperless",
                "tools": ["search_documents"],
                "constraints": {"n": {"max_rows": 5}},
            },
            {"kind": "tool", "connector": "paperless", "tools": ["search_documents"]},
        ]
    )
    assert _eval(_release(unconstrained), _call(SEARCH), catalog, now).obligations == ()


# --- kill switches ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("switch", "scope", "killed"),
    [
        (KillSwitch("acme", KillLevel.TENANT, "acme"), SEARCH, True),
        (KillSwitch("other", KillLevel.TENANT, "other"), SEARCH, False),
        (KillSwitch("other", KillLevel.APP, "app-1"), SEARCH, False),  # tenant scoped
        (KillSwitch("acme", KillLevel.APP, "app-1"), SEARCH, True),
        (KillSwitch("acme", KillLevel.APP, "app-2"), SEARCH, False),
        (KillSwitch("acme", KillLevel.RELEASE, "rel-7"), SEARCH, True),
        (KillSwitch("acme", KillLevel.RELEASE, "rel-6"), SEARCH, False),
        (KillSwitch("acme", KillLevel.OWNER, "u-deputy"), SEARCH, True),
        (KillSwitch("acme", KillLevel.OWNER, "u-other"), SEARCH, False),
        (KillSwitch("acme", KillLevel.CONNECTOR, "paperless"), SEARCH, True),
        (KillSwitch("acme", KillLevel.CONNECTOR, "paperless"), "view:open-orders", False),
        (KillSwitch("acme", KillLevel.CONNECTOR, "paper"), SEARCH, False),
        (KillSwitch("acme", KillLevel.VIEW, "open-orders"), "view:open-orders", True),
        (KillSwitch("acme", KillLevel.VIEW, "open"), "view:open-orders", False),
        (KillSwitch("acme", KillLevel.VIEW, "paperless"), SEARCH, False),
        (KillSwitch("acme", KillLevel.SCOPE, SEARCH), SEARCH, True),
        (KillSwitch("acme", KillLevel.SCOPE, "tool:paperless/search_documents"), SEARCH, True),
        (KillSwitch("acme", KillLevel.SCOPE, "tool:paperless"), SEARCH, True),
        (KillSwitch("acme", KillLevel.SCOPE, "tool:paper"), SEARCH, False),
        (KillSwitch("acme", KillLevel.SCOPE, "tool"), SEARCH, True),
        (KillSwitch("acme", KillLevel.SCOPE, "llm:default"), "llm:default:data", True),
        (KillSwitch("acme", KillLevel.SCOPE, "llm:default:data"), "llm:default", False),
        (
            KillSwitch("acme", KillLevel.SCOPE, "egress:workflow"),
            "egress:workflow/n8n:approve",
            True,
        ),
        (KillSwitch("acme", KillLevel.SCOPE, "egress"), "egress:workflow/n8n:approve", True),
        (KillSwitch("acme", KillLevel.SCOPE, "egress:mail"), "egress:workflow/n8n:approve", False),
    ],
)
def test_kill_switch_hierarchy(switch: KillSwitch, scope: str, killed: bool) -> None:
    kills = KillSwitchSet.of([switch], version=3)
    match = kills.match(
        tenant="acme",
        app_id="app-1",
        release_id="rel-7",
        owners={"u-owner", "u-deputy"},
        scope=parse_scope(scope),
    )
    assert (match is not None) is killed


def test_broadest_switch_reported_first() -> None:
    kills = KillSwitchSet.of(
        [KillSwitch("acme", KillLevel.SCOPE, SEARCH), KillSwitch("acme", KillLevel.APP, "app-1")]
    )
    match = kills.match(
        tenant="acme", app_id="app-1", release_id="r", owners=(), scope=parse_scope(SEARCH)
    )
    assert match is not None and match.level is KillLevel.APP


def test_kill_switch_validation() -> None:
    for args in [
        ("", KillLevel.APP, "x"),
        ("acme", KillLevel.APP, ""),
        ("acme", KillLevel.APP, "a b"),
    ]:
        with pytest.raises(ValueError):
            KillSwitch(*args)


# --- LLM routing helper ------------------------------------------------------------------


def test_route_llm_prefers_given_order(preset: Preset) -> None:
    eu = LlmModelEntry("eu", LlmLocation.EU, DataClass.CONFIDENTIAL)
    local = LlmModelEntry("local", LlmLocation.LOCAL, DataClass.PROFESSIONAL_SECRET)
    small = LlmModelEntry("small", LlmLocation.LOCAL, DataClass.INTERNAL)
    assert route_llm([eu, local], DataClass.PERSONAL, preset).model is eu
    assert route_llm([eu, local], DataClass.SPECIAL, preset).model is local
    assert route_llm([small], DataClass.PERSONAL, preset).model is None
    assert route_llm([], DataClass.PUBLIC, preset).model is None


def test_decision_helpers() -> None:
    with pytest.raises(ValueError):
        Decision.deny(ReasonCode.OK)
    permit = Decision.permit(
        (Obligation(ObligationKind.LOG_DETAIL), Obligation(ObligationKind.LOG_DETAIL))
    )
    assert permit.obligations == (Obligation(ObligationKind.LOG_DETAIL),)
    assert str(Obligation(ObligationKind.MAX_ROWS, 5)) == "max_rows=5"
    assert str(Obligation(ObligationKind.LOG_DETAIL)) == "log_detail"
    assert permit.obligation(ObligationKind.MAX_ROWS) is None
