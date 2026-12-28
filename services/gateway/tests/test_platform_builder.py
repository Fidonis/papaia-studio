"""The platform's person token at the builder server (ADR-0094).

The workplace (``papaia-work``) calls the builder server with a token of the
platform's identity provider. The gateway answers for it, for that server alone:
everything else a token could reach stays closed to it.
"""

from __future__ import annotations

import asyncio
import base64
import json
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpx
import httpx2
import jwt
import psycopg
import pytest
from assistant_keys import ISSUER, AssistKeys
from gateway_testkit import (
    BUILDER_MCP_SECRET,
    PUBLIC_URL,
    TENANT,
    FakeControlPlane,
    Harness,
    build_harness,
)
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from psycopg_pool import AsyncConnectionPool
from pydantic import SecretStr

from papaia_studio_builder_mcp.server import create_app as create_builder
from papaia_studio_builder_mcp.settings import BuilderSettings
from papaia_studio_control_plane.app import create_app as create_control_plane
from papaia_studio_control_plane.context import build_context
from papaia_studio_control_plane.migrations import upgrade_head
from papaia_studio_control_plane.settings import Settings as ControlPlaneSettings
from papaia_studio_core.classes import DataClass
from papaia_studio_gateway.assistant_auth import JwksSource
from papaia_studio_gateway.bootstrap import oauth_clients
from papaia_studio_gateway.claims import ClaimMapping, Identity
from papaia_studio_gateway.config import Settings, load_settings
from papaia_studio_gateway.crypto import token_digest
from papaia_studio_gateway.db import migrate
from papaia_studio_gateway.oauth import (
    ACCESS_TOKEN_TYPE,
    TOKEN_EXCHANGE_GRANT,
    Channel,
    Grant,
    OAuthClient,
    OAuthServer,
    PostgresOAuthStore,
    PrincipalLookup,
)
from papaia_studio_gateway.platform_builder import (
    BUILDER_AUDIENCE,
    MAX_LIFETIME,
    WORKPLACE_CLIENT_ID,
    PlatformBuilderTokens,
    PlatformTokenError,
    platform_builder_tokens,
)
from papaia_studio_gateway.task_source import TaskSourceAuth, TaskSourceSurface

RESOURCE = PUBLIC_URL + "/builder/mcp"
INTERNAL_SECRET = "i" * 40
FORM = {"Content-Type": "application/x-www-form-urlencoded"}
ENV = {
    "PAPAIA_STUDIO_PUBLIC_URL": PUBLIC_URL,
    "PAPAIA_STUDIO_OIDC_ISSUER": ISSUER,
    "PAPAIA_STUDIO_OIDC_CLIENT_ID": "papaia-studio-gateway",
    "PAPAIA_STUDIO_CONTROL_PLANE_URL": "http://cp.internal",
    "PAPAIA_STUDIO_SESSION_ENCRYPTION_KEY": "A" * 43 + "=",
    "PAPAIA_STUDIO_PSEUDONYM_KEY": "B" * 43 + "=",
    "PAPAIA_STUDIO_BUILDER_MCP_CLIENT_SECRET": BUILDER_MCP_SECRET,
}
MAPPING = ClaimMapping(department="department", person_id="person_id")


@pytest.fixture(scope="module")
def keys() -> AssistKeys:
    return AssistKeys()


def verifier(keys: AssistKeys) -> PlatformBuilderTokens:
    """What :func:`platform_builder_tokens` builds, with the test issuer's keys at hand."""
    return PlatformBuilderTokens(
        TaskSourceAuth(
            issuer=ISSUER,
            audience=BUILDER_AUDIENCE,
            callers=frozenset({WORKPLACE_CLIENT_ID}),
            keys=JwksSource(None, document=keys.idp_jwks()),
            claims=MAPPING,
            max_lifetime=MAX_LIFETIME,
        )
    )


def token(keys: AssistKeys, sub: str = "u-anna", **overrides: Any) -> str:
    """A token shaped like the workplace's exchanged person token."""
    claims: dict[str, Any] = {
        "aud": BUILDER_AUDIENCE,
        "azp": WORKPLACE_CLIENT_ID,
        "person_id": f"p-{sub}",
        "name": "Anna Beispiel",
        "locale": "de",
        "roles": ["studio-member"],
    }
    claims.update(overrides)
    return keys.token(sub, **claims)


