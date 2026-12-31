"""The shared channel and step-up table (ADR-0021, ADR-0030).

The gateway and the control plane both evaluate this table, so a change here
widens or narrows two enforcement points at once. These tests pin the table
directly instead of relying on the services' tests to notice a drift.
"""

from __future__ import annotations

import pytest

from papaia_studio_core.channels import (
    CALLER_RULES,
    STEP_UP_RULES,
    caller_query_allowed,
    channel_allows,
    needs_step_up,
)

#: Routes both bearer channels (CLI and builder) may use.
SHARED_ALLOWED = [
    ("GET", "me"),
    ("GET", "qualifications/me"),
    ("GET", "apps"),
    ("POST", "apps"),
    ("GET", "apps/a1"),
    ("GET", "apps/a1/drafts"),
    ("POST", "apps/a1/drafts"),
    ("GET", "apps/a1/drafts/d1"),
    ("GET", "apps/a1/drafts/d1/bundle"),
    ("GET", "apps/a1/drafts/d1/files"),
    ("GET", "apps/a1/drafts/d1/publish-preview"),
    ("POST", "apps/a1/drafts/d1/commits"),
    ("GET", "apps/a1/commits"),
    ("POST", "apps/a1/commits"),
    ("GET", "apps/a1/commits/c1/files"),
    ("GET", "apps/a1/commits/c1/files/src/app.js"),
    ("GET", "apps/a1/releases"),
    ("GET", "apps/a1/releases/r1"),
    ("GET", "connectors"),
    ("GET", "connectors/c1/tools"),
    ("GET", "views"),
    ("GET", "llm-models"),
    ("GET", "presets"),
    ("GET", "templates"),
    # release 0.2 (contract section 2.7)
    ("GET", "builder/prompt-pack"),
    ("GET", "builder/manifest-options"),
]

#: Configuration-as-code routes only the CLI may use.
CLI_ONLY_ALLOWED = [
    ("GET", "connectors"),
    ("GET", "data-sources"),
    ("GET", "role-mappings"),
    ("GET", "builder-clients"),
    ("PUT", "connectors/c1"),
    ("PUT", "presets/p1"),
    ("PUT", "views/v1"),
    ("PUT", "llm-models/m1"),
    ("PUT", "data-sources/s1"),
    ("PUT", "role-mappings/r1"),
    ("PUT", "builder-clients/b1"),
    ("PUT", "connectors/c1/tools"),
    ("POST", "policies"),
    ("GET", "config/tenant"),
    ("PUT", "config/tenant/settings"),
    ("GET", "config-changes"),
    # release 0.2 (contract section 2.7)
    ("POST", "apps/a1/drafts/d1:import"),
    ("POST", "presets:validate"),
    ("GET", "policies/p1/diff"),
]

