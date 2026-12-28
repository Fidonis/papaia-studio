"""Data source kinds and view rules of release 0.2 (M7, S5, C3, C9; ADR-0039).

The control plane refuses at submit time what the gateway would only refuse at
call time: an MS SQL connection string that disables certificate checks, a
file path outside the operator's mount, view SQL that writes or executes, and
a view that would run with the platform's own rights above the preset cap.
"""

from __future__ import annotations

from typing import Any

import pytest

from papaia_studio_control_plane.errors import ProblemError
from papaia_studio_control_plane.services import catalog_rules, sql_guard

CADMIN = {"roles": ("connector_admin",)}
INTERNAL = {"Authorization": "Bearer " + "i" * 40}
MSSQL = "mssql://reporting@sql.example.test:1433/erp?encrypt=on&trust_server_certificate=false"


async def _source(api: Any, body: dict[str, Any]) -> Any:
    return await api.create_catalog_entry(
        f"/api/v1/data-sources/{body['name']}", "u-cadm", CADMIN, body
    )


async def _view(api: Any, body: dict[str, Any]) -> Any:
    base = {"columns": ["n"], "data_class": "internal", "owner": "u-own", "purpose": "Tests"}
    return await api.create_catalog_entry(
        f"/api/v1/views/{body['name']}", "u-cadm", CADMIN, {**base, **body}
    )


@pytest.mark.parametrize(
    "dsn",
    [
        "mssql://reporting:secret@sql.example.test:1433/erp?encrypt=strict",
        # TDS 8.0: valid for SQL Server, but the gateway's driver cannot open it (ADR-0051).
        "mssql://reporting@sql.example.test:1433/erp?encrypt=strict",
        "mssql://reporting@sql.example.test:1433/erp?encrypt=on",
        "mssql://reporting@sql.example.test:1433/erp?encrypt=strict&trust_server_certificate=true",
        "mssql://reporting@sql.example.test/erp?encrypt=strict",
        "mssql://sql.example.test:1433/erp?encrypt=strict",
        "mssql://reporting@sql.example.test:1433/?encrypt=strict",
        "postgres://reporting@sql.example.test:1433/erp?encrypt=strict",
        "mssql://reporting@sql.example.test:1433/erp?encrypt=strict&driver=x",
        "mssql://reporting@sql.example.test:1433/erp?encrypt=strict#frag",
        "mssql://reporting@sql.example.test:99999/erp?encrypt=strict",
    ],
)
async def test_mssql_dsn_must_keep_certificate_checks(api: Any, dsn: str) -> None:
    body = {
        "name": "erp",
        "kind": "mssql",
        "dsn": dsn,
        "credential_ref": "env:PAPAIA_STUDIO_SECRET_ERP",
    }
    refused = await _source(api, body)
    assert refused.status_code == 422, refused.text
    assert refused.json()["code"] == "data_source_dsn_invalid"


async def test_mssql_source_and_view_reach_the_gateway(api: Any) -> None:
    source = {
        "name": "erp",
        "kind": "mssql",
        "dsn": MSSQL,
        "credential_ref": "env:PAPAIA_STUDIO_SECRET_ERP",
    }
    created = await _source(api, source)
    assert created.status_code == 200, created.text
    assert created.json()["options"] == {"dsn": MSSQL}
    forbidden = await _view(
        api, {"name": "v", "source": "erp", "query": "SELECT n FROM t; EXEC xp_cmdshell 'x'"}
    )
    assert forbidden.status_code == 422
    assert forbidden.json()["code"] == "view_sql_forbidden_construct"
    waits = await _view(api, {"name": "v", "source": "erp", "query": "SELECT 1 AS n WAITFOR"})
    assert waits.json()["construct"] == "WAITFOR"
    ok = await _view(api, {"name": "v", "source": "erp", "query": "SELECT TOP 10 n FROM t"})
    assert ok.status_code == 200, ok.text
    assert ok.json()["identity_mode"] == "service"
    bundle = (
        await api.client.get(
            "/internal/v1/policy-bundle", params={"tenant": "acme"}, headers=INTERNAL
        )
    ).json()
    assert bundle["data_sources"][0]["dsn_ref"] == MSSQL
    assert bundle["views"][0]["identity_mode"] == "service"
    controlplane = pytest.importorskip("papaia_studio_gateway.controlplane")
    controlplane.PolicyBundle.model_validate(bundle)