def enable(
    harness: Harness,
    keys: AssistKeys,
    *,
    lookup: PrincipalLookup | None = None,
    extra: dict[str, OAuthClient] | None = None,
) -> OAuthServer:
    """Give the harness the server bootstrap builds in the papaia stack."""
    old = harness.gateway.oauth
    assert old is not None
    server = OAuthServer(
        old.store,
        old.settings,
        {**oauth_clients(load_settings(ENV)), **(extra or {})},
        principal_lookup=lookup,
        platform_tokens=verifier(keys),
        builder_clients=harness.gateway.state.builder_clients,
    )
    # The routes hold the server of the application's start; swap its content.
    old.__dict__.update(server.__dict__)
    return old


@pytest.fixture
async def suite(keys: AssistKeys) -> AsyncIterator[Harness]:
    harness = build_harness(FakeControlPlane())
    enable(harness, keys)
    await harness.gateway.state.poll_once()
    yield harness
    await harness.client.aclose()
    for closer in harness.gateway.closers:
        await closer()


def basic(client_id: str = BUILDER_AUDIENCE, secret: str = BUILDER_MCP_SECRET) -> dict[str, str]:
    raw = base64.b64encode(f"{client_id}:{secret}".encode()).decode()
    return {**FORM, "Authorization": f"Basic {raw}"}


async def introspect(harness: Harness, bearer: str, headers: dict[str, str] | None = None) -> Any:
    return await harness.client.post(
        "/gw/v1/oauth/introspect", data={"token": bearer}, headers=headers or basic()
    )


async def exchange(
    harness: Harness,
    bearer: str,
    headers: dict[str, str] | None = None,
    audience: str = "papaia-studio-api",
) -> Any:
    return await harness.client.post(
        "/gw/v1/oauth/token",
        data={
            "grant_type": TOKEN_EXCHANGE_GRANT,
            "subject_token": bearer,
            "subject_token_type": ACCESS_TOKEN_TYPE,
            "audience": audience,
        },
        headers=headers or basic(),
    )


# ------------------------------------------------------------------------ switched on


async def test_only_the_papaia_stack_with_a_builder_server_accepts_the_token() -> None:
    async with httpx.AsyncClient() as http:

        def built(settings: Settings) -> PlatformBuilderTokens | None:
            return platform_builder_tokens(settings, http, MAPPING)

        settings = load_settings(ENV)
        suite_mode = settings.model_copy(update={"mode": "suite"})
        assert isinstance(built(suite_mode), PlatformBuilderTokens)
        assert built(settings) is None
        assert built(suite_mode.model_copy(update={"builder_mcp_client_secret": None})) is None


async def test_without_the_verifier_the_token_is_unknown(
    harness: Harness, keys: AssistKeys
) -> None:
    bearer = token(keys)
    assert (await introspect(harness, bearer)).json() == {"active": False}
    assert (await exchange(harness, bearer)).json()["error"] == "invalid_grant"


# ---------------------------------------------------------------------- what it yields


async def test_introspection_answers_in_the_shape_of_a_builder_token(
    suite: Harness, keys: AssistKeys
) -> None:
    bearer = token(keys)
    claims = jwt.decode(bearer, options={"verify_signature": False})
    answer = await introspect(suite, bearer)
    assert answer.status_code == 200
    assert answer.headers["cache-control"] == "no-store"
    assert answer.json() == {
        "active": True,
        "iss": PUBLIC_URL,
        "sub": "u-anna",
        "aud": RESOURCE,
        "client_id": "papaia-work",
        "token_type": "Bearer",
        "exp": claims["exp"],
        "iat": claims["iat"],
        "scope": "",
        "locale": "de",
        "ty_tenant": TENANT,
        "ty_channel": "builder",
        "ty_class_ceiling": "internal",
        "ty_builder_clients": "on",
    }