#: Routes no bearer channel may reach, whatever roles the token carries:
#: publishing, promotion, rollback, approval, reach and owner changes,
#: production data, kill switches and administration.
BEARER_FORBIDDEN = [
    # Budgets are set in the console only (ADR-0118).
    ("PUT", "quotas/q1"),
    ("DELETE", "quotas/store_rows:app:a1"),
    ("POST", "apps/a1/releases"),
    ("POST", "apps/a1/releases/r1:promote"),
    ("POST", "apps/a1/releases/r1:rollback"),
    ("POST", "apps/a1/releases/r1:withdraw"),
    ("POST", "reviews/rv1:approve"),
    ("POST", "reviews/rv1:reject"),
    ("GET", "reviews"),
    ("PUT", "apps/a1/owners"),
    # The deputy picker names people of a team: never for a bearer token.
    ("GET", "apps/a1/deputy-candidates"),
    ("PUT", "apps/a1/deputy"),
    ("PATCH", "apps/a1"),
    ("PUT", "apps/a1"),
    ("DELETE", "apps/a1"),
    ("POST", "apps/a1:unfreeze"),
    ("POST", "apps/a1:restore"),
    # Deleting an archived app with its data (erasure journal, STU-37).
    ("POST", "apps/a1:erase"),
    ("POST", "apps/a1:fork"),
    ("POST", "killswitches"),
    ("POST", "killswitches/k1:lift"),
    ("GET", "killswitches"),
    ("POST", "subjects/search"),
    ("POST", "subjects/erase"),
    ("GET", "trail"),
    ("GET", "trail/export"),
    ("POST", "trail:reidentify"),
    ("PUT", "admin/settings"),
    ("POST", "admin/users/u1/qualifications"),
    ("POST", "qualifications:import"),
    ("POST", "config-changes/x1:approve"),
    ("POST", "policies/p1:approve"),
    ("DELETE", "apps/a1/drafts/d1"),
    ("PUT", "apps/a1/drafts/d1/files"),
    # release 0.2: shell-only routes (contract section 2.7)
    ("POST", "admin/users/u1:revoke-access"),
    ("POST", "apps:import"),
    ("POST", "apps/a1/drafts/d1/imports/i1:apply-fixes"),
    # app catalog (ADR-0116): console only
    ("GET", "app-catalog"),
    ("POST", "app-catalog/fidonis-micro-apps/apps/a1:install"),
    ("GET", "apps/a1/catalog-origin"),
    ("POST", "apps/a1/catalog-origin:update"),
    # block runtime of an app (ADR-0119): console only
    ("GET", "apps/a1/block-runtime"),
    ("POST", "apps/a1/block-runtime:upgrade"),
    ("GET", "inventory/block-runtime"),
    ("GET", "app-catalog/sources"),
    ("POST", "app-catalog/sources/vendor:refresh"),
    ("POST", "app-catalog/sources/vendor:import"),
    # access simulator, group mode (usability review): console only
    ("POST", "admin/group-simulations"),
    ("GET", "works-council/feed"),
    ("POST", "works-council/feed/f1:object"),
    ("PUT", "admin/profile"),
    ("GET", "admin/profile"),
    ("POST", "me/deputies"),
    ("GET", "admin/reviewer-capacity"),
    ("GET", "me/data"),
    ("POST", "me/data/requests"),
    ("POST", "apps/a1:set-audit-relevant"),
    ("POST", "admin/kiosk-devices"),
    ("POST", "admin/kiosk-devices/k1:enrolment-code"),
    # Shape tricks: no route may be widened by a path variation.
    ("GET", "apps/"),
    ("GET", "apps/a1/"),
    ("GET", "me/"),
    ("GET", "apps/a1/releases/r1:promote"),
    ("POST", "apps/a1/drafts/d1/commits/extra"),
    ("GET", "apps/a1:x/drafts"),
    ("GET", ""),
    ("POST", "APPS"),
]


@pytest.mark.parametrize("channel", ["cli", "builder"])
@pytest.mark.parametrize(("method", "path"), SHARED_ALLOWED)
def test_bearer_channels_reach_the_shared_allowlist(channel: str, method: str, path: str) -> None:
    assert channel_allows(channel, method, path)


@pytest.mark.parametrize(("method", "path"), CLI_ONLY_ALLOWED)
def test_configuration_as_code_is_cli_only(method: str, path: str) -> None:
    assert channel_allows("cli", method, path)
    shared = (method, path) in SHARED_ALLOWED
    assert channel_allows("builder", method, path) is shared


@pytest.mark.parametrize("channel", ["cli", "builder"])
@pytest.mark.parametrize(("method", "path"), BEARER_FORBIDDEN)
def test_bearer_channels_never_publish_approve_or_administer(
    channel: str, method: str, path: str
) -> None:
    assert not channel_allows(channel, method, path)


@pytest.mark.parametrize(("method", "path"), SHARED_ALLOWED + CLI_ONLY_ALLOWED + BEARER_FORBIDDEN)
def test_the_shell_reaches_every_route(method: str, path: str) -> None:
    assert channel_allows("shell", method, path)