async def test_every_kind_validates_and_matches_the_gateway_model(api: Any) -> None:
    sources: list[dict[str, Any]] = [
        {
            "name": "rls",
            "kind": "postgres",
            "dsn_ref": "env:PAPAIA_STUDIO_SECRET_RLS",
            "identity": "user_context",
            "user_context": {"user_claim": "email"},
        },
        {
            "name": "files",
            "kind": "file",
            "path": "exports/datev.csv",
            "format": "datev_extf",
            "encoding": "cp1252",
            "delimiter": ";",
            "decimal": ",",
        },
        {
            "name": "bi",
            "kind": "powerbi",
            "dataset_id": "abc-123",
            "identity": "user_token",
            "token_exchange": {
                "kind": "entra_obo",
                "token_endpoint": "https://login.example.test/token",
                "client_id": "studio",
                "client_secret_ref": "env:PAPAIA_STUDIO_OIDC_CLIENT_SECRET",
            },
        },
        {
            "name": "odata",
            "kind": "rest",
            "base_url": "https://erp.example.test/odata",
            "dialect": "odata",
            "odata_version": "2",
        },
    ]
    for body in sources:
        response = await _source(api, body)
        assert response.status_code == 200, (body["name"], response.text)
    views: list[dict[str, Any]] = [
        {
            "name": "secret-stats",
            "source": "rls",
            "query": "SELECT 1 AS n",
            "data_class": "special",
        },
        {
            "name": "bookings",
            "source": "files",
            "columns": ["konto", "betrag"],
            "file_view": {
                "columns": ["konto", "betrag"],
                "filters": [{"column": "konto", "param": "konto"}],
                "group_by": ["konto"],
                "aggregates": [{"column": "betrag", "fn": "sum"}],
            },
            "params": {"konto": {"type": "string"}},
            "stale_after_hours": 24,
        },
        {"name": "sales", "source": "bi", "query": "EVALUATE Sales", "data_class": "personal"},
        {"name": "orders", "source": "odata", "query": "Orders"},
    ]
    for body in views:
        response = await _view(api, body)
        assert response.status_code == 200, (body["name"], response.text)
    listed = await api.request("GET", "/api/v1/views", "u-cadm", claims=CADMIN)
    modes = {v["name"]: v["identity_mode"] for v in listed.json()}
    assert modes == {
        "secret-stats": "user_context",
        "bookings": "service",
        "sales": "user_token",
        "orders": "service",
    }
    # An author without a role chooses by name, purpose and class, and learns no subject id.
    author = await api.request("GET", "/api/v1/views", "u-author", claims={"qual": "Q0"})
    assert {(v["name"], v["owner_sub"]) for v in author.json()} == {(name, "") for name in modes}
    bundle = (
        await api.client.get(
            "/internal/v1/policy-bundle", params={"tenant": "acme"}, headers=INTERNAL
        )
    ).json()
    files = next(s for s in bundle["data_sources"] if s["id"] == "files")
    assert files["path"] == "exports/datev.csv" and files["encoding"] == "cp1252"
    bookings = next(v for v in bundle["views"] if v["name"] == "bookings")
    assert bookings["file_view"]["aggregates"] == [{"column": "betrag", "fn": "sum"}]
    controlplane = pytest.importorskip("papaia_studio_gateway.controlplane")
    controlplane.PolicyBundle.model_validate(bundle)


@pytest.mark.parametrize(
    ("body", "code"),
    [
        ({"kind": "postgres"}, "dsn_ref_required"),
        (
            {"kind": "mssql", "credential_ref": "env:PAPAIA_STUDIO_SECRET_X"},
            "data_source_dsn_invalid",
        ),
        ({"kind": "mssql", "dsn": MSSQL}, "credential_ref_required"),
        (
            {"kind": "postgres", "dsn_ref": "env:PAPAIA_STUDIO_SECRET_X", "dsn": MSSQL},
            "data_source_dsn_invalid",
        ),
        ({"kind": "rest"}, "base_url_required"),
        (
            {"kind": "postgres", "dsn_ref": "env:PAPAIA_STUDIO_SECRET_X", "dialect": "odata"},
            "dialect_not_supported",
        ),
        ({"kind": "file"}, "file_path_invalid"),
        ({"kind": "file", "path": "/etc/passwd"}, "file_path_invalid"),
        ({"kind": "file", "path": "../outside.csv"}, "file_path_invalid"),
        ({"kind": "file", "path": "C:/data.csv"}, "file_path_invalid"),
        ({"kind": "file", "path": ".hidden/data.csv"}, "file_path_invalid"),
        (
            {"kind": "rest", "base_url": "https://x.example.test", "path": "a.csv"},
            "file_path_invalid",
        ),
        ({"kind": "powerbi", "identity": "user_token"}, "dataset_id_required"),
        ({"kind": "powerbi", "dataset_id": "abc"}, "identity_not_supported"),
        ({"kind": "file", "path": "a.csv", "identity": "user_token"}, "identity_not_supported"),
        (
            {
                "kind": "postgres",
                "dsn_ref": "env:PAPAIA_STUDIO_SECRET_X",
                "identity": "user_context",
            },
            "user_context_required",
        ),
        (
            {"kind": "postgres", "dsn_ref": "env:PAPAIA_STUDIO_SECRET_X", "user_context": {}},
            "user_context_not_used",
        ),
        (
            {"kind": "rest", "base_url": "https://x.example.test", "identity": "user_token"},
            "token_exchange_required",
        ),
        (
            {
                "kind": "rest",
                "base_url": "https://x.example.test",
                "token_exchange": {
                    "kind": "rfc8693",
                    "token_endpoint": "https://idp.example.test/t",
                    "client_id": "c",
                    "client_secret_ref": "env:PAPAIA_STUDIO_SECRET_C",
                },
            },
            "token_exchange_not_used",
        ),
    ],
)
async def test_kind_specific_rules(api: Any, body: dict[str, Any], code: str) -> None:
    refused = await api.request(
        "PUT",
        "/api/v1/data-sources/src",
        "u-cadm",
        claims=CADMIN,
        json={"name": "src", **body},
    )
    assert refused.status_code == 422, refused.text
    assert refused.json()["code"] == code