async def test_exchange_gives_a_short_api_token_and_never_a_refresh_token(
    suite: Harness, keys: AssistKeys
) -> None:
    bearer = token(keys, exp_in=120)
    answer = await exchange(suite, bearer)
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert "refresh_token" not in body
    assert body["issued_token_type"] == ACCESS_TOKEN_TYPE
    assert body["ty_channel"] == "builder" and body["ty_class_ceiling"] == "internal"
    # It ends with the platform token.
    assert 0 < body["expires_in"] <= 120
    api = {"Authorization": f"Bearer {body['access_token']}"}
    listed = await suite.client.get("/api/v1/connectors", headers=api)
    assert listed.status_code == 201  # the fake control plane's answer
    assertion = jwt.decode(
        suite.control_plane.proxied[-1].headers["x-papaia-studio-principal"],
        options={"verify_signature": False},
    )
    assert assertion["sub"] == "u-anna"
    assert assertion["ty_channel"] == "builder"
    assert assertion["ty_class_ceiling"] == "internal"
    assert assertion["ty_person"] == "p-u-anna"
    # The builder channel's limits hold: nothing is published or configured.
    for method, path in (("POST", "apps/a/releases/r:promote"), ("PUT", "connectors/hr")):
        refused = await suite.client.request(method, f"/api/v1/{path}", headers=api, json={})
        assert refused.status_code == 403
    now = suite.gateway.clock()
    suite.gateway.clock = lambda: now + timedelta(seconds=121)
    assert (await suite.client.get("/api/v1/connectors", headers=api)).status_code == 401
    assert (await introspect(suite, bearer)).json() == {"active": False}


async def test_repeated_calls_do_not_pile_up_rows_and_expired_ones_go(
    suite: Harness, keys: AssistKeys
) -> None:
    assert suite.gateway.oauth is not None
    store: Any = suite.gateway.oauth.store
    bearer = token(keys)
    for _ in range(3):
        assert (await introspect(suite, bearer)).json()["active"] is True
    assert store.grants == {} and store.tokens == {}, "introspection writes nothing"
    issued = {(await exchange(suite, bearer)).json()["access_token"] for _ in range(5)}
    assert len(issued) == 1
    assert len(store.grants) == 1 and len(store.tokens) == 1
    # Nothing readable is stored: neither the platform token nor the API token.
    (grant,) = store.grants.values()
    assert bearer not in str(store.grants) and next(iter(issued)) not in str(store.tokens)
    assert grant.channel is Channel.BUILDER and grant.client_id == "papaia-work"
    await store.purge(suite.gateway.clock() + timedelta(seconds=MAX_LIFETIME + 1))
    assert store.grants == {} and store.tokens == {}


async def test_the_internal_grant_is_no_device_sign_in_of_the_person(
    suite: Harness, keys: AssistKeys
) -> None:
    session = await suite.login()
    sub = session.identity.sub
    assert (await exchange(suite, token(keys, sub))).status_code == 200
    assert suite.gateway.oauth is not None
    store: Any = suite.gateway.oauth.store
    (grant_id,) = store.grants
    assert (await suite.client.get("/gw/v1/oauth/grants")).json() == {"items": []}
    assert not await suite.gateway.oauth.revoke_grant(
        session.identity.tenant, sub, grant_id, suite.gateway.clock()
    )


async def test_revoked_rights_end_the_grant_for_every_copy_of_the_token(
    suite: Harness, keys: AssistKeys
) -> None:
    bearer = token(keys)
    api = (await exchange(suite, bearer)).json()["access_token"]
    assert suite.gateway.oauth is not None
    store: Any = suite.gateway.oauth.store
    (grant,) = store.grants.values()
    await store.revoke_grants_of(grant.tenant, grant.sub, suite.gateway.clock())
    listed = await suite.client.get("/api/v1/apps", headers={"Authorization": f"Bearer {api}"})
    assert listed.status_code == 401
    assert (await introspect(suite, bearer)).json() == {"active": False}
    assert (await exchange(suite, bearer)).status_code == 400
    # The signature's last character has unused bits: the same token, written otherwise.
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
    twin = bearer[:-1] + alphabet[alphabet.index(bearer[-1]) ^ 1]
    assert (await exchange(suite, twin)).status_code == 400
    assert len(store.grants) == 1


