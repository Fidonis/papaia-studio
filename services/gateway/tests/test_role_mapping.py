"""Platform roles mean Studio roles in one table (ADR-0091)."""

from __future__ import annotations

import pytest
from test_components import _env, _service

from papaia_studio_core.principal import Principal
from papaia_studio_core.roles import PLATFORM_ROLE_NAMES
from papaia_studio_core.scopes import Scope
from papaia_studio_gateway.bootstrap import claim_mapping
from papaia_studio_gateway.claims import (
    BASE_ROLES,
    ClaimMapping,
    complete_groups,
    map_claims,
)
from papaia_studio_gateway.config import load_settings

#: Roles nobody gets by administering Studio.
DUTIES = {
    "killswitch",
    "iso",
    "iso_breakglass",
    "dpo",
    "dpo_reader",
    "privacy_coordinator",
    "works_council",
    "works_council_reader",
    "data_owner",
    "auditor",
}


def _roles(*names: str, suite: bool = True) -> frozenset[str]:
    claims = {"sub": "u-anna", "roles": list(names)}
    return map_claims(ClaimMapping(suite=suite), claims).roles


@pytest.mark.parametrize(
    ("name", "given"),
    [
        ("studio-reviewer", {"team_reviewer"}),
        ("reviewer", {"team_reviewer"}),
        ("studio-admin", {"platform_admin", "connector_admin", "inventory_admin"}),
        ("papaia-auditor", {"auditor"}),
        ("studio-member", set()),
        ("studio-author", set()),
        ("papaia-admin", set()),
        ("platform_admin", set()),
        ("Studio-Admin", set()),
    ],
)
def test_each_platform_role_gives_exactly_its_studio_roles(name: str, given: set[str]) -> None:
    assert _roles(name) == {name} | given


def test_a_general_role_name_gives_no_approval_right_outside_the_stack() -> None:
    assert _roles("reviewer", suite=False) == {"reviewer"}
    assert _roles("studio-reviewer", suite=False) == {"studio-reviewer", "team_reviewer"}
    assert claim_mapping(load_settings(_env(PAPAIA_STUDIO_MODE="suite"))).suite
    assert not claim_mapping(load_settings(_env())).suite


def test_all_base_roles_together_give_no_duty_role_but_the_auditor() -> None:
    base = ["studio-member", "studio-author", "studio-reviewer", "studio-admin"]
    assert not _roles(*base) & DUTIES
    assert not _roles("studio-admin", "flow-admin", "papaia-admin") & DUTIES


def test_the_table_names_only_roles_studio_knows() -> None:
    assert frozenset().union(*BASE_ROLES.values()) <= PLATFORM_ROLE_NAMES


@pytest.mark.parametrize("setting", ["", "own-admin"])
def test_no_mapped_role_travels_to_a_connector(setting: str) -> None:
    settings = load_settings(_env(PAPAIA_STUDIO_ROLE_DENYLIST=setting))
    tokens = _service(settings.role_denylist_set)
    principal = Principal(
        sub="u-anna", tenant="default", roles=_roles(*BASE_ROLES, "studio-member", "sales")
    )
    token = tokens.mint_downstream(
        principal,
        audience="crm",
        app_id="a",
        release_id="r",
        scopes=[Scope.tool("crm", "list_deals")],
    )
    claims = tokens.verify(token, audience="crm")
    assert claims["ty_roles"] == ["sales", "studio-member"]


@pytest.mark.parametrize(
    ("claims", "suite", "level"),
    [
        # Assigned in the manager, as the add-on's README says.
        ({"groups": ["purchasing", "papaia-studio-q2"]}, True, 2),
        ({"groups": ["/papaia-studio-q1", "/papaia-studio-q3"]}, True, 3),
        # Only the group at the top counts, not one of the same name further down.
        ({"groups": ["/team/papaia-studio-q4"]}, True, None),
        ({"groups": ["/team/papaia-studio-q4", "/papaia-studio-q1"]}, True, 1),
        # The claim comes first; one that cannot be read opens nothing.
        ({"groups": ["papaia-studio-q4"], "ty_qual": "1"}, True, 1),
        ({"groups": ["papaia-studio-q4"], "ty_qual": "high"}, True, None),
        ({"groups": ["papaia-studio-q5", "my-papaia-studio-q4"]}, True, None),
        # In a company's own identity provider only what the operator named counts.
        ({"groups": ["papaia-studio-q4"]}, False, None),
    ],
)
def test_a_group_carries_the_level_in_the_stack(
    claims: dict[str, object], suite: bool, level: int | None
) -> None:
    found = map_claims(ClaimMapping(suite=suite), {"sub": "u-anna", **claims}).qualification
    assert (None if found is None else int(found)) == level


def test_a_sign_in_of_the_stack_has_path_and_name_of_each_group() -> None:
    claims = {"sub": "u-anna", "groups": ["/Werk/Lager", "Einkauf"]}
    assert map_claims(ClaimMapping(suite=True), claims).groups == {
        "/Werk/Lager",
        "Lager",
        "Einkauf",
    }
    # Stand-alone the groups stay as the company's identity provider names them.
    assert map_claims(ClaimMapping(), claims).groups == {"/Werk/Lager", "Einkauf"}


def test_a_nested_group_gives_no_level_in_an_exchanged_token_either() -> None:
    mapping = ClaimMapping(suite=True)
    identity = map_claims(mapping, {"sub": "u-anna", "groups": []})
    known = ("/team/papaia-studio-q4", "papaia-studio-q4")
    assert complete_groups(mapping, identity, known).qualification is None
    assert complete_groups(mapping, identity, ("/papaia-studio-q4",)).qualification == 4
