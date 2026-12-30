"""Login, callback, logout and session endpoints against a respx-mocked IdP."""

from __future__ import annotations

import dataclasses
import time
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import jwt
import pytest
import respx
from cryptography.hazmat.primitives.asymmetric import ec
from gateway_testkit import ISSUER, PUBLIC_URL, Harness, default_identity

from papaia_studio_gateway.claims import ClaimMappingError, GraphGroupResolver
from papaia_studio_gateway.rpc import browser_language
from papaia_studio_gateway.sessions import seal_tokens
from papaia_studio_gateway.web import CSRF_COOKIE, LOGIN_COOKIE, SESSION_COOKIE

IDP_KEY = ec.generate_private_key(ec.SECP256R1())
GRAPH = "https://graph.example.com/v1.0"


def _jwk() -> dict[str, Any]:
    jwk: dict[str, Any] = jwt.algorithms.ECAlgorithm.to_jwk(IDP_KEY.public_key(), as_dict=True)
    return {**jwk, "kid": "idp-1", "use": "sig", "alg": "ES256"}


def _id_token(overrides: dict[str, Any]) -> str:
    now = int(time.time())
    claims: dict[str, Any] = {
        "iss": ISSUER,
        "sub": "u-carol",
        "aud": "papaia-studio",
        "iat": now,
        "exp": now + 300,
        "name": "Carol Example",
        "locale": "de",
        "groups": ["purchasing"],
        "roles": ["employee"],
        "department": "north",
    }
    claims.update(overrides)
    return jwt.encode(claims, IDP_KEY, algorithm="ES256", headers={"kid": "idp-1"})