# ------------------------------------------------------------------------- refusals


def _symmetric(keys: AssistKeys) -> str:
    claims = jwt.decode(token(keys), options={"verify_signature": False})
    return jwt.encode(claims, "a-shared-secret-that-is-long-enough-0123456789", algorithm="HS256")


def _unsigned(keys: AssistKeys) -> str:
    claims = jwt.decode(token(keys), options={"verify_signature": False})
    return jwt.encode(claims, "", algorithm="none")


def _stripped(keys: AssistKeys) -> str:
    return token(keys).rpartition(".")[0] + "."


def _nobody(keys: AssistKeys) -> str:
    claims = jwt.decode(token(keys), options={"verify_signature": False})
    del claims["sub"]
    return jwt.encode(claims, keys.idp, algorithm="RS256", headers={"kid": "idp-1"})


REFUSED: dict[str, tuple[Any, str]] = {
    "another caller": (lambda k: token(k, azp="papaia-me"), "caller"),
    "no caller": (lambda k: token(k, azp=None), "caller"),
    "two audiences": (lambda k: token(k, aud=[BUILDER_AUDIENCE, "papaia-studio"]), "audience"),
    "another audience": (lambda k: token(k, aud="papaia-studio"), "audience"),
    "a service account": (lambda k: token(k, client_id="papaia-work"), "service_token"),
    "nobody": (_nobody, "invalid"),
    "longer than 300 s": (lambda k: token(k, exp_in=MAX_LIFETIME + 1), "lifetime"),
    "expired": (lambda k: token(k, iat=int(time.time()) - 200, exp_in=-60), "expired"),
    "another issuer": (lambda k: token(k, iss="https://evil.example.com/realms/x"), "issuer"),
    "another key": (lambda k: token(AssistKeys()), "signature"),
    "a symmetric signature": (_symmetric, "invalid"),
    "alg none": (_unsigned, "invalid"),
    "no signature": (_stripped, "signature"),
}


@pytest.mark.parametrize("name", REFUSED)
async def test_a_token_outside_the_contract_is_refused_everywhere(
    suite: Harness, keys: AssistKeys, name: str
) -> None:
    make, code = REFUSED[name]
    bearer = make(keys)
    with pytest.raises(PlatformTokenError) as caught:
        await verifier(keys).verify(bearer)
    assert caught.value.code == code
    answer = await introspect(suite, bearer)
    assert (answer.status_code, answer.json()) == (200, {"active": False})
    refused = await exchange(suite, bearer)
    assert (refused.status_code, refused.json()["error"]) == (400, "invalid_grant")
    assert suite.gateway.oauth is not None
    store: Any = suite.gateway.oauth.store
    assert store.grants == {}
    # Recorded with the reason, never with the token.
    assert suite.sink.events("builder_platform_token_refused")
    assert bearer not in str(suite.sink.records)


async def test_a_person_known_as_inactive_is_refused_and_a_new_one_is_not(
    suite: Harness, keys: AssistKeys
) -> None:
    states: dict[str, Any] = {
        "u-gone": (False, frozenset(), frozenset()),
        "u-new": None,
        "u-anna": (True, frozenset({"purchasing"}), frozenset()),
    }

    async def lookup(tenant: str, sub: str) -> Any:
        if sub == "u-down":
            raise httpx.ConnectError("unreachable")
        return states[sub]

    enable(suite, keys, lookup=lookup)
    gone = token(keys, "u-gone")
    assert (await introspect(suite, gone)).json() == {"active": False}
    assert (await exchange(suite, gone)).status_code == 400
    for sub in ("u-new", "u-anna", "u-down"):
        assert (await introspect(suite, token(keys, sub))).json()["active"] is True, sub
        assert (await exchange(suite, token(keys, sub))).status_code == 200, sub
    # Deactivated after the exchange: the API token stops at the next refresh.
    assert suite.gateway.oauth is not None
    store: Any = suite.gateway.oauth.store
    bearer = token(keys, "u-anna")
    api = {"Authorization": f"Bearer {(await exchange(suite, bearer)).json()['access_token']}"}
    states["u-anna"] = states["u-gone"]
    await store.mark_grants_for_refresh("default", "u-anna")
    assert (await suite.client.get("/api/v1/apps", headers=api)).status_code == 401
    # A new person's grant survives a refresh that still does not know them.
    fresh = {
        "Authorization": "Bearer "
        + (await exchange(suite, token(keys, "u-new"))).json()["access_token"]
    }
    await store.mark_grants_for_refresh("default", "u-new")
    assert (await suite.client.get("/api/v1/apps", headers=fresh)).status_code != 401


