"""Builds the Keycloak realm of the rights-proof overlay from the development realm (M2).

The overlay must prove rights end to end with the *same* realm the suites
use, plus what the real MCP servers need. Copying the development realm by
hand would drift; this generator derives ``realm-papaia-studio.json`` in this
directory from ``../keycloak/realm-papaia-studio.json`` and adds:

* one resource-server client per papaia MCP server (``mcp-paperless``,
  ``mcp-qdrant``, ``wiki-mcp``, ``mcp-knowledge-map``) and an audience mapper
  per server on ``papaia-studio-gateway``: Keycloak's standard token exchange
  only issues a token for an audience the requesting client carries;
* the synthetic users ``rp-alice`` (group ``rp-finance``) and ``rp-bob``
  (group ``rp-sales``), both Q1; each group carries the realm role of the
  same name, which the Qdrant server's access list matches;
* an access-token lifespan of 60 seconds, so the endurance step sees at least
  ten refreshes in twelve minutes, and SSO idle 1 hour / max 8 hours, so the
  IdP session outlives the platform session.

Standard library only. ``--check`` exits non-zero when the committed file is
stale (used by ``deploy/tests/test_rights_proof_stack.py``).
"""

from __future__ import annotations

import argparse
import copy
import json
import sys
import uuid
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parent / "keycloak" / "realm-papaia-studio.json"
TARGET = HERE / "realm-papaia-studio.json"

ACCESS_TOKEN_LIFESPAN = 60
SSO_IDLE = 3600
SSO_MAX = 8 * 3600
MCP_AUDIENCES = ("mcp-paperless", "mcp-qdrant", "wiki-mcp", "mcp-knowledge-map")
GROUPS = {"rp-alice": "rp-finance", "rp-bob": "rp-sales"}
NAMES = {"rp-alice": ("Alice", "Rights-Proof"), "rp-bob": ("Bob", "Rights-Proof")}


def _uid(name: str) -> str:
    """Stable ids, so regenerating the file produces no diff."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"papaia-studio-rights-proof/{name}"))


def _resource_client(audience: str) -> dict[str, Any]:
    client: dict[str, Any] = {
        "clientId": audience,
        "name": f"{audience} (rights proof)",
        "description": (
            "Audience of a papaia MCP server in the rights-proof overlay. Resource server: "
            "the gateway exchanges the signed-in person's token for one with this audience."
        ),
        "enabled": True,
        "protocol": "openid-connect",
        "publicClient": False,
        "bearerOnly": True,
        "standardFlowEnabled": False,
        "implicitFlowEnabled": False,
        "directAccessGrantsEnabled": False,
        "serviceAccountsEnabled": False,
        "fullScopeAllowed": False,
        "attributes": {},
    }
    if audience == "wiki-mcp":
        # The wiki server refuses to start without the secret of its own
        # (browser login proxy) client; the proxy itself is not used here.
        client["bearerOnly"] = False
        client["secret"] = "${PAPAIA_STUDIO_RP_WIKI_CLIENT_SECRET}"  # noqa: S105 - import placeholder
    return client


def _audience_mapper(audience: str) -> dict[str, Any]:
    return {
        "name": f"{audience} audience",
        "protocol": "openid-connect",
        "protocolMapper": "oidc-audience-mapper",
        "consentRequired": False,
        "config": {
            "included.client.audience": audience,
            "id.token.claim": "false",
            "access.token.claim": "true",
            "introspection.token.claim": "true",
        },
    }


def _user(username: str) -> dict[str, Any]:
    first, last = NAMES[username]
    return {
        "id": _uid(username),
        "username": username,
        "enabled": True,
        "emailVerified": True,
        "firstName": first,
        "lastName": last,
        "email": f"{username}@papaia-studio.example",
        "attributes": {"ty_qual": ["1"], "department": [GROUPS[username].removeprefix("rp-")]},
        "credentials": [
            {
                "type": "password",
                "value": "${PAPAIA_STUDIO_DEV_USER_PASSWORD}",
                "temporary": False,
            }
        ],
        "groups": [f"/{GROUPS[username]}", "/papaia-studio-q1"],
        "realmRoles": ["default-roles-papaia-studio"],
    }


def build(source: dict[str, Any]) -> dict[str, Any]:
    """The overlay realm: the development realm plus the rights-proof additions."""
    realm = copy.deepcopy(source)
    realm["accessTokenLifespan"] = ACCESS_TOKEN_LIFESPAN
    realm["ssoSessionIdleTimeout"] = SSO_IDLE
    realm["ssoSessionMaxLifespan"] = SSO_MAX
    known = {client["clientId"] for client in realm["clients"]}
    realm["clients"] += [_resource_client(a) for a in MCP_AUDIENCES if a not in known]
    gateway = next(c for c in realm["clients"] if c["clientId"] == "papaia-studio-gateway")
    mapped = {
        m["config"].get("included.client.audience")
        for m in gateway["protocolMappers"]
        if m["protocolMapper"] == "oidc-audience-mapper"
    }
    gateway["protocolMappers"] += [_audience_mapper(a) for a in MCP_AUDIENCES if a not in mapped]
    # The Qdrant server matches its access list against realm and client
    # roles, the wiki server against groups: each group carries a realm role
    # of the same name, so removing a person from the group removes both.
    role_names = {r["name"] for r in realm["roles"]["realm"]}
    realm["roles"]["realm"] += [
        {"name": g, "description": f"Rights proof: members of group {g}."}
        for g in sorted(set(GROUPS.values()))
        if g not in role_names
    ]
    group_names = {g["name"] for g in realm["groups"]}
    realm["groups"] += [
        {
            "name": g,
            "attributes": {"description": [f"Rights proof: {g.removeprefix('rp-')}"]},
            "realmRoles": [g],
        }
        for g in sorted(set(GROUPS.values()))
        if g not in group_names
    ]
    usernames = {u["username"] for u in realm["users"]}
    realm["users"] += [_user(u) for u in GROUPS if u not in usernames]
    realm["displayName"] = f"{source.get('displayName', 'papaia Studio')} (rights proof)"
    return realm


def render() -> str:
    """The generated file's text (indent 2, trailing newline, like the source)."""
    source = json.loads(SOURCE.read_text(encoding="utf-8"))
    return json.dumps(build(source), indent=2, ensure_ascii=False) + "\n"


def main(argv: list[str] | None = None) -> int:
    """Write the realm, or with ``--check`` report whether it is current."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="fail when the file is stale")
    args = parser.parse_args(argv)
    text = render()
    if args.check:
        current = TARGET.read_text(encoding="utf-8") if TARGET.exists() else ""
        if current != text:
            print(f"{TARGET.name} is stale: run {Path(__file__).name}", file=sys.stderr)
            return 1
        return 0
    TARGET.write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
