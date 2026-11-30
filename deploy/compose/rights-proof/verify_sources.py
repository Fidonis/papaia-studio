"""Source-level check of the rights-proof overlay, without the platform (M2).

Answers one question before the slower end-to-end suite runs: do the MCP
servers themselves refuse what a person may not see? It registers a
throw-away public client ``rp-verify`` in the overlay's Keycloak (password
grant, audience mappers for the two servers), signs in as ``rp-alice`` and
``rp-bob`` and calls each server directly over MCP:

* Qdrant ``get_collection_info(rp-handbook)``: alice allowed, bob refused by
  the server (HTTP 403);
* Paperless ``search_documents``: each person sees only their own document.

Run it inside the overlay network after the seed, for example:

    docker run --rm --network <project>_rights-proof \\
      -v "$PWD/deploy/compose/rights-proof:/rp:ro" \\
      -e RP_USER_PASSWORD=... -e RP_KEYCLOAK_ADMIN_PASSWORD=... \\
      python:3.13-alpine python /rp/verify_sources.py

Test stacks only: it changes the realm (adds a client).
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

KEYCLOAK = os.environ.get("RP_KEYCLOAK_URL", "http://auth.localhost:8180")
REALM = os.environ.get("RP_REALM", "papaia-studio")
PASSWORD = os.environ.get("RP_USER_PASSWORD", "")
ADMIN_PASSWORD = os.environ.get("RP_KEYCLOAK_ADMIN_PASSWORD", "")
ADMIN_USER = os.environ.get("RP_KEYCLOAK_ADMIN_USER", "admin")
HTTP_OK = 200
HTTP_FORBIDDEN = 403
QDRANT_MCP = os.environ.get("RP_QDRANT_MCP", "http://rp-qdrant-mcp:8000/mcp")
PAPERLESS_MCP = os.environ.get("RP_PAPERLESS_MCP", "http://rp-paperless-mcp:8000/mcp")


def _request(
    method: str,
    url: str,
    data: Any = None,
    headers: dict[str, str] | None = None,
    *,
    form: bool = False,
) -> tuple[int, str, dict[str, str]]:
    sent = dict(headers or {})
    body = None
    if data is not None:
        if form:
            body = urllib.parse.urlencode(data).encode()
            sent["Content-Type"] = "application/x-www-form-urlencoded"
        else:
            body = json.dumps(data).encode()
            sent["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=body, method=method, headers=sent)  # noqa: S310
    try:
        with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310 - test hosts
            return (
                response.status,
                response.read().decode(),
                {k.lower(): v for k, v in response.headers.items()},
            )
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode(), {k.lower(): v for k, v in error.headers.items()}


def _register_client() -> None:
    status, body, _ = _request(
        "POST",
        f"{KEYCLOAK}/realms/master/protocol/openid-connect/token",
        {
            "grant_type": "password",
            "client_id": "admin-cli",
            "username": ADMIN_USER,
            "password": ADMIN_PASSWORD,
        },
        form=True,
    )
    if status != 200:  # noqa: PLR2004
        raise SystemExit(f"verify: Keycloak admin sign-in failed ({status})")
    admin = {"Authorization": f"Bearer {json.loads(body)['access_token']}"}
    mappers = [
        {
            "name": "groups",
            "protocol": "openid-connect",
            "protocolMapper": "oidc-group-membership-mapper",
            "config": {"claim.name": "groups", "full.path": "false", "access.token.claim": "true"},
        }
    ] + [
        {
            "name": audience,
            "protocol": "openid-connect",
            "protocolMapper": "oidc-audience-mapper",
            "config": {"included.client.audience": audience, "access.token.claim": "true"},
        }
        for audience in ("mcp-qdrant", "mcp-paperless")
    ]
    client = {
        "clientId": "rp-verify",
        "publicClient": True,
        "directAccessGrantsEnabled": True,
        "standardFlowEnabled": False,
        "protocolMappers": mappers,
    }
    status, body, _ = _request("POST", f"{KEYCLOAK}/admin/realms/{REALM}/clients", client, admin)
    if status not in (201, 409):
        raise SystemExit(f"verify: client registration failed ({status}) {body[:200]}")


def _token(user: str) -> str:
    status, body, _ = _request(
        "POST",
        f"{KEYCLOAK}/realms/{REALM}/protocol/openid-connect/token",
        {
            "grant_type": "password",
            "client_id": "rp-verify",
            "username": user,
            "password": PASSWORD,
        },
        form=True,
    )
    if status != 200:  # noqa: PLR2004
        raise SystemExit(f"verify: sign-in of {user} failed ({status})")
    token: str = json.loads(body)["access_token"]
    return token


def _tool(url: str, token: str, name: str, arguments: dict[str, Any]) -> tuple[int, str]:
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json, text/event-stream"}
    init = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "rp-verify", "version": "1"},
        },
    }
    status, body, answer_headers = _request("POST", url, init, headers)
    if status != 200:  # noqa: PLR2004
        return status, body
    if "mcp-session-id" in answer_headers:
        headers["Mcp-Session-Id"] = answer_headers["mcp-session-id"]
    _request("POST", url, {"jsonrpc": "2.0", "method": "notifications/initialized"}, headers)
    call = {
        "jsonrpc": "2.0",
        "id": 2,
        "method": "tools/call",
        "params": {"name": name, "arguments": arguments},
    }
    status, body, _ = _request("POST", url, call, headers)
    return status, body


def main() -> int:
    """Run the four checks; exit 1 when any fails."""
    if not PASSWORD or not ADMIN_PASSWORD:
        print(
            "verify: RP_USER_PASSWORD and RP_KEYCLOAK_ADMIN_PASSWORD are required", file=sys.stderr
        )
        return 2
    _register_client()
    alice, bob = _token("rp-alice"), _token("rp-bob")
    failures = 0

    def check(label: str, condition: bool) -> None:  # noqa: FBT001
        nonlocal failures
        print(f"{'ok  ' if condition else 'FAIL'} {label}")
        failures += 0 if condition else 1

    status, body = _tool(QDRANT_MCP, alice, "get_collection_info", {"collection": "rp-handbook"})
    check(
        "qdrant: rp-alice reads rp-handbook",
        status == HTTP_OK and '"isError":false' in body.replace(" ", ""),
    )
    status, body = _tool(QDRANT_MCP, bob, "get_collection_info", {"collection": "rp-handbook"})
    check(
        "qdrant: the server refuses rp-bob",
        status == HTTP_FORBIDDEN or '"isError":true' in body.replace(" ", ""),
    )
    _, body = _tool(PAPERLESS_MCP, alice, "search_documents", {"query": "RP"})
    check("paperless: rp-alice sees RP-A only", "RP-A.txt" in body and "RP-B.txt" not in body)
    _, body = _tool(PAPERLESS_MCP, bob, "search_documents", {"query": "RP"})
    check("paperless: rp-bob sees RP-B only", "RP-B.txt" in body and "RP-A.txt" not in body)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
