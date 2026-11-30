"""Subject requests against a store the gateway really created (cross-service contract).

``test_subjects_and_catalog`` creates its own simplified store table and runs
as the database superuser. Here the gateway's own store code creates the
schema (system columns ``_label`` and ``_readers`` included) and writes the
rows as the gateway's login role, and the control plane searches and erases
as a separate login role that holds only the grants the gateway gives the
erasure role. That is the layout of every shipped deployment (the initdb
scripts create two roles).

The gateway is another workspace member; the test is skipped in a
control-plane-only environment, like ``test_consumer_contracts``.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Iterator
from typing import Any

import httpx
import psycopg
import pytest
import yaml
from pydantic import SecretStr

from papaia_studio_control_plane.app import create_app
from papaia_studio_control_plane.context import build_context
from papaia_studio_control_plane.services.subjects import store_schema_name
from papaia_studio_control_plane.settings import Settings

gateway_store = pytest.importorskip("papaia_studio_gateway.store")
gateway_db = pytest.importorskip("papaia_studio_gateway.db")
gateway_ifc = pytest.importorskip("papaia_studio_gateway.ifc")

from papaia_studio_core.classes import DataClass  # noqa: E402
from papaia_studio_core.manifest import manifest_from_mapping  # noqa: E402

PRIVACY = {"roles": ("privacy_coordinator",)}
STORE_MANIFEST = """\
apiVersion: papaia-studio/v1
kind: App
metadata:
  {slug: contacts, name: Contacts, team: controlling, purpose: Contact list, retention_days: 365}
spec:
  runtime: static
  entry: index.html
  visibility: {reach: private}
  permissions:
    - {kind: store, tables: [people]}
  store:
    tables:
      - name: people
        class: personal
        columns:
          - {name: email, type: text, personal: true}
          - {name: note, type: text}
