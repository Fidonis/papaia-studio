"""The mock Entra ID behaves like Entra where the platform depends on it (S7).

The end-to-end suite trusts the mock to reproduce Entra's quirks: pairwise
``sub`` versus stable ``oid``, groups as object ids, the overage pair instead
of groups, PKCE-only code flow, on-behalf-of and paged Graph answers. These
tests run the mock in-process on a free port and check each quirk, so a
green end-to-end run means the gateway coped with them.
"""

from __future__ import annotations

import base64
import hashlib
import importlib.util
import json
import secrets
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterator
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from deploy_helpers import COMPOSE_DIR

MOCK = COMPOSE_DIR / "mock-entra" / "mock_entra.py"
REDIRECT = "https://tools.example.com/gw/v1/auth/callback"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:  # noqa: ANN401
        return None


@pytest.fixture(scope="module")
def mock(monkeypatch_module: pytest.MonkeyPatch) -> Iterator[tuple[ModuleType, str]]:
    monkeypatch_module.setenv("MOCK_ENTRA_CLIENT_SECRET", "test-secret")
    monkeypatch_module.setenv("MOCK_ENTRA_USER_PASSWORD", "test-password")
    monkeypatch_module.setenv("MOCK_ENTRA_PUBLIC_URL", "http://127.0.0.1:0")
    spec = importlib.util.spec_from_file_location("mock_entra_under_test", MOCK)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    server = ThreadingHTTPServer(("127.0.0.1", 0), module.Handler)
    base = f"http://127.0.0.1:{server.server_address[1]}"
    # Point every published URL at the bound port.
    for name, value in (
        ("PUBLIC", base),
        ("ISSUER", f"{base}/{module.TENANT}/v2.0"),
        ("GRAPH", f"{base}/v1.0"),
    ):
        setattr(module, name, value)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield module, base
    server.shutdown()
    server.server_close()


@pytest.fixture(scope="module")
def monkeypatch_module() -> Iterator[pytest.MonkeyPatch]:
    patch = pytest.MonkeyPatch()
    yield patch
    patch.undo()


def _call(
    url: str, data: dict[str, str] | None = None, headers: dict[str, str] | None = None
) -> tuple[int, dict[str, str], bytes]:
    body = urllib.parse.urlencode(data).encode() if data is not None else None
    request = urllib.request.Request(url, data=body, headers=headers or {})  # noqa: S310
    opener = urllib.request.build_opener(_NoRedirect())
    try:
        with opener.open(request, timeout=10) as response:
            return response.status, dict(response.headers), response.read()
    except urllib.error.HTTPError as error:
        return error.code, dict(error.headers), error.read()


def _claims(token: str) -> dict[str, Any]:
    payload = token.split(".")[1]
    data: dict[str, Any] = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    return data


def _sign_in(module: ModuleType, base: str, user: str) -> dict[str, Any]:
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=")
    params = {
        "client_id": module.CLIENT_ID,
        "response_type": "code",
        "redirect_uri": REDIRECT,
        "scope": "openid profile email offline_access",
        "state": "s1",
        "nonce": "n1",
        "code_challenge": challenge.decode(),
        "code_challenge_method": "S256",
    }
    authorize = f"{base}/{module.TENANT}/oauth2/v2.0/authorize"
    status, _, page = _call(f"{authorize}?{urllib.parse.urlencode(params)}")
    assert status == 200 and b'id="username"' in page
    status, headers, _ = _call(authorize, {**params, "username": user, "password": "test-password"})
    assert status == 302
    location = urllib.parse.urlsplit(headers["Location"])
    code = urllib.parse.parse_qs(location.query)["code"][0]
    status, _, body = _call(
        f"{base}/{module.TENANT}/oauth2/v2.0/token",
        {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": REDIRECT,
            "code_verifier": verifier,
            "client_id": module.CLIENT_ID,
            "client_secret": "test-secret",
        },
    )
    assert status == 200, body
    tokens: dict[str, Any] = json.loads(body)
    return tokens


def test_discovery_and_keys(mock: tuple[ModuleType, str]) -> None:
    module, base = mock
    status, _, body = _call(f"{base}/{module.TENANT}/v2.0/.well-known/openid-configuration")
    document = json.loads(body)
    assert status == 200 and document["issuer"] == module.ISSUER
    assert document["code_challenge_methods_supported"] == ["S256"]
    _, _, keys = _call(document["jwks_uri"])
    assert json.loads(keys)["keys"][0]["alg"] == "RS256"