class FakeIdp:
    """Discovery, JWKS, token and userinfo endpoints."""

    def __init__(self, router: respx.MockRouter) -> None:
        self.claims: dict[str, Any] = {}
        self.token_forms: list[dict[str, list[str]]] = []
        self.userinfo: dict[str, Any] | None = None
        #: Answer to refresh grants: status and ID-token claims (``None``: no ID token).
        self.refresh_status = 200
        self.refresh_claims: dict[str, Any] | None = {}
        router.get(f"{ISSUER}/.well-known/openid-configuration").mock(
            return_value=httpx.Response(
                200,
                json={
                    "issuer": ISSUER,
                    "authorization_endpoint": f"{ISSUER}/auth",
                    "token_endpoint": f"{ISSUER}/token",
                    "jwks_uri": f"{ISSUER}/certs",
                    "userinfo_endpoint": f"{ISSUER}/userinfo",
                    "end_session_endpoint": f"{ISSUER}/logout",
                    "id_token_signing_alg_values_supported": ["ES256", "RS256", "HS256"],
                },
            )
        )
        router.get(f"{ISSUER}/certs").mock(
            return_value=httpx.Response(200, json={"keys": [_jwk()]})
        )
        router.post(f"{ISSUER}/token").mock(side_effect=self._token)
        router.get(f"{ISSUER}/userinfo").mock(side_effect=self._userinfo)

    def _token(self, request: httpx.Request) -> httpx.Response:
        form = parse_qs(request.content.decode())
        self.token_forms.append(form)
        if form["grant_type"] == ["refresh_token"]:
            if self.refresh_status != 200:  # noqa: PLR2004
                return httpx.Response(self.refresh_status, json={"error": "invalid_grant"})
            return httpx.Response(
                200,
                json={
                    "access_token": "idp-at",
                    "token_type": "Bearer",
                    "expires_in": 300,
                    **(
                        {}
                        if self.refresh_claims is None
                        else {"id_token": _id_token(self.refresh_claims)}
                    ),
                },
            )
        nonce = self.claims.pop("__nonce")
        return httpx.Response(
            200,
            json={
                "access_token": "idp-at",
                "token_type": "Bearer",
                "expires_in": 300,
                "refresh_token": "idp-rt",
                "id_token": _id_token({"nonce": nonce, **self.claims}),
            },
        )

    def _userinfo(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer idp-at"
        return httpx.Response(200, json=self.userinfo or {"sub": "u-carol"})


async def _login(
    harness: Harness, idp: FakeIdp, *, return_to: str = "/apps/x", **claims: Any
) -> httpx.Response:
    start = await harness.client.get("/gw/v1/auth/login", params={"return_to": return_to})
    assert start.status_code == 302
    query = parse_qs(urlparse(start.headers["location"]).query)
    assert query["code_challenge_method"] == ["S256"]
    assert query["redirect_uri"] == [PUBLIC_URL + "/gw/v1/auth/callback"]
    idp.claims = {"__nonce": query["nonce"][0], **claims}
    return await harness.client.get(
        "/gw/v1/auth/callback", params={"code": "c0de", "state": query["state"][0]}
    )


@respx.mock(assert_all_called=False)
async def test_login_creates_session_with_host_cookies(
    harness: Harness, respx_mock: respx.MockRouter
) -> None:
    idp = FakeIdp(respx_mock)
    response = await _login(harness, idp)
    assert response.status_code == 302
    assert response.headers["location"] == "/apps/x"
    cookies = response.headers.get_list("set-cookie")
    session_cookie = next(c for c in cookies if c.startswith(SESSION_COOKIE + "="))
    csrf_cookie = next(c for c in cookies if c.startswith(CSRF_COOKIE + "="))
    for cookie in (session_cookie, csrf_cookie):
        assert "Secure" in cookie and "Path=/" in cookie and "Domain" not in cookie
    assert "HttpOnly" in session_cookie and "HttpOnly" not in csrf_cookie
    assert "samesite=strict" in csrf_cookie.lower()
    # Lax, not Strict: deep links from mail must arrive signed in (web.py); never None.
    assert "samesite=lax" in session_cookie.lower()
    assert "max-age" in session_cookie.lower() or "expires" in session_cookie.lower()
    form = idp.token_forms[-1]
    assert form["grant_type"] == ["authorization_code"]
    assert len(form["code_verifier"][0]) >= 43
    info = await harness.client.get("/gw/v1/session")
    assert info.json()["display_name"] == "Carol Example"
    assert info.json()["locale"] == "de"
    stored = next(iter(harness.sessions._rows.values()))  # noqa: SLF001
    assert stored.identity.attributes == {"department": "north"}
    # The IdP tokens are kept sealed, never in clear text.
    assert b"idp-at" not in stored.sealed_tokens
    assert stored.tokens(harness.gateway.sealed).access_token == "idp-at"


@respx.mock(assert_all_called=False)
async def test_callback_rejects_wrong_state_and_missing_cookie(
    harness: Harness, respx_mock: respx.MockRouter
) -> None:
    FakeIdp(respx_mock)
    await harness.client.get("/gw/v1/auth/login")
    bad = await harness.client.get("/gw/v1/auth/callback", params={"code": "c", "state": "x"})
    assert bad.status_code == 400
    harness.client.cookies.delete(LOGIN_COOKIE)
    missing = await harness.client.get("/gw/v1/auth/callback", params={"code": "c", "state": "x"})
    assert missing.status_code == 400
    harness.client.cookies.set(LOGIN_COOKIE, "garbage", domain="tools.example.com")
    tampered = await harness.client.get("/gw/v1/auth/callback", params={"code": "c", "state": "x"})
    assert tampered.status_code == 400
    error = await harness.client.get("/gw/v1/auth/callback", params={"error": "access_denied"})
    assert error.status_code == 400
    reasons = [e["reason"] for e in harness.sink.events("login_failure")]
    assert reasons == ["state_mismatch", "no_login_state", "login_state_invalid", "provider_error"]


@pytest.mark.parametrize(
    "claims",
    [
        {"nonce": "other"},
        {"aud": "someone-else"},
        {"iss": "https://evil.example"},
        {"exp": int(time.time()) - 3600},
        {"aud": ["papaia-studio", "other"]},  # several audiences without azp
    ],
)
@respx.mock(assert_all_called=False)
async def test_callback_rejects_invalid_id_tokens(
    harness: Harness, respx_mock: respx.MockRouter, claims: dict[str, Any]
) -> None:
    idp = FakeIdp(respx_mock)
    response = await _login(harness, idp, **claims)
    assert response.status_code == 400
    assert not harness.sessions._rows  # noqa: SLF001


@respx.mock(assert_all_called=False)
async def test_userinfo_subject_must_match(harness: Harness, respx_mock: respx.MockRouter) -> None:
    idp = FakeIdp(respx_mock)
    idp.userinfo = {"sub": "u-mallory"}
    response = await _login(harness, idp)
    assert response.status_code == 400
    assert harness.sink.events("login_failure")[-1]["reason"] == "userinfo_subject_mismatch"


@respx.mock(assert_all_called=False)
async def test_open_redirect_is_neutralised(harness: Harness, respx_mock: respx.MockRouter) -> None:
    idp = FakeIdp(respx_mock)
    response = await _login(harness, idp, return_to="//evil.example/x")
    assert response.headers["location"] == "/"


@respx.mock(assert_all_called=False)
async def test_entra_group_overage_is_resolved_through_graph(
    harness: Harness, respx_mock: respx.MockRouter
) -> None:
    idp = FakeIdp(respx_mock)
    harness.gateway.claims = dataclasses.replace(harness.gateway.claims, entra_group_overage=True)
    harness.gateway.graph = GraphGroupResolver(httpx.AsyncClient(), base_url=GRAPH)
    respx_mock.post(f"{GRAPH}/me/getMemberObjects").mock(
        return_value=httpx.Response(
            200, json={"value": ["g1"], "@odata.nextLink": f"{GRAPH}/next?page=2"}
        )
    )
    respx_mock.get(f"{GRAPH}/next").mock(return_value=httpx.Response(200, json={"value": ["g2"]}))
    response = await _login(
        harness, idp, groups=None, _claim_names={"groups": "src1"}, _claim_sources={}
    )
    assert response.status_code == 302
    stored = next(iter(harness.sessions._rows.values()))  # noqa: SLF001
    assert stored.identity.groups == frozenset({"g1", "g2"})


@respx.mock(assert_all_called=False)
async def test_group_overage_without_graph_means_no_groups(
    harness: Harness, respx_mock: respx.MockRouter
) -> None:
    idp = FakeIdp(respx_mock)
    response = await _login(harness, idp, hasgroups=True)
    assert response.status_code == 302
    stored = next(iter(harness.sessions._rows.values()))  # noqa: SLF001
    assert stored.identity.groups == frozenset()


async def test_graph_pagination_cannot_leave_the_graph_host() -> None:
    async with respx.mock() as router:
        router.post(f"{GRAPH}/me/getMemberObjects").mock(
            return_value=httpx.Response(
                200, json={"value": ["g1"], "@odata.nextLink": "https://evil.example/steal"}
            )
        )
        async with httpx.AsyncClient() as http:
            resolver = GraphGroupResolver(http, base_url=GRAPH)

            with pytest.raises(ClaimMappingError):
                await resolver.groups("token")


@respx.mock(assert_all_called=False)
async def test_logout_needs_csrf_and_returns_provider_logout(
    harness: Harness, respx_mock: respx.MockRouter
) -> None:
    idp = FakeIdp(respx_mock)
    await _login(harness, idp)
    csrf = harness.client.cookies.get(CSRF_COOKIE)
    assert csrf
    refused = await harness.client.post("/gw/v1/auth/logout")
    assert refused.status_code == 403
    response = await harness.client.post(
        "/gw/v1/auth/logout", headers={"X-Papaia-Studio-CSRF": csrf}
    )
    assert response.status_code == 200
    # Nothing the browser kept of the session stays on the device.
    assert response.headers["clear-site-data"] == '"cache"'
    url = response.json()["logout_url"]
    assert url.startswith(f"{ISSUER}/logout?")
    assert "id_token_hint=" in url
    assert not harness.sessions._rows  # noqa: SLF001
    assert (await harness.client.get("/gw/v1/session")).status_code == 401
    anonymous = await harness.client.post("/gw/v1/auth/logout")
    assert anonymous.json() == {"logout_url": None}


async def test_login_unavailable_when_idp_is_down(harness: Harness) -> None:
    async with respx.mock() as router:
        router.get(f"{ISSUER}/.well-known/openid-configuration").mock(
            return_value=httpx.Response(500)
        )
        response = await harness.client.get("/gw/v1/auth/login")
    assert response.status_code == 503


async def test_expired_and_idle_sessions_are_refused(harness: Harness) -> None:

    session = await harness.login()
    harness.gateway.clock = lambda: datetime.now(UTC) + timedelta(hours=2)  # idle > 1 h
    assert (await harness.client.get("/gw/v1/session")).status_code == 401
    assert await harness.sessions.get(session.id_hash) is None
    harness.gateway.clock = lambda: datetime.now(UTC)
    harness.client.cookies.set(SESSION_COOKIE, "x" * 300, domain="tools.example.com")
    assert (await harness.client.get("/gw/v1/session")).status_code == 401


@respx.mock(assert_all_called=False)
async def test_step_up_login_forces_a_fresh_sign_in_and_records_auth_time(
    harness: Harness, respx_mock: respx.MockRouter
) -> None:
    idp = FakeIdp(respx_mock)
    start = await harness.client.get("/gw/v1/auth/login", params={"step_up": "1"})
    query = parse_qs(urlparse(start.headers["location"]).query)
    assert query["prompt"] == ["login"]
    assert query["max_age"] == ["0"]
    plain = await harness.client.get("/gw/v1/auth/login")
    assert "prompt" not in parse_qs(urlparse(plain.headers["location"]).query)
    # The session keeps the IdP's auth_time (an old SSO sign-in stays old).
    old = int(time.time()) - 7200
    await _login(harness, idp, auth_time=old)
    stored = next(iter(harness.sessions._rows.values()))  # noqa: SLF001
    assert stored.auth_time is not None
    assert int(stored.auth_time.timestamp()) == old
    assert not harness.gateway.step_up_fresh(stored)


async def test_a_missing_locale_claim_is_reported_as_unknown(harness: Harness) -> None:
    """UX-04: without a locale claim the console picks the browser or deployment language."""
    await harness.login(default_identity(locale=""))
    info = (await harness.client.get("/gw/v1/session")).json()
    assert info["locale"] is None and info["user"]["locale"] is None
    me = (await harness.rpc("user.me", {})).json()
    assert me["result"]["locale"] == "en"  # the app contract keeps a string
    # Apps follow the browser when the sign-in has no language.
    harness.client.headers["Accept-Language"] = "de-DE,de;q=0.9,en;q=0.5"
    me = (await harness.rpc("user.me", {})).json()
    assert me["result"]["locale"] == "de-DE"


async def test_the_locale_claim_wins_over_the_browser_language(harness: Harness) -> None:
    await harness.login(default_identity(locale="en"))
    harness.client.headers["Accept-Language"] = "de-DE"
    me = (await harness.rpc("user.me", {})).json()
    assert me["result"]["locale"] == "en"


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        (None, None),
        ("", None),
        ("de-DE", "de-DE"),
        ("en;q=0.4, de;q=0.8", "de"),
        ("*", None),
        ("de;q=0, fr", "fr"),
        ("de;q=x, en", "en"),
        ("<script>", None),
        ("x" * 300, None),
    ],
)
def test_browser_language_reads_only_well_formed_tags(
    header: str | None, expected: str | None
) -> None:
    assert browser_language(header) == expected