async def test_a_token_without_groups_gets_those_of_the_last_console_sign_in(
    suite: Harness, keys: AssistKeys
) -> None:
    """The workplace's client maps no groups; shared apps would be missing without a word."""

    async def lookup(_tenant: str, _sub: str) -> Any:
        return True, frozenset({"Einkauf"}), frozenset({"platform_admin"})

    enable(suite, keys, lookup=lookup)
    api = (await exchange(suite, token(keys, groups=None))).json()["access_token"]
    await suite.client.get("/api/v1/me/apps", headers={"Authorization": f"Bearer {api}"})
    sent = jwt.decode(
        suite.control_plane.proxied[-1].headers["x-papaia-studio-principal"],
        options={"verify_signature": False},
    )
    assert sent["ty_groups"] == ["Einkauf"]
    # Roles stay those of the token.
    assert "platform_admin" not in sent["ty_roles"]


async def test_unreachable_keys_answer_503(suite: Harness, keys: AssistKeys) -> None:
    server = suite.gateway.oauth
    assert server is not None
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(500))
    ) as http:
        settings = load_settings(ENV).model_copy(update={"mode": "suite"})
        server._platform = platform_builder_tokens(settings, http, MAPPING)
        assert (await introspect(suite, token(keys))).status_code == 503
        failed = await exchange(suite, token(keys))
        assert (failed.status_code, failed.json()["error"]) == (503, "temporarily_unavailable")


async def test_no_client_but_the_builder_server_may_present_the_token(
    suite: Harness, keys: AssistKeys
) -> None:
    other = OAuthClient(
        "another-server",
        "Another server",
        Channel.BUILDER,
        confidential=True,
        secret_digest=token_digest("other-secret"),
        audience=RESOURCE,
        resources=frozenset({RESOURCE, "papaia-studio-api"}),
    )
    enable(suite, keys, extra={"another-server": other})
    bearer = token(keys)
    foreign = basic("another-server", "other-secret")
    assert (await introspect(suite, bearer, foreign)).json() == {"active": False}
    assert (await exchange(suite, bearer, foreign)).json()["error"] == "invalid_grant"
    for headers in (dict(FORM), basic(secret="wrong"), basic("papaia-studio-cli", "")):
        assert (await introspect(suite, bearer, headers)).status_code == 401
        assert (await exchange(suite, bearer, headers)).status_code == 401
    # The builder server gets the control-plane API and nothing else for it.
    assert (await exchange(suite, bearer, audience=RESOURCE)).json()["error"] == "invalid_target"


async def test_the_token_opens_nothing_else(suite: Harness, keys: AssistKeys) -> None:
    """Console API, task routes and CLI routes stay closed to the very same token."""
    suite.gateway.task_source = TaskSourceSurface(
        TaskSourceAuth(
            issuer=ISSUER,
            audience="papaia-studio",
            callers=frozenset({"papaia-me", "papaia-work"}),
            keys=JwksSource(None, document=keys.idp_jwks()),
            claims=MAPPING,
        )
    )
    bearer = token(keys)
    headers = {"Authorization": f"Bearer {bearer}"}
    for surface in (suite.gateway.task_source, None):
        suite.gateway.task_source = surface
        for method, path in (
            ("GET", "/api/v1/apps"),
            ("GET", "/api/v1/me"),
            ("GET", "/api/v1/me/apps"),
            ("GET", "/api/v1/me/tasks"),
            ("GET", "/api/v1/me/tasks/summary"),
            ("GET", "/api/v1/apps/catalog"),
            ("POST", "/api/v1/apps"),
            ("PUT", "/api/v1/connectors/hr"),
            ("POST", "/api/v1/policies"),
        ):
            answer = await suite.client.request(method, path, headers=headers, json={})
            assert answer.status_code == 401, (method, path, answer.status_code)
    assert suite.control_plane.proxied == []
    assert suite.gateway.oauth is not None
    # The general introspection the API proxy uses never takes it.
    assert await suite.gateway.oauth.introspect(bearer, suite.gateway.clock()) is None
    # Nor does it work as a refresh token or a device code.
    for grant_type, field in (("refresh_token", "refresh_token"), (_DEVICE, "device_code")):
        refused = await suite.client.post(
            "/gw/v1/oauth/token",
            data={"grant_type": grant_type, field: bearer, "client_id": "papaia-studio-builder"},
            headers=FORM,
        )
        assert refused.status_code == 400
        assert "refresh_token" not in refused.json()