"""


class Roles:
    """Two login roles of one test database, like the shipped initdb scripts."""

    def __init__(self, admin_dsn: str, server: str, database: str) -> None:
        suffix = uuid.uuid4().hex[:8]
        self.gateway, self.control_plane = f"gw_{suffix}", f"cp_{suffix}"
        self.password = "pw-" + suffix
        self.admin_dsn, self.server, self.database = admin_dsn, server, database

    def dsn(self, role: str, driver: str = "postgresql") -> str:
        return f"{driver}://{role}:{self.password}@{self.server}/{self.database}"


@pytest.fixture
def roles(pg_server: Any, database: str) -> Iterator[Roles]:
    admin = pg_server.dsn(database)
    created = Roles(admin, f"{pg_server.host}:{pg_server.port}", database)
    gw, cp = created.gateway, created.control_plane
    with psycopg.connect(admin, autocommit=True) as conn:
        conn.execute(f"CREATE ROLE {gw} LOGIN PASSWORD '{created.password}'")
        conn.execute(f"CREATE ROLE {cp} LOGIN PASSWORD '{created.password}'")
        conn.execute(f'GRANT CONNECT, CREATE ON DATABASE "{database}" TO {gw}')
        conn.execute(f'GRANT CONNECT ON DATABASE "{database}" TO {cp}')
        # The control plane owns its own tables in a real deployment; here the
        # migrated template belongs to the superuser, so lend them to the role.
        conn.execute(f"GRANT USAGE ON SCHEMA public TO {cp}")
        conn.execute(f"GRANT ALL ON ALL TABLES IN SCHEMA public TO {cp}")
        conn.execute(f"GRANT ALL ON ALL SEQUENCES IN SCHEMA public TO {cp}")
    yield created
    with psycopg.connect(admin, autocommit=True) as conn:
        for schema in conn.execute(
            "SELECT nspname FROM pg_namespace WHERE nspname LIKE 'app\\_%' OR nspname = 'gateway'"
        ).fetchall():
            conn.execute(f'DROP SCHEMA IF EXISTS "{schema[0]}" CASCADE')
        conn.execute(f"REASSIGN OWNED BY {gw}, {cp} TO CURRENT_USER")
        conn.execute(f"DROP OWNED BY {gw}, {cp}")
        conn.execute(f'REVOKE ALL ON DATABASE "{database}" FROM {gw}, {cp}')
        conn.execute(f"DROP ROLE {gw}")
        conn.execute(f"DROP ROLE {cp}")


@pytest.fixture
async def privacy_api(
    settings: Settings, roles: Roles, clock: Any, token: Any
) -> AsyncIterator[Any]:
    """The control plane connected as its own login role (the store's erasure role)."""
    own = settings.model_copy(
        update={"database_url": SecretStr(roles.dsn(roles.control_plane, "postgresql+asyncpg"))}
    )
    context = build_context(own)
    context.clock = clock
    transport = httpx.ASGITransport(app=create_app(context=context))
    async with httpx.AsyncClient(transport=transport, base_url="http://cp.test") as client:

        async def call(method: str, path: str, sub: str, **kwargs: Any) -> httpx.Response:
            headers = {"X-Papaia-Studio-Principal": token(sub, **PRIVACY)}
            return await client.request(method, path, headers=headers, **kwargs)

        yield call
    await context.db.dispose()


async def _approve_all(flow: Any, release: dict[str, Any]) -> None:
    """Approve every required role with a distinct, qualified person."""
    if release["status"] != "pending_review":
        return
    for index, role in enumerate(release["risk"]["required_approver_roles"]):
        sub = f"u-approver-{index}"
        claims = {"roles": (role,), "qual": "Q4", "person": f"p-approver-{index}"}
        await flow.touch(sub, **claims)
        review = await flow.review_of(release["id"], sub, **claims)
        response = await flow.api.request(
            "POST",
            f"/api/v1/reviews/{review['id']}:approve",
            sub,
            claims=claims,
            json={"role": role},
        )
        assert response.status_code == 200, response.text


async def _gateway_store(roles: Roles, app_id: str, release_id: str) -> tuple[Any, Any]:
    pool = await gateway_db.create_pool(roles.dsn(roles.gateway), max_size=2)
    await gateway_db.migrate(pool)
    store = gateway_store.AppStore(pool, erasure_role=roles.control_plane)
    manifest = manifest_from_mapping(yaml.safe_load(STORE_MANIFEST))
    await store.ensure_release(
        tenant="acme", app_id=app_id, release_id=release_id, manifest=manifest
    )
    return pool, manifest.spec.store.tables[0]


def _rows(roles: Roles, schema: str) -> list[tuple[str, str, str]]:
    with psycopg.connect(roles.dsn(roles.gateway), autocommit=True) as conn:
        return [
            (str(i), str(e), str(lbl))
            for i, e, lbl in conn.execute(
                f'SELECT id::text, email, _label FROM "{schema}".people ORDER BY email'  # noqa: S608 - fixed schema name
            ).fetchall()
        ]


async def test_search_and_erasure_work_on_the_gateway_store_with_the_erasure_role(
    flow: Any, roles: Roles, privacy_api: Any
) -> None:
    app = await flow.create_app("contacts")
    await flow.commit(app["id"], {"papaia-studio.yaml": STORE_MANIFEST})
    released = await flow.request_release(app["id"])
    assert released.status_code == 201, released.text
    release = released.json()
    await _approve_all(flow, release)

    # Both services name the app's schema the same way.
    schema = store_schema_name(uuid.UUID(app["id"]))
    assert gateway_store.schema_name(app["id"]) == schema

    pool, table = await _gateway_store(roles, app["id"], release["id"])
    store = gateway_store.AppStore(pool, erasure_role=roles.control_plane)
    try:
        ids = await store.insert(
            tenant="acme",
            app_id=app["id"],
            table=table,
            rows=[
                {"email": "jane@example.test", "note": "a"},
                {"email": "max@example.test", "note": "b"},
            ],
            created_by="u-writer",
            label=gateway_ifc.Label.of_source(DataClass.CONFIDENTIAL),
            owner_sub="u-writer-sub",
        )
    finally:
        await pool.close()
    jane = ids[0]
    assert [r[2] for r in _rows(roles, schema)] == ["confidential", "confidential"]

    found = await privacy_api(
        "POST",
        "/api/v1/subjects/search",
        "u-priv1",
        json={"reference": "DSR-2026-010", "identifiers": ["jane@example.test"]},
    )
    assert found.status_code == 201, found.text
    request = found.json()
    [result] = request["results"]
    assert result["row_keys"] == [jane]
    # The stored row label (higher than the table class) is what the coordinators see.
    assert result["data_class"] == "confidential", result

    # An Art. 15 copy of the same rows: the stored label is reported, the
    # platform columns are not part of the copy.
    access = await privacy_api(
        "POST",
        "/api/v1/subjects/search",
        "u-priv1",
        json={"reference": "DSR-2026-011", "identifiers": ["max@example.test"]},
    )
    assert access.status_code == 201, access.text
    approved_export = await privacy_api(
        "POST", f"/api/v1/subjects/requests/{access.json()['id']}:approve", "u-priv2"
    )
    assert approved_export.status_code == 200, approved_export.text
    exported = await privacy_api(
        "GET", f"/api/v1/subjects/requests/{access.json()['id']}/export", "u-priv1"
    )
    assert exported.status_code == 200, exported.text
    [copy] = exported.json()
    assert copy["data_class"] == "confidential"
    [row] = copy["rows"]
    assert row["email"] == "max@example.test" and row["note"] == "b"
    assert not {"_label", "_readers", "_tenant", "_created_by"} & set(row), row

    erase = await privacy_api(
        "POST", "/api/v1/subjects/erase", "u-priv1", json={"request_id": request["id"]}
    )
    assert erase.status_code == 200, erase.text
    approved = await privacy_api(
        "POST", f"/api/v1/subjects/requests/{request['id']}:approve-erasure", "u-priv2"
    )
    assert approved.status_code == 200, approved.text
    assert [r[1] for r in _rows(roles, schema)] == ["max@example.test"]

    # A restore from backup brings the row back; the journal removes it again.
    with psycopg.connect(roles.admin_dsn, autocommit=True) as conn:
        conn.execute(
            f'INSERT INTO "{schema}".people '  # noqa: S608 - fixed schema name
            "(id, _tenant, _created_by, _label, _readers, email, note) "
            "VALUES (%s, 'acme', 'u-writer', 'confidential', '[]', 'jane@example.test', 'a')",
            (jane,),
        )
    reapplied = await privacy_api("POST", "/api/v1/subjects/journal:reapply", "u-priv1")
    assert reapplied.status_code == 200, reapplied.text
    assert reapplied.json() == {"rows_deleted": 1}
    assert [r[1] for r in _rows(roles, schema)] == ["max@example.test"]

    # The erasure role reads and deletes; it can never write app data.
    with psycopg.connect(roles.dsn(roles.control_plane), autocommit=True) as conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(
                f'INSERT INTO "{schema}".people (_tenant, email) VALUES (%s, %s)',  # noqa: S608 - fixed schema name
                ("acme", "x@example.test"),
            )
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(f"UPDATE \"{schema}\".people SET note = 'changed'")  # noqa: S608 - fixed schema name