def _expire_idp_tokens(harness: Harness) -> bytes:
    """Make the stored IdP access token look expired; returns the session id digest."""
    id_hash, stored = next(iter(harness.sessions._rows.items()))  # noqa: SLF001
    tokens = stored.tokens(harness.gateway.sealed)
    expired = dataclasses.replace(tokens, expires_at=int(time.time()) - 1)
    harness.sessions._rows[id_hash] = dataclasses.replace(  # noqa: SLF001
        stored, sealed_tokens=seal_tokens(harness.gateway.sealed, expired)
    )
    return id_hash


@respx.mock(assert_all_called=False)
async def test_expired_idp_tokens_are_refreshed_and_groups_follow_the_idp(
    harness: Harness, respx_mock: respx.MockRouter
) -> None:
    """Group changes at the IdP reach a running session when its access token expires."""
    idp = FakeIdp(respx_mock)
    await _login(harness, idp, groups=["purchasing", "share-group"])
    id_hash = next(iter(harness.sessions._rows))  # noqa: SLF001
    assert harness.sessions._rows[id_hash].identity.groups == {"purchasing", "share-group"}  # noqa: SLF001
    # Not yet expired: no refresh.
    assert (await harness.client.get("/gw/v1/session")).status_code == 200
    assert [f["grant_type"] for f in idp.token_forms] == [["authorization_code"]]

    _expire_idp_tokens(harness)
    idp.refresh_claims = {"groups": ["purchasing"]}
    assert (await harness.client.get("/gw/v1/session")).status_code == 200
    assert idp.token_forms[-1]["grant_type"] == ["refresh_token"]
    assert idp.token_forms[-1]["refresh_token"] == ["idp-rt"]
    stored = harness.sessions._rows[id_hash]  # noqa: SLF001
    assert stored.identity.groups == {"purchasing"}
    tokens = stored.tokens(harness.gateway.sealed)
    assert tokens.expires_at is not None and tokens.expires_at > time.time()
    # The IdP sent no new refresh token: the old one is kept.
    assert tokens.refresh_token == "idp-rt"