_DEVICE = "urn:ietf:params:oauth:grant-type:device_code"


@pytest.mark.postgres
async def test_internal_grants_in_postgres_stay_out_of_the_persons_list(
    postgres_dsn: str,
) -> None:
    dsn = _database(postgres_dsn, "gateway_grants")
    async with AsyncConnectionPool(dsn, min_size=1, open=False) as pool:
        await migrate(pool)
        store = PostgresOAuthStore(pool)
        harness = build_harness(FakeControlPlane())
        now = harness.gateway.clock()
        await harness.client.aclose()
        for grant_id, client_id in (("g1", "papaia-studio-cli"), ("platform-x", "papaia-work")):
            await store.put_grant(
                Grant(
                    id=grant_id,
                    tenant="default",
                    sub="u-anna",
                    client_id=client_id,
                    channel=Channel.BUILDER,
                    ceiling=DataClass.INTERNAL,
                    identity=Identity("u-anna", "default", "Anna", "de"),
                    created_at=now,
                    expires_at=now + timedelta(minutes=5),
                )
            )
        assert [g.id for g in await store.grants_of("default", "u-anna")] == ["g1"]
        assert await store.grant("platform-x") is not None
        # A revocation of the person ends both.
        assert await store.revoke_grants_of("default", "u-anna", now) == 2


# ------------------------------------------------- builder server, gateway, control plane


def _database(dsn: str, name: str) -> str:
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'.encode())
        conn.execute(f'CREATE DATABASE "{name}"'.encode())
    parts = urlsplit(dsn)
    return urlunsplit(parts._replace(path=f"/{name}"))


class _RealApi(FakeControlPlane):
    """The gateway's double for ``/internal/v1`` and the real control plane for ``/api/v1``."""

    api: httpx.AsyncClient

    def handler(self, request: httpx.Request) -> Any:
        if request.url.path.startswith("/api/v1/"):
            return self._forward(request)
        return super().handler(request)

    async def _forward(self, request: httpx.Request) -> httpx.Response:
        answer = await self.api.request(
            request.method,
            request.url.path,
            params=request.url.params,
            headers=request.headers,
            content=request.content,
        )
        return httpx.Response(answer.status_code, json=answer.json())


def _control_plane_settings(dsn: str, tmp: Path) -> ControlPlaneSettings:
    crypto = [SecretStr(base64.b64encode(bytes([n]) * 32).decode()) for n in range(10, 14)]
    return ControlPlaneSettings(
        _env_file=None,  # type: ignore[call-arg]
        database_url=SecretStr(dsn.replace("postgresql://", "postgresql+asyncpg://")),
        principal_issuer=PUBLIC_URL,
        principal_jwks_file=tmp / "jwks.json",
        internal_secret=SecretStr(INTERNAL_SECRET),
        trail_pseudonym_key=crypto[0],
        trail_mapping_key=crypto[1],
        attribute_signing_key=crypto[2],
        data_encryption_key=crypto[3],
        bundle_root=tmp / "bundles",
        git_root=tmp / "git",
        scheduler_enabled=False,
        run_migrations=False,
        # Nobody may build without evidence, so asking for the build right makes a task.
        default_preset="strict",
    )