async def test_service_views_are_capped_and_file_views_checked(api: Any) -> None:
    await _source(api, {"name": "erp", "kind": "postgres", "dsn_ref": "env:PAPAIA_STUDIO_SECRET_E"})
    await _source(api, {"name": "files", "kind": "file", "path": "a.csv"})
    capped = await _view(
        api, {"name": "v", "source": "erp", "query": "SELECT 1 AS n", "data_class": "special"}
    )
    assert capped.status_code == 422
    assert capped.json()["code"] == "view_class_exceeds_service_max"
    writes = await _view(api, {"name": "v", "source": "erp", "query": "DELETE FROM t"})
    assert writes.json()["code"] == "view_sql_forbidden_construct"
    no_file_view = await _view(api, {"name": "f", "source": "files", "query": "x"})
    assert no_file_view.json()["code"] == "file_view_required"
    unknown_column = await _view(
        api,
        {
            "name": "f",
            "source": "files",
            "file_view": {"columns": ["a"], "group_by": ["b"]},
        },
    )
    assert unknown_column.json()["code"] == "file_view_invalid"
    undeclared = await _view(
        api,
        {
            "name": "f",
            "source": "files",
            "file_view": {"columns": ["a"], "filters": [{"column": "a", "param": "p"}]},
        },
    )
    assert undeclared.json()["code"] == "file_view_invalid"
    misplaced = await _view(api, {"name": "g", "source": "erp", "file_view": {"columns": ["a"]}})
    assert misplaced.json()["code"] == "file_view_not_supported"
    neither = await _view(api, {"name": "h", "source": "erp"})
    assert neither.status_code == 422
    both = await _view(
        api, {"name": "h", "source": "files", "query": "x", "file_view": {"columns": ["a"]}}
    )
    assert both.status_code == 422


@pytest.mark.parametrize(
    "statement",
    [
        "SELECT 1; SELECT 2",
        "select * into t2 from t",
        "WITH x AS (SELECT 1) SELECT * FROM x",
        "SELECT pg_sleep(1)",
        "SELECT * FROM t /* unterminated",
        "SELECT 'a;b' AS n",
        "SELECT [a;b] FROM t",
        "SELECT $$;$$ AS n",
        "EXEC sp_who",
        "",
        "SELECT a::text, :param FROM t -- trailing; comment",
        "SELECT 'unterminated",
        "SEL/**/ECT 1",
        "SELECT dblink('x')",
        "SELECT lo_import('/etc/passwd')",
        'SELECT "pg_sleep"(5)',
        "SELECT pg_catalog.set_config('papaia_studio.user', 'ceo', true)",
        "SELECT [xp_cmdshell]('dir')",
        'SELECT U&"\\0070g_sleep"(1)',
    ],
)
@pytest.mark.parametrize("dialect", ["postgres", "mssql"])
def test_guard_matches_the_gateway(statement: str, dialect: str) -> None:
    """The control plane's copy decides exactly like the gateway's guard."""
    gateway = pytest.importorskip("papaia_studio_gateway.sql.guard")

    def outcome(module: Any) -> str:
        try:
            module.check(statement, dialect)
        except module.SqlGuardError as exc:
            construct: str = exc.construct
            return construct
        return "ok"

    assert outcome(sql_guard) == outcome(gateway)


def test_guard_refuses_unknown_dialects() -> None:
    with pytest.raises(sql_guard.SqlGuardError):
        sql_guard.check("SELECT 1", "oracle")  # type: ignore[arg-type]


def test_file_path_and_secret_rules_directly() -> None:
    catalog_rules.check_file_path("exports/2026/datev.csv")
    with pytest.raises(ProblemError):
        catalog_rules.check_file_path("a\\b.csv")
    with pytest.raises(ProblemError):
        catalog_rules.check_mssql_dsn("mssql://[::1")
