"""Test infrastructure: ephemeral PostgreSQL, signing keys and an HTTP client.

A PostgreSQL container is started once per session (skipped when Docker is
unavailable, unless ``PAPAIA_STUDIO_CP_TEST_DATABASE_URL`` points to a server).
Migrations run once into a template database; every test gets a fresh copy
(``CREATE DATABASE ... TEMPLATE``), so tests are isolated without truncation,
which the append-only trail table would refuse anyway.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import shutil
import subprocess
import sys
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.ext.asyncio import create_async_engine

from papaia_studio_control_plane.app import create_app
from papaia_studio_control_plane.context import AppContext, build_context
from papaia_studio_control_plane.migrations import upgrade_head
from papaia_studio_control_plane.settings import Settings

# ``--import-mode=importlib`` leaves this directory out; test modules share helpers.
sys.path.insert(0, str(Path(__file__).parent))

ISSUER = "https://gateway.test"
KID = "test-key"
INTERNAL_SECRET = "i" * 40
SCIM_TOKEN = "s" * 40
TEMPLATE_DB = "papaia_studio_template"
_IMAGE = "postgres:17-alpine"
#: The data lives as long as the test run, so nothing has to survive a crash. Every
#: test clones a database; not waiting for the disk saves about a tenth of the run.
_THROWAWAY = ("-c", "fsync=off", "-c", "synchronous_commit=off", "-c", "full_page_writes=off")


@dataclass(frozen=True)
class Server:
    """Admin DSN parts of the test PostgreSQL server."""

    host: str
    port: int
    user: str
    password: str
    #: Name of the throwaway container; ``None`` for an external server.
    container: str | None = None

    def dsn(self, database: str, driver: str = "postgresql") -> str:
        return f"{driver}://{self.user}:{self.password}@{self.host}:{self.port}/{database}"


def _docker() -> str | None:
    """Return the docker CLI path when a daemon answers.

    Docker is always invoked by absolute path with ``close_fds=False`` so that
    CPython uses ``posix_spawn``; a plain ``fork`` of this threaded process can
    crash on macOS before ``exec`` and leak the test container.
    """
    binary = shutil.which("docker")
    if binary is None:
        return None
    probe = subprocess.run(  # noqa: S603 - fixed arguments
        [binary, "info", "--format", "{{.ServerVersion}}"],
        capture_output=True,
        check=False,
        timeout=20,
        close_fds=False,
    )
    return binary if probe.returncode == 0 else None


async def admin_sql(server: Server, *statements: str) -> None:
    """Run statements on the ``postgres`` database outside a transaction."""
    engine = create_async_engine(
        server.dsn("postgres", "postgresql+asyncpg"), isolation_level="AUTOCOMMIT"
    )
    try:
        async with engine.connect() as conn:
            for statement in statements:
                await conn.execute(text(statement))
    finally:
        await engine.dispose()


async def _wait_ready(server: Server) -> None:
    deadline = time.monotonic() + 60
    while True:
        try:
            await admin_sql(server, "SELECT 1")
        except (OSError, OperationalError, DBAPIError):
            if time.monotonic() > deadline:
                raise
            await asyncio.sleep(0.5)
            continue
        return


async def _create_template(server: Server) -> None:
    await admin_sql(
        server, f'DROP DATABASE IF EXISTS "{TEMPLATE_DB}"', f'CREATE DATABASE "{TEMPLATE_DB}"'
    )


def _keys() -> list[str]:
    return [base64.b64encode(bytes([i]) * 32).decode() for i in range(10, 14)]


def make_settings(server: Server, database: str, tmp: Path, **overrides: Any) -> Settings:
    """Settings for one test database."""
    trail, mapping, attributes, data = _keys()
    values: dict[str, Any] = {
        "database_url": SecretStr(server.dsn(database, "postgresql+asyncpg")),
        "principal_issuer": ISSUER,
        "principal_jwks_file": tmp / "jwks.json",
        "internal_secret": SecretStr(INTERNAL_SECRET),
        "trail_pseudonym_key": SecretStr(trail),
        "trail_mapping_key": SecretStr(mapping),
        "attribute_signing_key": SecretStr(attributes),
        "data_encryption_key": SecretStr(data),
        "scim_tokens": SecretStr(f"acme={SCIM_TOKEN}"),
        "bundle_root": tmp / "bundles",
        "git_root": tmp / "git",
        "scheduler_enabled": False,
        "run_migrations": False,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)  # type: ignore[call-arg]


@pytest.fixture(scope="session")
def pg_server() -> Iterator[Server]:
    """A migrated PostgreSQL server (container or external)."""
    external = os.environ.get("PAPAIA_STUDIO_CP_TEST_DATABASE_URL")
    container: str | None = None
    docker = None
    if external:
        url = httpx.URL(external.replace("postgresql+asyncpg", "postgresql"))
        server = Server(url.host, url.port or 5432, url.username, url.password)
    else:
        docker = _docker()
        if docker is None:
            pytest.skip("Docker is not available and PAPAIA_STUDIO_CP_TEST_DATABASE_URL is not set")
        name = f"papaia-studio-cp-test-{uuid.uuid4().hex[:8]}"
        subprocess.run(  # noqa: S603 - fixed arguments
            [
                docker,
                "run",
                "-d",
                "--rm",
                "--name",
                name,
                "-e",
                "POSTGRES_PASSWORD=test",
                "-e",
                "POSTGRES_USER=test",
                "-p",
                "127.0.0.1::5432",
                _IMAGE,
                *_THROWAWAY,
            ],
            check=True,
            capture_output=True,
            timeout=300,
            close_fds=False,
        )
        container = name
        port_line = (
            subprocess.run(  # noqa: S603 - fixed arguments
                [docker, "port", name, "5432/tcp"],
                check=True,
                capture_output=True,
                text=True,
                timeout=30,
                close_fds=False,
            )
            .stdout.strip()
            .splitlines()[0]
        )
        server = Server("127.0.0.1", int(port_line.rsplit(":", 1)[1]), "test", "test", name)
    try:
        asyncio.run(_wait_ready(server))
        asyncio.run(_create_template(server))
        tmp = Path(os.environ.get("TMPDIR", "/tmp")) / f"tycp-{uuid.uuid4().hex[:6]}"  # noqa: S108
        tmp.mkdir(parents=True)
        (tmp / "jwks.json").write_text('{"keys": []}', encoding="utf-8")
        upgrade_head(make_settings(server, TEMPLATE_DB, tmp))
        shutil.rmtree(tmp, ignore_errors=True)
        yield server
    finally:
        if container is not None and docker is not None:
            subprocess.run(  # noqa: S603 - fixed arguments
                [docker, "rm", "-f", container],
                capture_output=True,
                check=False,
                timeout=60,
                close_fds=False,
            )


@pytest.fixture(scope="session")
def signing_key() -> ec.EllipticCurvePrivateKey:
    """Gateway signing key (ES256)."""
    return ec.generate_private_key(ec.SECP256R1())


@pytest.fixture
async def database(pg_server: Server) -> AsyncIterator[str]:
    """A fresh database cloned from the migrated template."""
    name = f"t_{uuid.uuid4().hex[:12]}"
    await admin_sql(pg_server, f'CREATE DATABASE "{name}" TEMPLATE "{TEMPLATE_DB}"')
    yield name
    await admin_sql(pg_server, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


@dataclass
class Clock:
    """Controllable clock."""

    #: Starts at wall time because assertions carry a real ``iat``; tests move it forward.
    now: datetime = field(default_factory=lambda: datetime.now(UTC).replace(microsecond=0))

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def settings(
    pg_server: Server,
    database: str,
    tmp_path: Path,
    signing_key: ec.EllipticCurvePrivateKey,
) -> Settings:
    jwk = json.loads(jwt.algorithms.ECAlgorithm.to_jwk(signing_key.public_key()))
    jwk.update({"kid": KID, "use": "sig", "alg": "ES256"})
    (tmp_path / "jwks.json").write_text(json.dumps({"keys": [jwk]}), encoding="utf-8")
    return make_settings(pg_server, database, tmp_path)


SettingsFor = Callable[..., Settings]


@pytest.fixture
def settings_for(settings: Settings, pg_server: Server, tmp_path: Path) -> SettingsFor:
    """Settings for another database of this test (a restored copy), with overrides.

    Builds on ``settings``, so the JWKS file and the test database exist.
    """

    def build(database: str, **overrides: Any) -> Settings:
        return make_settings(pg_server, database, tmp_path, **overrides)

    return build


@pytest.fixture
def copy_database(pg_server: Server) -> Callable[[AppContext], Awaitable[str]]:
    """Copy the context's database as a backup would hold it; returns the copy's name.

    Closes the context's pool first (``CREATE DATABASE ... TEMPLATE`` needs a
    source without connections); the context reconnects on its next use.
    """

    async def copy(context: AppContext) -> str:
        await context.db.dispose()
        name = f"b_{uuid.uuid4().hex[:12]}"
        source = context.settings.database_url.get_secret_value().rsplit("/", 1)[1]
        await admin_sql(pg_server, f'CREATE DATABASE "{name}" TEMPLATE "{source}"')
        return name

    return copy


@pytest.fixture
async def ctx(settings: Settings, clock: Clock) -> AsyncIterator[AppContext]:
    context = build_context(settings)
    context.clock = clock
    yield context
    await context.db.dispose()


TokenFactory = Callable[..., str]


@pytest.fixture
def token(signing_key: ec.EllipticCurvePrivateKey) -> TokenFactory:
    """Sign a principal assertion like the gateway does."""

    def make(
        sub: str,
        *,
        tenant: str = "acme",
        groups: tuple[str, ...] = (),
        roles: tuple[str, ...] = (),
        qual: str | None = None,
        person: str | None = None,
        ttl: int = 240,
        **extra: Any,
    ) -> str:
        # Issued a minute ago so that claim evidence (achieved at ``iat``) is
        # already valid at the test clock, which starts at wall time.
        now = int(time.time()) - 60
        claims: dict[str, Any] = {
            "iss": ISSUER,
            "aud": "control-plane",
            "sub": sub,
            "iat": now,
            "exp": now + ttl,
            "ty_tenant": tenant,
            "ty_groups": list(groups),
            "ty_roles": list(roles),
            # A fresh interactive sign-in: step-up routes are reachable. Tests
            # of the step-up rule pass an older ``auth_time`` explicitly.
            "auth_time": now + 60,
            **extra,
        }
        if qual is not None:
            claims["ty_qual"] = qual
        if person is not None:
            claims["ty_person"] = person
        return jwt.encode(
            claims,
            signing_key,
            algorithm="ES256",
            headers={"kid": KID, "typ": "ty-principal+jwt"},
        )

    return make


class Api:
    """HTTP client that signs requests as a given principal."""

    def __init__(self, client: httpx.AsyncClient, token: TokenFactory) -> None:
        self.client = client
        self._token = token

    def as_(self, sub: str, **claims: Any) -> dict[str, str]:
        return {"X-Papaia-Studio-Principal": self._token(sub, **claims)}

    async def request(
        self,
        method: str,
        path: str,
        sub: str | None = None,
        *,
        claims: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        **kwargs: Any,
    ) -> httpx.Response:
        merged = dict(headers or {})
        if sub is not None:
            merged.update(self.as_(sub, **(claims or {})))
        return await self.client.request(method, path, headers=merged, **kwargs)

    async def create_catalog_entry(
        self, path: str, sub: str, claims: dict[str, Any], body: Any
    ) -> httpx.Response:
        """Create a connector, data source or model alias with four eyes (ADR-0035).

        The creation waits (202) until a second person approves; the helper
        then repeats the request, which applies directly because nothing
        changes, and returns that response (200 with the entry).
        """
        proposed = await self.request("PUT", path, sub, claims=claims, json=body)
        if proposed.status_code != 202:  # noqa: PLR2004 - HTTP status
            return proposed
        change_id = proposed.json()["pending_change_id"]
        approved = await self.request(
            "POST",
            f"/api/v1/config-changes/{change_id}:approve",
            "u-approver",
            claims={"roles": ("platform_admin",)},
        )
        assert approved.status_code == 200, approved.text  # noqa: PLR2004
        return await self.request("PUT", path, sub, claims=claims, json=body)

    async def pin_tools(
        self, connector: str, sub: str, claims: dict[str, Any], tools: list[dict[str, Any]]
    ) -> httpx.Response:
        """Pin tools and let a data owner confirm their protection (RT-04).

        A new tool starts at the strictest protection; the requested class,
        access and groups wait for a data owner other than the administrator.
        Returns the tool list as it is in force afterwards.
        """
        path = f"/api/v1/connectors/{connector}/tools"
        pinned = await self.request("PUT", path, sub, claims=claims, json={"tools": tools})
        if pinned.status_code != 200:  # noqa: PLR2004 - HTTP status
            return pinned
        for tool in pinned.json():
            if tool.get("pending_change") is None:
                continue
            approved = await self.request(
                "POST",
                f"{path}/{tool['name']}:approve-change",
                "u-tool-owner",
                claims={"roles": ("data_owner",)},
            )
            assert approved.status_code == 200, approved.text  # noqa: PLR2004
        return await self.request("PUT", path, sub, claims=claims, json={"tools": tools})


@pytest.fixture
async def api(ctx: AppContext, token: TokenFactory) -> AsyncIterator[Api]:
    app = create_app(context=ctx)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://cp.test") as client:
        yield Api(client, token)


TEAM = "controlling"

REVIEWER = {"roles": ("team_reviewer",), "qual": "Q4"}


def manifest_yaml(
    slug: str, *, reach: str = "team", permissions: list[dict[str, Any]] | None = None
) -> str:
    """A small app manifest (team reach reading the internal ``open-orders`` view)."""
    import yaml  # noqa: PLC0415

    manifest = {
        "apiVersion": "papaia-studio/v1",
        "kind": "App",
        "metadata": {"slug": slug, "name": slug.title(), "team": TEAM, "purpose": "KPIs"},
        "spec": {
            "runtime": "static",
            "entry": "index.html",
            "visibility": {"reach": reach, "groups": [TEAM]}
            if reach == "team"
            else {"reach": reach},
            "permissions": (
                permissions
                if permissions is not None
                else [{"kind": "view", "view": "open-orders"}]
            ),
        },
    }
    return yaml.safe_dump(manifest, sort_keys=False)


def b64(text: str) -> str:
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


class Flow:
    """Common multi-step flows against the API."""

    AUTHOR = "u-alice"
    DEPUTY = "u-bob"
    REVIEWER = "u-carol"
    ADMIN = "u-admin"

    def __init__(self, api: Api) -> None:
        self.api = api

    def author_claims(self, sub: str | None = None, **extra: Any) -> dict[str, Any]:
        claims: dict[str, Any] = {
            "groups": (TEAM,),
            "qual": "Q3",
            "person": f"p-{sub or self.AUTHOR}",
        }
        claims.update(extra)
        return claims

    async def touch(self, sub: str, **claims: Any) -> None:
        response = await self.api.request("GET", "/api/v1/me", sub, claims=claims)
        assert response.status_code == 200, response.text

    async def register_view(self) -> None:
        admin = {"roles": ("connector_admin",)}
        await self.touch(self.ADMIN, **admin)
        source = await self.api.create_catalog_entry(
            "/api/v1/data-sources/erp",
            self.ADMIN,
            admin,
            {"name": "erp", "kind": "postgres", "dsn_ref": "env:PAPAIA_STUDIO_SECRET_ERP_DSN"},
        )
        assert source.status_code == 200, source.text
        response = await self.api.create_catalog_entry(
            "/api/v1/views/open-orders",
            self.ADMIN,
            admin,
            {
                "name": "open-orders",
                "source": "erp",
                "query": "SELECT id, amount FROM orders WHERE status = 'open'",
                "columns": ["id", "amount"],
                "data_class": "internal",
                "owner": self.ADMIN,
                "purpose": "Open orders for KPI boards",
            },
        )
        assert response.status_code == 200, response.text

    async def create_app(self, slug: str = "kpi-board", sub: str | None = None) -> dict[str, Any]:
        sub = sub or self.AUTHOR
        response = await self.api.request(
            "POST",
            "/api/v1/apps",
            sub,
            claims=self.author_claims(sub),
            json={"slug": slug, "name": "KPI board", "team": TEAM},
        )
        assert response.status_code == 201, response.text
        return dict(response.json())

    async def head(self, app_id: str, sub: str | None = None) -> str:
        sub = sub or self.AUTHOR
        response = await self.api.request(
            "GET", f"/api/v1/apps/{app_id}/drafts", sub, claims=self.author_claims(sub)
        )
        assert response.status_code == 200, response.text
        return str(next(d for d in response.json() if d["name"] == "main")["head_sha"])

    async def commit(
        self, app_id: str, files: dict[str, str], *, sub: str | None = None, message: str = "change"
    ) -> str:
        sub = sub or self.AUTHOR
        response = await self.api.request(
            "POST",
            f"/api/v1/apps/{app_id}/commits",
            sub,
            claims=self.author_claims(sub),
            json={
                "parent": await self.head(app_id, sub),
                "message": message,
                "changes": [{"path": p, "content_base64": b64(c)} for p, c in files.items()],
            },
        )
        assert response.status_code == 201, response.text
        return str(response.json()["sha"])

    async def set_owners(self, app_id: str) -> None:
        await self.touch(self.DEPUTY, **self.author_claims(self.DEPUTY))
        response = await self.api.request(
            "PUT",
            f"/api/v1/apps/{app_id}/owners",
            self.AUTHOR,
            claims=self.author_claims(),
            json={"accountable": self.AUTHOR, "deputy": self.DEPUTY},
        )
        assert response.status_code == 200, response.text

    async def request_release(self, app_id: str, sub: str | None = None) -> httpx.Response:
        sub = sub or self.AUTHOR
        return await self.api.request(
            "POST", f"/api/v1/apps/{app_id}/releases", sub, claims=self.author_claims(sub), json={}
        )

    async def shared_app_in_review(self, slug: str = "kpi-board") -> tuple[str, dict[str, Any]]:
        """App with owners and a pending team-reach release; returns (app id, release)."""
        await self.register_view()
        app = await self.create_app(slug)
        await self.set_owners(app["id"])
        await self.commit(app["id"], {"papaia-studio.yaml": manifest_yaml(slug)})
        response = await self.request_release(app["id"])
        assert response.status_code == 201, response.text
        release = dict(response.json())
        assert release["status"] == "pending_review", release
        return str(app["id"]), release

    async def review_of(
        self, release_id: str, sub: str = REVIEWER, **claims: Any
    ) -> dict[str, Any]:
        response = await self.api.request("GET", "/api/v1/reviews", sub, claims=claims or REVIEWER)
        assert response.status_code == 200, response.text
        items = [r for r in response.json()["items"] if r["release_id"] == release_id]
        assert items, response.json()
        return dict(items[0])


@pytest.fixture
def flow(api: Api) -> Flow:
    return Flow(api)


@pytest.fixture
def flow_for(token: TokenFactory) -> Callable[[httpx.AsyncClient], Flow]:
    """A flow on another client (an app built from its own context)."""
    return lambda client: Flow(Api(client, token))