def test_signature_verifies(mock: tuple[ModuleType, str]) -> None:
    module, _ = mock
    token = module.sign_jwt({"iss": module.ISSUER, "exp": 2**40})
    assert module.verify_jwt(token) is not None
    head, body, sig = token.split(".")
    assert module.verify_jwt(f"{head}.{body}x.{sig}") is None


def test_code_flow_with_pkce_and_entra_claims(mock: tuple[ModuleType, str]) -> None:
    module, base = mock
    tokens = _sign_in(module, base, "entra-user")
    id_token = _claims(tokens["id_token"])
    user = module.USERS["entra-user"]
    assert id_token["oid"] == user["oid"] and id_token["tid"] == module.TENANT
    assert id_token["sub"] != id_token["oid"], "Entra's sub is pairwise, not the object id"
    assert id_token["groups"] == user["groups"]
    assert id_token["nonce"] == "n1"
    assert module.pairwise_sub(user["oid"], "other-app") != id_token["sub"]


def test_pkce_is_mandatory(mock: tuple[ModuleType, str]) -> None:
    module, base = mock
    params = {"client_id": module.CLIENT_ID, "response_type": "code", "redirect_uri": REDIRECT}
    status, _, _ = _call(
        f"{base}/{module.TENANT}/oauth2/v2.0/authorize?{urllib.parse.urlencode(params)}"
    )
    assert status == 400


def test_overage_and_paged_graph(mock: tuple[ModuleType, str]) -> None:
    module, base = mock
    tokens = _sign_in(module, base, "entra-overage")
    claims = _claims(tokens["id_token"])
    assert "groups" not in claims
    assert claims["_claim_names"] == {"groups": "src1"}
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}
    groups: list[str] = []
    status, _, body = _call(
        f"{base}/v1.0/me/getMemberObjects", {"securityEnabledOnly": "false"}, headers
    )
    pages = 1
    page = json.loads(body)
    groups += page["value"]
    while "@odata.nextLink" in page:
        assert page["@odata.nextLink"].startswith(f"{base}/v1.0/"), (
            "next links stay on the Graph host"
        )
        status, _, body = _call(page["@odata.nextLink"], headers=headers)
        page = json.loads(body)
        groups += page["value"]
        pages += 1
    assert status == 200 and pages >= 3
    assert groups == module.USERS["entra-overage"]["groups"]


def test_graph_refuses_foreign_tokens(mock: tuple[ModuleType, str]) -> None:
    _, base = mock
    status, _, _ = _call(f"{base}/v1.0/me/getMemberObjects", {}, {"Authorization": "Bearer x.y.z"})
    assert status == 401


def test_on_behalf_of(mock: tuple[ModuleType, str]) -> None:
    module, base = mock
    tokens = _sign_in(module, base, "entra-user")
    form = {
        "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
        "assertion": tokens["id_token"],
        "requested_token_use": "on_behalf_of",
        "scope": "api://identity-probe/.default",
        "client_id": module.CLIENT_ID,
        "client_secret": "test-secret",
    }
    status, _, body = _call(f"{base}/{module.TENANT}/oauth2/v2.0/token", form)
    assert status == 200, body
    claims = _claims(json.loads(body)["access_token"])
    assert claims["aud"] == "api://identity-probe"
    assert claims["oid"] == module.USERS["entra-user"]["oid"]
    assert claims["azp"] == module.CLIENT_ID
    wrong = {**form, "client_secret": "nope"}
    assert _call(f"{base}/{module.TENANT}/oauth2/v2.0/token", wrong)[0] == 401


def test_refresh_token_rotates(mock: tuple[ModuleType, str]) -> None:
    module, base = mock
    tokens = _sign_in(module, base, "entra-user")
    form = {
        "grant_type": "refresh_token",
        "refresh_token": tokens["refresh_token"],
        "client_id": module.CLIENT_ID,
        "client_secret": "test-secret",
    }
    url = f"{base}/{module.TENANT}/oauth2/v2.0/token"
    assert _call(url, form)[0] == 200
    assert _call(url, form)[0] == 400, "a used refresh token is rejected"


def test_not_in_production_images() -> None:
    """The mock never ships: no Dockerfile copies it."""
    root = Path(COMPOSE_DIR).parent.parent
    for dockerfile in root.glob("services/*/Dockerfile"):
        assert "mock-entra" not in dockerfile.read_text(encoding="utf-8")