@pytest.mark.parametrize("channel", ["", "unknown", "SHELL", "Cli", "service"])
def test_unknown_channels_are_refused(channel: str) -> None:
    assert not channel_allows(channel, "GET", "me")
    assert not channel_allows(channel, "GET", "apps")


TASK_ROUTES = [("GET", "me/tasks"), ("GET", "me/tasks/summary"), ("HEAD", "me/tasks")]


@pytest.mark.parametrize(("method", "path"), TASK_ROUTES)
def test_the_task_channel_reads_the_task_routes(method: str, path: str) -> None:
    assert channel_allows("tasks", method, path)


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "me/tasks"),
        ("DELETE", "me/tasks"),
        ("GET", "me/tasks/"),
        ("GET", "me/tasks/flow"),
        ("GET", "me/tasks/summary/x"),
        ("GET", "me"),
        *SHARED_ALLOWED,
        *CLI_ONLY_ALLOWED,
        *BEARER_FORBIDDEN,
    ],
)
def test_the_task_channel_reaches_nothing_else(method: str, path: str) -> None:
    assert not channel_allows("tasks", method, path)


TASK_READERS = ["papaia-me", "papaia-studio-gateway", "papaia-work"]


def test_the_caller_table_names_these_four_modules() -> None:
    assert set(CALLER_RULES) == {*TASK_READERS, "flow-console"}


@pytest.mark.parametrize("caller", [None, *TASK_READERS, "flow-console"])
@pytest.mark.parametrize(
    ("method", "path"),
    [
        *TASK_ROUTES,
        ("GET", "apps/catalog"),
        ("POST", "apps/catalog"),
        ("GET", "apps/catalog/facets"),
        ("GET", "me/apps"),
        ("GET", "me/section"),
        *SHARED_ALLOWED,
        *CLI_ONLY_ALLOWED,
        *BEARER_FORBIDDEN,
    ],
)
def test_every_caller_against_every_route(caller: str | None, method: str, path: str) -> None:
    allowed = (method, path) in TASK_ROUTES or (
        caller == "flow-console" and (method, path) == ("GET", "apps/catalog")
    )
    assert channel_allows("tasks", method, path, caller=caller) is allowed


@pytest.mark.parametrize("caller", ["assist-gate", "", "Flow-Console", "papaia-data"])
def test_a_named_caller_outside_the_table_reaches_nothing(caller: str) -> None:
    for method, path in [*TASK_ROUTES, ("GET", "apps/catalog")]:
        assert not channel_allows("tasks", method, path, caller=caller)


@pytest.mark.parametrize("channel", ["cli", "builder", "me", "assistant"])
def test_the_caller_widens_no_other_channel(channel: str) -> None:
    for method, path in BEARER_FORBIDDEN:
        assert not channel_allows(channel, method, path, caller="flow-console")


def test_the_app_list_takes_exactly_one_query() -> None:
    assert caller_query_allowed("tasks", "apps/catalog", "limit=200")
    for query in ("", "limit=199", "limit=200&q=x", "limit=200&", "LIMIT=200"):
        assert not caller_query_allowed("tasks", "apps/catalog", query)
    assert caller_query_allowed("tasks", "me/tasks", "")
    assert caller_query_allowed("shell", "apps/catalog", "q=x")


def test_the_builder_server_reads_the_persons_own_lists() -> None:
    for path in ("me/apps", "me/tasks"):
        assert channel_allows("builder", "GET", path)
        assert not channel_allows("builder", "POST", path)
        assert not channel_allows("cli", "GET", path)
    assert not channel_allows("builder", "GET", "me/tasks/summary")