@respx.mock(assert_all_called=False)
async def test_groups_follow_the_idp_without_a_new_id_token(
    harness: Harness, respx_mock: respx.MockRouter
) -> None:
    """Keycloak sends no ID token on a refresh once a token of the session was exchanged."""
    idp = FakeIdp(respx_mock)
    await _login(harness, idp, groups=["purchasing", "share-group"])
    id_hash = next(iter(harness.sessions._rows))  # noqa: SLF001
    signed_in = harness.sessions._rows[id_hash].tokens(harness.gateway.sealed).id_token  # noqa: SLF001
    idp.refresh_claims = None

    _expire_idp_tokens(harness)
    idp.userinfo = {"sub": "u-carol", "groups": ["purchasing"], "roles": ["employee"]}
    assert (await harness.client.get("/gw/v1/session")).status_code == 200
    stored = harness.sessions._rows[id_hash]  # noqa: SLF001
    assert stored.identity.groups == {"purchasing"}
    assert stored.identity.display_name == "Carol Example"
    # Kept for the sign-out at the provider.
    assert signed_in is not None
    assert stored.tokens(harness.gateway.sealed).id_token == signed_in

    # Out of the last group: the claim is missing, and the old one does not count.
    _expire_idp_tokens(harness)
    idp.userinfo = {"sub": "u-carol", "roles": ["employee"]}
    assert (await harness.client.get("/gw/v1/session")).status_code == 200
    assert harness.sessions._rows[id_hash].identity.groups == frozenset()  # noqa: SLF001


