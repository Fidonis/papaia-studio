"""The development Keycloak realm covers every qualification level and role.

The realm is the identity fixture of `make compose-up` and the end-to-end
suite, so it must stay complete (Q0-Q4, every governance role, at least two
holders where four-eyes or separation of duties applies) and must never
carry a real credential.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from typing import Any

import pytest
from deploy_helpers import COMPOSE_DIR

from papaia_studio_gateway.console_frame import SIGNED_OUT_PATH

REALM_FILE = COMPOSE_DIR / "keycloak" / "realm-papaia-studio.json"
REQUIRED_ROLES = {
    "reviewer",
    "data_owner",
    "dpo",
    "works_council",
    "iso",
    "killswitch",
    "platform_admin",
}
# Roles exercised by four-eyes or separation-of-duties flows.
TWO_HOLDERS = {"reviewer", "killswitch", "platform_admin"}
ALLOWED_PLACEHOLDERS = {
    "PAPAIA_STUDIO_PUBLIC_URL",
    "PAPAIA_STUDIO_OIDC_CLIENT_SECRET",
    "PAPAIA_STUDIO_DEV_USER_PASSWORD",
}


@pytest.fixture(scope="module")
def realm() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(REALM_FILE.read_text(encoding="utf-8"))
    return data


def test_every_qualification_level_has_a_user(realm: dict[str, Any]) -> None:
    levels = {user["attributes"]["ty_qual"][0] for user in realm["users"]}
    assert levels == {"0", "1", "2", "3", "4"}


def test_qualification_groups_match_attribute(realm: dict[str, Any]) -> None:
    """Group pattern and claim agree, so either mapping strategy gives the same level."""
    for user in realm["users"]:
        level = user["attributes"]["ty_qual"][0]
        assert f"/papaia-studio-q{level}" in user["groups"], user["username"]


def test_required_roles_exist_and_are_held(realm: dict[str, Any]) -> None:
    defined = {role["name"] for role in realm["roles"]["realm"]}
    assert defined >= REQUIRED_ROLES
    holders = Counter(role for user in realm["users"] for role in user["realmRoles"])
    for role in REQUIRED_ROLES:
        assert holders[role] >= 1, f"no user holds {role}"
    for role in TWO_HOLDERS:
        assert holders[role] >= 2, f"{role} needs two holders for four-eyes flows"


def test_special_category_clearance_exists(realm: dict[str, Any]) -> None:
    flagged = [
        u
        for u in realm["users"]
        if u["attributes"].get("ty_special_categories") == ["true"]
        and u["attributes"].get("ty_professional_secret") == ["true"]
    ]
    assert flagged and all(u["attributes"]["ty_qual"] == ["3"] for u in flagged)


def test_users_cannot_edit_governance_attributes(realm: dict[str, Any]) -> None:
    """Users must not raise their own qualification through the account console."""
    provider = realm["components"]["org.keycloak.userprofile.UserProfileProvider"][0]
    profile = json.loads(provider["config"]["kc.user.profile.config"][0])
    attributes = {a["name"]: a for a in profile["attributes"]}
    for name in ("ty_qual", "department", "ty_special_categories", "ty_professional_secret"):
        assert attributes[name]["permissions"]["edit"] == ["admin"], name
    assert profile["unmanagedAttributePolicy"] in {"ADMIN_VIEW", "ADMIN_EDIT"}


def test_gateway_client_is_confidential_with_pkce(realm: dict[str, Any]) -> None:
    (client,) = [c for c in realm["clients"] if c["clientId"] == "papaia-studio-gateway"]
    assert client["publicClient"] is False
    assert client["directAccessGrantsEnabled"] is False
    assert client["implicitFlowEnabled"] is False
    assert client["attributes"]["pkce.code.challenge.method"] == "S256"
    assert client["redirectUris"] == ["${PAPAIA_STUDIO_PUBLIC_URL}/gw/v1/auth/callback"]
    claims = {m["config"].get("claim.name") for m in client["protocolMappers"]}
    assert claims >= {"groups", "roles", "ty_qual", "department"}


def test_gateway_post_logout_target_is_admitted(realm: dict[str, Any]) -> None:
    """Keycloak matches post-logout redirects exactly; the gateway's default must be listed.

    Without ``PAPAIA_STUDIO_OIDC_POST_LOGOUT_REDIRECT_URL`` the frame's sign-out
    returns to the kit's signed-out page (``console_frame.SIGNED_OUT_PATH``).
    If the realm did not admit it, Keycloak would refuse the logout and keep
    the SSO session alive, so the next sign-in would happen silently.
    """
    (client,) = [c for c in realm["clients"] if c["clientId"] == "papaia-studio-gateway"]
    allowed = client["attributes"]["post.logout.redirect.uris"].split("##")
    assert "${PAPAIA_STUDIO_PUBLIC_URL}" + SIGNED_OUT_PATH in allowed
    assert "${PAPAIA_STUDIO_PUBLIC_URL}/" in allowed


def test_no_literal_credentials(realm: dict[str, Any]) -> None:
    """Secrets come from the environment at import time, never from the file."""
    text = REALM_FILE.read_text(encoding="utf-8")
    assert set(re.findall(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}", text)) == ALLOWED_PLACEHOLDERS
    for user in realm["users"]:
        for credential in user["credentials"]:
            assert credential["value"] == "${PAPAIA_STUDIO_DEV_USER_PASSWORD}"
            assert user["email"].endswith("@papaia-studio.example")
    gateway = next(c for c in realm["clients"] if c["clientId"] == "papaia-studio-gateway")
    assert gateway["secret"] == "${PAPAIA_STUDIO_OIDC_CLIENT_SECRET}"


def test_users_have_stable_ids(realm: dict[str, Any]) -> None:
    """The dev IdP keeps no state across container re-creation and re-imports the realm.

    Without fixed ids every re-import gives the users new subjects, and the
    apps, owners and qualifications the platform stored under the old ones
    become orphans. Fixed, unique ids keep a development stack usable after
    `docker compose up --force-recreate`.
    """
    ids = [user.get("id") for user in realm["users"]]
    assert all(isinstance(i, str) and re.fullmatch(r"[0-9a-f-]{36}", i) for i in ids), ids
    assert len(set(ids)) == len(ids)


def test_data_owner_can_approve(realm: dict[str, Any]) -> None:
    """Data-owner approvals need Q4 (ADR-0017); a Q3 data owner could never approve."""
    for user in realm["users"]:
        if "data_owner" in user["realmRoles"]:
            assert user["attributes"]["ty_qual"] == ["4"], user["username"]