@pytest.mark.parametrize("channel", ["cli", "builder"])
def test_head_is_treated_as_get_and_methods_ignore_case(channel: str) -> None:
    assert channel_allows(channel, "HEAD", "apps/a1/releases/r1")
    assert channel_allows(channel, "head", "me")
    assert channel_allows(channel, "post", "apps")
    # HEAD never stands in for a write.
    assert not channel_allows(channel, "HEAD", "apps/a1/releases/r1:promote")
    assert not channel_allows(channel, "OPTIONS", "apps")
    assert not channel_allows(channel, "PATCH", "apps")


STEP_UP_REQUIRED = [
    ("POST", "apps/a1/releases/r1:promote"),
    ("POST", "apps/a1/releases/r1:rollback"),
    ("POST", "reviews/rv1:reassign"),
    ("POST", "reviews/rv1:delegate"),
    ("POST", "reviews/rv1:approve"),
    ("POST", "policies/p1:approve"),
    ("POST", "connectors/c1/tools/t1:approve-change"),
    ("POST", "subjects/requests/s1:approve"),
    ("POST", "subjects/requests/s1:approve-erasure"),
    ("POST", "subjects/requests/s1:approve-export"),
    ("POST", "config-changes/x1:approve"),
    ("POST", "app-catalog/sources/vendor:import"),
    ("POST", "admin/settings/preset"),
    ("POST", "trail:reidentify"),
    ("POST", "killswitches/k1:lift"),
    ("POST", "apps/a1:unfreeze"),
    ("POST", "apps/a1:restore"),
    ("POST", "apps/a1:erase"),
    ("PUT", "apps/a1/owners"),
    ("PUT", "apps/a1/deputy"),
    ("PUT", "apps/a1/accountable"),
    ("PUT", "admin/settings"),
    ("PUT", "connectors/c1"),
    ("PUT", "data-sources/s1"),
    ("PUT", "views/v1"),
    ("PUT", "llm-models/m1"),
    ("PUT", "connectors/c1/tools"),
    ("POST", "connectors/c1/tools/t1:pin"),
    ("PUT", "config/tenant/settings"),
    ("DELETE", "config/clearances/hr"),
    ("POST", "admin/users/u1/qualifications"),
    ("POST", "admin/users/u1/qualifications/q1:revoke"),
    ("POST", "qualifications:import"),
    ("POST", "qualifications:import-csv"),
    ("POST", "subjects/search"),
    ("POST", "subjects/erase"),
    ("POST", "subjects/journal:reapply"),
    # release 0.2 (contract section 2.7)
    ("POST", "admin/users/u1:revoke-access"),
    ("POST", "works-council/feed/f1:object"),
    ("POST", "works-council/feed/f1:withdraw-objection"),
    ("POST", "works-council/feed/f1:record-agreement"),
    ("PUT", "admin/profile"),
    ("POST", "me/deputies"),
    ("POST", "me/data/requests"),
    ("POST", "apps/a1:set-audit-relevant"),
    ("POST", "admin/kiosk-devices"),
    ("PATCH", "admin/kiosk-devices/k1"),
    ("POST", "admin/kiosk-devices/k1:revoke"),
    ("POST", "admin/kiosk-devices/k1:enrolment-code"),
]