@respx.mock(assert_all_called=False)
async def test_a_provider_without_rights_in_userinfo_keeps_the_session_as_it_is(
    harness: Harness, respx_mock: respx.MockRouter, caplog: pytest.LogCaptureFixture
) -> None:
    idp = FakeIdp(respx_mock)
    await _login(harness, idp)
    _expire_idp_tokens(harness)
    idp.refresh_claims = None
    assert (await harness.client.get("/gw/v1/session")).status_code == 200
    stored = next(iter(harness.sessions._rows.values()))  # noqa: SLF001
    assert stored.identity.groups == {"purchasing"}
    assert "groups not re-read" in caplog.text


@respx.mock(assert_all_called=False)
async def test_userinfo_of_another_person_ends_the_session(
    harness: Harness, respx_mock: respx.MockRouter
) -> None:
    idp = FakeIdp(respx_mock)
    await _login(harness, idp)
    _expire_idp_tokens(harness)
    idp.refresh_claims = None
    idp.userinfo = {"sub": "u-mallory", "groups": ["purchasing"]}
    assert (await harness.client.get("/gw/v1/session")).status_code == 401


@respx.mock(assert_all_called=False)
async def test_refused_refresh_ends_the_session(
    harness: Harness, respx_mock: respx.MockRouter
) -> None:
    """An IdP that refuses the refresh (session revoked, user disabled) ends the session."""
    idp = FakeIdp(respx_mock)
    await _login(harness, idp)
    _expire_idp_tokens(harness)
    idp.refresh_status = 400
    assert (await harness.client.get("/gw/v1/session")).status_code == 401
    assert harness.sessions._rows == {}  # noqa: SLF001


@respx.mock(assert_all_called=False)
async def test_unreachable_idp_keeps_the_session(
    harness: Harness, respx_mock: respx.MockRouter
) -> None:
    """A failing IdP is not a revocation: the session continues with its identity."""
    idp = FakeIdp(respx_mock)
    await _login(harness, idp)
    _expire_idp_tokens(harness)
    idp.refresh_status = 503
    assert (await harness.client.get("/gw/v1/session")).status_code == 200
    stored = next(iter(harness.sessions._rows.values()))  # noqa: SLF001
    assert stored.identity.groups == {"purchasing"}


@respx.mock(assert_all_called=False)
async def test_refresh_naming_another_subject_ends_the_session(
    harness: Harness, respx_mock: respx.MockRouter
) -> None:
    idp = FakeIdp(respx_mock)
    await _login(harness, idp)
    _expire_idp_tokens(harness)
    idp.refresh_claims = {"sub": "u-mallory"}
    assert (await harness.client.get("/gw/v1/session")).status_code == 401


async def test_the_session_names_the_person_only_by_a_keyed_offline_queue_tag(
    harness: Harness,
) -> None:
    """C2: the shell tags offline entries per person without storing the subject id."""
    await harness.login()
    first = (await harness.client.get("/gw/v1/session")).json()["person_tag"]
    again = (await harness.client.get("/gw/v1/session")).json()["person_tag"]
    assert first == again
    assert len(first) == 32 and "u-alice" not in first
    assert first != harness.gateway.access_log.pseudonym("default", "u-alice")
    harness.client.cookies.clear()
    await harness.login(default_identity(sub="u-bob"))
    other = (await harness.client.get("/gw/v1/session")).json()["person_tag"]
    assert other != first