@asynccontextmanager
async def _control_plane(
    dsn: str, harness: Harness, double: _RealApi, tmp: Path
) -> AsyncIterator[httpx.AsyncClient]:
    (tmp / "jwks.json").write_text(json.dumps(harness.gateway.keys.jwks()), encoding="utf-8")
    settings = _control_plane_settings(dsn, tmp)
    await asyncio.to_thread(upgrade_head, settings)
    context = build_context(settings)
    transport = httpx.ASGITransport(app=create_control_plane(context=context))
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://cp.internal") as client:
            double.api = client
            yield client
    finally:
        await context.db.dispose()


@pytest.mark.postgres
async def test_the_workplace_reaches_the_tools_through_all_three_parts(
    postgres_dsn: str, keys: AssistKeys, tmp_path: Path
) -> None:
    """Builder server, gateway and control plane as they are, in one process."""
    dsn = _database(postgres_dsn, "platform_builder")
    double = _RealApi()
    harness = build_harness(double)
    enable(harness, keys)
    await harness.gateway.state.poll_once()
    builder = create_builder(
        BuilderSettings.from_env(
            {
                "PAPAIA_STUDIO_PUBLIC_URL": PUBLIC_URL,
                "PAPAIA_STUDIO_BUILDER_CLIENT_SECRET": BUILDER_MCP_SECRET,
                "PAPAIA_STUDIO_BUILDER_HOST": "0.0.0.0",  # noqa: S104 - as in the container
            }
        ),
        # Its calls to the Studio URL reach the gateway, as over the add-on's network.
        harness.client,
    )
    async with _control_plane(dsn, harness, double, tmp_path) as control_plane:
        # Somebody asks for the right to build: a task for the administration.
        asking = Identity("u-ben", "default", "Ben Muster", "de")
        filed = await control_plane.post(
            "/internal/v1/build-requests",
            params={"tenant": "default"},
            json={},
            headers={
                "Authorization": f"Bearer {INTERNAL_SECRET}",
                "X-Papaia-Studio-Principal": harness.gateway.tokens.mint_principal_assertion(
                    asking.principal(harness.gateway.clock()),
                    display_name=asking.display_name,
                    qualification_claims=[],
                    channel="shell",
                ),
            },
        )
        assert filed.status_code == 202, filed.text

        async with (
            builder.router.lifespan_context(builder),
            httpx2.AsyncClient(
                transport=httpx2.ASGITransport(app=builder),
                headers={
                    "Authorization": f"Bearer {token(keys, 'u-ada', roles=['platform_admin'])}"
                },
            ) as client,
            streamable_http_client(
                "http://papaia-studio-builder-mcp:8090/mcp", http_client=client
            ) as streams,
            ClientSession(streams[0], streams[1]) as session,
        ):
            await session.initialize()
            listed = {tool.name for tool in (await session.list_tools()).tools}
            assert {"find_apps", "list_my_apps", "list_my_tasks"} <= listed

            async def call(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
                result = await session.call_tool(name, arguments)
                assert not result.is_error, result
                body: dict[str, Any] = json.loads(result.content[0].text)  # type: ignore[union-attr]
                return body

            found = await call("find_apps", {"purpose": "approve purchases"})
            assert found["format"] == "papaia.find/1" and found["items"] == []
            for which in ("favourites", "recent"):
                assert await call("list_my_apps", {"which": which}) == {"items": []}
            tasks = await call("list_my_tasks", {})
            assert tasks["count"] == 1
            assert tasks["items"][0]["title"] == "Baurecht für eine Person"
            assert set(tasks["items"][0]) == {"title", "time"}

            # Switched off meanwhile: the same token still reads, and builds no more.
            double.bundle["preset"]["builder_clients_enabled"] = False
            double.policy_version += 1
            await harness.gateway.state.poll_once()
            assert (await call("list_my_tasks", {}))["count"] == 1
            assert (await call("find_apps", {"purpose": "approve purchases"}))["items"] == []
            for name, arguments in (
                ("create_draft", {"template": "starter", "slug": "a-new-app"}),
                ("get_build_rules", {}),
            ):
                refused = await session.call_tool(name, arguments)
                assert refused.is_error
                text = refused.content[0].text  # type: ignore[union-attr]
                assert "in Ihrer Organisation ausgeschaltet" in text
    await harness.client.aclose()
    for closer in harness.gateway.closers:
        await closer()
