"""Pairs the gateway with the stand-ins at the development identity provider.

In the papaia stack the core confirms a pairing: the gateway may exchange a
person's token for the audience of another module. The suite test overlay has
no core, so this one-shot job does at start-up what the core would do, through
the admin API of the development Keycloak (docker-compose.suite-test.yml):

* a bearer-only client per audience (``SUITE_AUDIENCES``, for example ``flow``),
* a client scope ``aud-<audience>`` with an audience mapper,
* that scope as an optional scope of the gateway's client, which asks for it
  with ``scope=aud-<audience>`` when it exchanges a token.

The scopes are not part of the realm file: Keycloak leaves out its built-in
scopes when a realm file lists any. Running it again changes nothing. Test
use only.
"""

from __future__ import annotations

import os
import sys
import time
from typing import Any
from urllib.parse import quote

import httpx

ISSUER = os.environ["SUITE_IDP_ISSUER"].rstrip("/")
BASE, _, REALM = ISSUER.rpartition("/realms/")
GATEWAY = os.environ.get("SUITE_GATEWAY_CLIENT", "papaia-studio-gateway")
AUDIENCES = [a for a in os.environ.get("SUITE_AUDIENCES", "flow").split(",") if a.strip()]
ATTEMPTS = 30


def _admin_token(client: httpx.Client) -> str:
    response = client.post(
        f"{BASE}/realms/master/protocol/openid-connect/token",
        data={
            "grant_type": "password",
            "client_id": "admin-cli",
            "username": os.environ["SUITE_IDP_ADMIN_USER"],
            "password": os.environ["SUITE_IDP_ADMIN_PASSWORD"],
        },
    )
    response.raise_for_status()
    return str(response.json()["access_token"])


class Admin:
    """The few calls of the admin API this job needs."""

    def __init__(self, client: httpx.Client) -> None:
        self.client = client
        self.root = f"{BASE}/admin/realms/{REALM}"

    def call(self, method: str, path: str, body: Any = None) -> httpx.Response:
        response = self.client.request(method, self.root + path, json=body)
        response.raise_for_status()
        return response

    def client_id(self, client_id: str) -> str | None:
        found = self.call("GET", f"/clients?clientId={quote(client_id)}").json()
        return str(found[0]["id"]) if found else None

    def scope_id(self, name: str) -> str | None:
        scopes = self.call("GET", "/client-scopes").json()
        return next((str(s["id"]) for s in scopes if s["name"] == name), None)


def pair(admin: Admin, audience: str) -> None:
    """Lets the gateway exchange a person's token for exactly ``audience``."""
    name = f"aud-{audience}"
    if admin.scope_id(name) is None:
        admin.call(
            "POST",
            "/client-scopes",
            {
                "name": name,
                "protocol": "openid-connect",
                "attributes": {
                    "include.in.token.scope": "false",
                    "display.on.consent.screen": "false",
                },
                "protocolMappers": [
                    {
                        "name": "audience",
                        "protocol": "openid-connect",
                        "protocolMapper": "oidc-audience-mapper",
                        "config": {
                            "included.client.audience": audience,
                            "id.token.claim": "false",
                            "access.token.claim": "true",
                        },
                    }
                ],
            },
        )
    if admin.client_id(audience) is None:
        admin.call(
            "POST",
            "/clients",
            {
                "clientId": audience,
                "protocol": "openid-connect",
                "bearerOnly": True,
                "publicClient": False,
                "standardFlowEnabled": False,
            },
        )
    gateway = admin.client_id(GATEWAY)
    scope = admin.scope_id(name)
    if gateway is None or scope is None:
        raise RuntimeError(f"client {GATEWAY} or scope {name} is missing")
    admin.call("PUT", f"/clients/{gateway}/optional-client-scopes/{scope}")
    print(f"paired: {GATEWAY} may exchange for {audience}", flush=True)


def main() -> int:
    for attempt in range(1, ATTEMPTS + 1):
        try:
            with httpx.Client(timeout=10.0, trust_env=False) as client:
                client.headers["Authorization"] = f"Bearer {_admin_token(client)}"
                admin = Admin(client)
                for audience in AUDIENCES:
                    pair(admin, audience.strip())
            return 0
        except httpx.HTTPError as exc:
            # The realm is imported a moment after Keycloak reports ready.
            print(f"attempt {attempt}: {type(exc).__name__}", file=sys.stderr, flush=True)
            time.sleep(2)
    return 1


if __name__ == "__main__":
    sys.exit(main())