STEP_UP_NOT_REQUIRED = [
    # Budgets limit cost and volume, not data flows (ADR-0118).
    ("PUT", "quotas/q1"),
    ("DELETE", "quotas/store_rows:app:a1"),
    ("GET", "apps/a1/releases/r1"),
    ("POST", "apps/a1/releases"),
    ("POST", "reviews/rv1:reject"),
    ("POST", "killswitches"),
    ("GET", "admin/settings"),
    ("GET", "connectors/c1"),
    ("POST", "apps"),
    ("GET", "subjects/requests"),
    ("POST", "apps/a1/drafts"),
    # release 0.2: reading and ordinary work
    ("GET", "admin/profile"),
    ("GET", "me/deputies"),
    ("DELETE", "me/deputies/d1"),
    ("GET", "works-council/feed"),
    ("GET", "works-council/feed/f1"),
    ("GET", "me/data"),
    ("GET", "me/data/requests"),
    ("GET", "admin/kiosk-devices"),
    ("POST", "apps:import"),
    ("POST", "apps/a1/drafts/d1:import"),
    ("POST", "apps/a1/drafts/d1/imports/i1:apply-fixes"),
    ("POST", "presets:validate"),
    ("GET", "policies/p1/diff"),
    ("GET", "builder/prompt-pack"),
    ("POST", "app-catalog/fidonis-micro-apps/apps/a1:install"),
    ("POST", "apps/a1/catalog-origin:update"),
    # A draft commit with the current block runtime; it goes live only after review (ADR-0119).
    ("POST", "apps/a1/block-runtime:upgrade"),
    ("POST", "app-catalog/sources/vendor:refresh"),
    ("GET", "app-catalog/sources"),
    # Reads only (usability review): a group simulation reveals nobody's own rights.
    ("POST", "admin/group-simulations"),
]


@pytest.mark.parametrize(("method", "path"), STEP_UP_REQUIRED)
def test_changes_that_go_live_or_grant_power_need_a_recent_sign_in(method: str, path: str) -> None:
    assert needs_step_up(method, path)


@pytest.mark.parametrize(("method", "path"), STEP_UP_NOT_REQUIRED)
def test_ordinary_work_needs_no_step_up(method: str, path: str) -> None:
    """Pulling the kill switch must stay fast; only lifting it needs a step-up."""
    assert not needs_step_up(method, path)


def test_step_up_ignores_method_case_but_not_a_different_verb() -> None:
    assert needs_step_up("post", "reviews/rv1:approve")
    assert not needs_step_up("GET", "reviews/rv1:approve")
    assert not needs_step_up("PUT", "reviews/rv1:approve")


def test_every_step_up_rule_is_covered_by_this_table() -> None:
    """A new step-up rule must come with a row above, so its scope is reviewed."""
    for method, pattern in STEP_UP_RULES:
        assert any(m == method and pattern.fullmatch(p) for m, p in STEP_UP_REQUIRED), (
            method,
            pattern.pattern,
        )


def test_no_bearer_route_needs_a_step_up() -> None:
    """Bearer channels cannot step up, so nothing they may reach may need it,
    except configuration documents, which the control plane only proposes."""
    proposals = {("PUT", p) for m, p in CLI_ONLY_ALLOWED if m == "PUT"}
    for method, path in SHARED_ALLOWED + CLI_ONLY_ALLOWED:
        if (method, path) in proposals:
            continue
        assert not needs_step_up(method, path), (method, path)


#: The module API for the personal area (S-23, D-08): only the channel ``me``.
ME_SECTION = [
    ("GET", "me/section"),
    ("PUT", "me/section/apps"),
    ("GET", "me/section/data/summary"),
    ("GET", "me/section/data/export"),
    ("POST", "me/section/data/favourites/erase"),
    ("POST", "me/section/data/app_rows/erasure-request"),
]


@pytest.mark.parametrize(("method", "path"), ME_SECTION)
def test_the_me_channel_reaches_only_its_section(method: str, path: str) -> None:
    assert channel_allows("me", method, path)
    for channel in ("shell", "cli", "builder"):
        assert not channel_allows(channel, method, path)


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "me"),
        ("GET", "me/data"),
        ("POST", "me/data/requests"),
        ("GET", "apps"),
        ("GET", "me/sections"),
        ("GET", "me/section/"),
        ("GET", "me/section//apps"),
        ("PUT", "admin/settings"),
    ],
)
def test_the_me_channel_reaches_nothing_else(method: str, path: str) -> None:
    assert not channel_allows("me", method, path)


def test_the_me_section_needs_no_shell_step_up() -> None:
    """Freshness of the sign-in is the contract's own check (max_age 300 s), not the shell's."""
    assert not needs_step_up("GET", "me/section/data/export")
