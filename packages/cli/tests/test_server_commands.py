"""Server-backed commands end to end: CliRunner against the contract-checked fake."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from fake_control_plane import problem
from typer.testing import CliRunner

from papaia_studio_cli import main as cli_main
from papaia_studio_cli.config import Settings
from papaia_studio_cli.credentials import CredentialStore, StoredToken

METADATA = {
    "issuer": "https://tools.example.com",
    "token_endpoint": "https://tools.example.com/gw/v1/oauth/token",
    "device_authorization_endpoint": "https://tools.example.com/gw/v1/oauth/device_authorization",
    "revocation_endpoint": "https://tools.example.com/gw/v1/oauth/revoke",
}
PUBLISHING_ROUTES = {
    "POST /api/v1/apps/{app_id}/releases",
    "POST /api/v1/apps/{app_id}/releases/{release_id}:promote",
    "POST /api/v1/reviews/{review_id}:approve",
}


@pytest.fixture
def runner() -> CliRunner:
    return CliRunner()


@pytest.fixture
def store(fake_keyring: Any, monkeypatch: pytest.MonkeyPatch) -> CredentialStore:
    credential_store = CredentialStore(backend=fake_keyring)
    monkeypatch.setattr(cli_main, "store_factory", lambda: credential_store)
    return credential_store


@pytest.fixture
def logged_in(store: CredentialStore, server: str) -> Iterator[CredentialStore]:
    store.save(server, StoredToken("tok"))
    Settings(server=server).save()
    yield store


@pytest.fixture
def opened(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    urls: list[str] = []

    def fake_open(url: str) -> bool:
        urls.append(url)
        return True

    monkeypatch.setattr(cli_main, "open_browser", fake_open)
    return urls


def invoke(runner: CliRunner, *args: str, input_text: str | None = None) -> Any:
    result = runner.invoke(cli_main.app, list(args), input=input_text)
    assert result.exception is None or isinstance(result.exception, SystemExit), repr(
        result.exception
    )
    return result


def _never_published(cp: Any) -> None:
    assert not (cp.routes_called() & PUBLISHING_ROUTES)


# -- push --------------------------------------------------
def test_push_creates_app_with_files(
    runner: CliRunner, logged_in: Any, cp: Any, app_dir: Path
) -> None:
    result = invoke(runner, "push", str(app_dir), "-m", "First")
    assert result.exit_code == 0, result.output
    assert "Created app and pushed 3 file change(s)" in result.output
    (app,) = cp.apps.values()
    assert set(cp.head_files(app)) == {"papaia-studio.yaml", "index.html", "app.js"}
    create = next(body for m, t, body in cp.calls if t == "/api/v1/apps" and m == "POST")
    assert create["via"] == "cli"
    assert create["team"] == "purchasing"
    _never_published(cp)


def test_push_sends_only_changes(
    runner: CliRunner, logged_in: Any, cp: Any, app_dir: Path, sample_files: dict[str, bytes]
) -> None:
    app = cp.add_app("purchase-requests", {**sample_files, "old.txt": b"gone", "app.js": b"x"})
    (app_dir / "new.css").write_text("body{}", "utf-8")
    result = invoke(runner, "push", str(app_dir), "-m", "Tidy", "--json")
    assert result.exit_code == 0, result.output
    data = json.loads(result.stdout)
    assert {(c["path"], c["status"]) for c in data["changes"]} == {
        ("app.js", "modified"),
        ("new.css", "added"),
        ("old.txt", "deleted"),
    }
    commit = next(body for m, t, body in cp.calls if t.endswith("/commits") and m == "POST")
    assert commit["via"] == "cli"
    assert commit["draft"] == "main"
    assert "old.txt" not in cp.head_files(app)


def test_push_nothing_changed_and_dry_run(
    runner: CliRunner, logged_in: Any, cp: Any, app_dir: Path, sample_files: dict[str, bytes]
) -> None:
    cp.add_app("purchase-requests", sample_files)
    result = invoke(runner, "push", str(app_dir))
    assert result.exit_code == 0, result.output
    assert "Nothing changed" in result.output
    (app_dir / "app.js").write_text("export const answer = 43;\n", "utf-8")
    result = invoke(runner, "push", str(app_dir), "--dry-run")
    assert result.exit_code == 0, result.output
    assert "M app.js" in result.output
    assert not any(m == "POST" for m, _, _ in cp.calls)
    data = json.loads(invoke(runner, "push", str(app_dir), "--dry-run", "--json").stdout)
    assert data["changes"][0]["path"] == "app.js"
    assert "+export const answer = 43;" in data["changes"][0]["patch"]
    (app_dir / "app.js").write_text("export const answer = 42;\n", "utf-8")
    assert "Nothing to push" in invoke(runner, "push", str(app_dir), "--dry-run").output


def test_push_to_new_draft_of_new_app(
    runner: CliRunner, logged_in: Any, cp: Any, app_dir: Path
) -> None:
    result = invoke(runner, "push", str(app_dir), "--draft", "layout")
    assert result.exit_code == 0, result.output
    (app,) = cp.apps.values()
    assert set(app.drafts) == {"main", "layout"}
    assert "papaia-studio.yaml" in cp.head_files(app, "layout")


def test_push_refuses_blocked_bundle(
    runner: CliRunner, logged_in: Any, cp: Any, app_dir: Path
) -> None:
    (app_dir / "app.js").write_text("eval('1');\n", "utf-8")
    result = invoke(runner, "push", str(app_dir))
    assert result.exit_code == 1
    assert "blocking findings" in result.output
    assert "reason: checks_blocked" in result.output
    assert cp.calls == []


def test_push_conflict_and_policy_denial(
    runner: CliRunner, logged_in: Any, cp: Any, app_dir: Path, sample_files: dict[str, bytes]
) -> None:
    cp.add_app("purchase-requests", {**sample_files, "app.js": b"x"})
    cp.overrides["POST /api/v1/apps/{app_id}/commits"] = lambda _: httpx.Response(
        409, json={"status": 409, "code": "draft_moved"}
    )
    result = invoke(runner, "push", str(app_dir))
    assert result.exit_code == 1
    assert "changed this draft" in result.output
    assert "reason: draft_moved" in result.output
    cp.overrides["POST /api/v1/apps/{app_id}/commits"] = lambda _: httpx.Response(
        403, json={"status": 403, "code": "forbidden", "reason_code": "qualification_required"}
    )
    result = invoke(runner, "--lang", "de", "push", str(app_dir), "--json")
    assert result.exit_code == 1
    error = json.loads(result.stdout)["error"]
    assert error["code"] == "qualification_required"
    assert error["status"] == 403


def test_server_error_exit_code_and_german_label(
    runner: CliRunner, logged_in: Any, cp: Any, app_dir: Path
) -> None:
    cp.overrides["GET /api/v1/apps"] = lambda _: httpx.Response(
        500, json={"code": "internal_error"}
    )
    result = invoke(runner, "--lang", "de", "versions", str(app_dir))
    assert result.exit_code == 2
    assert "Fehler:" in result.output
    assert "papaia Studio-Server" in result.output


def test_push_requires_login(runner: CliRunner, store: Any, app_dir: Path, server: str) -> None:
    Settings(server=server).save()
    result = invoke(runner, "push", str(app_dir), "--json")
    assert result.exit_code == 2
    assert json.loads(result.stdout)["error"]["code"] == "not_logged_in"


# -- pull / diff / log / drafts / restore --------------------------------------------------
def test_pull_writes_files_safely(
    runner: CliRunner,
    logged_in: Any,
    cp: Any,
    tmp_path: Path,
    sample_files: dict[str, bytes],
) -> None:
    cp.add_app("purchase-requests", {**sample_files, "lib/util.js": b"u"})
    target = tmp_path / "copy"
    result = invoke(runner, "pull", "purchase-requests", str(target))
    assert result.exit_code == 0, result.output
    assert (target / "lib" / "util.js").read_bytes() == b"u"
    result = invoke(runner, "pull", "purchase-requests", str(target))
    assert result.exit_code == 1
    assert "not empty" in result.output
    (target / "lib").rename(tmp_path / "elsewhere")
    (target / "lib").symlink_to(tmp_path / "elsewhere")
    result = invoke(runner, "pull", "purchase-requests", str(target), "--force", "--json")
    assert result.exit_code == 2
    assert "symbolic link" in json.loads(result.stdout)["error"]["message"]


def test_diff_local_and_between_commits(
    runner: CliRunner, logged_in: Any, cp: Any, app_dir: Path, sample_files: dict[str, bytes]
) -> None:
    app = cp.add_app("purchase-requests", {**sample_files, "logo.png": b"\x89PNG\0", "x.txt": b"1"})
    first = app.drafts["main"]
    (app_dir / "app.js").write_text("export const answer = 7;\n", "utf-8")
    result = invoke(runner, "diff", str(app_dir))
    assert result.exit_code == 0, result.output
    assert "-export const answer = 42;" in result.output
    assert "D logo.png" in result.output
    assert "Binary or large file logo.png" in result.output
    assert "D x.txt" in invoke(runner, "diff", str(app_dir), "--stat").output
    invoke(runner, "push", str(app_dir), "-m", "Seven")
    second = app.drafts["main"]
    data = json.loads(
        invoke(runner, "diff", str(app_dir), "--from", first, "--to", second, "--json").stdout
    )
    assert {d["path"] for d in data} == {"app.js", "logo.png", "x.txt"}
    assert "No differences" in invoke(runner, "diff", str(app_dir)).output
    usage = invoke(runner, "diff", str(app_dir), "--from", first)
    assert usage.exit_code == 1


def test_log_and_drafts(
    runner: CliRunner, logged_in: Any, cp: Any, app_dir: Path, sample_files: dict[str, bytes]
) -> None:
    app = cp.add_app("purchase-requests", sample_files)
    result = invoke(runner, "drafts", "create", "layout", "--path", str(app_dir))
    assert result.exit_code == 0, result.output
    assert "layout" in app.drafts
    listed = json.loads(invoke(runner, "drafts", "list", str(app_dir), "--json").stdout)
    assert [d["name"] for d in listed] == ["layout", "main"]
    assert "main" in invoke(runner, "drafts", "list", str(app_dir)).output
    created = json.loads(
        invoke(runner, "drafts", "create", "other", "--app", "purchase-requests", "--json").stdout
    )
    assert created["name"] == "other"
    history = json.loads(invoke(runner, "log", str(app_dir), "--json", "-d", "layout").stdout)
    assert [c["draft"] for c in history] == ["layout"]
    assert "Commit" in invoke(runner, "log", str(app_dir)).output
    again = invoke(runner, "drafts", "create", "layout", "--path", str(app_dir))
    assert again.exit_code == 1
    assert "already exists" in again.output


def test_restore_creates_a_new_commit(
    runner: CliRunner, logged_in: Any, cp: Any, app_dir: Path, sample_files: dict[str, bytes]
) -> None:
    app = cp.add_app("purchase-requests", sample_files)
    original = app.drafts["main"]
    (app_dir / "app.js").write_text("export const answer = 1;\n", "utf-8")
    invoke(runner, "push", str(app_dir))
    cancelled = invoke(runner, "restore", original, "--path", str(app_dir), input_text="n\n")
    assert cancelled.exit_code == 1
    result = invoke(runner, "restore", original, "--path", str(app_dir), "--yes")
    assert result.exit_code == 0, result.output
    assert "Restored" in result.output
    assert cp.head_files(app) == sample_files
    assert len(app.commits) == 3
    data = json.loads(
        invoke(runner, "restore", original, "--app", "purchase-requests", "--json").stdout
    )
    assert data == {"commit": None, "changes": []}
    assert (
        "nothing to restore"
        in invoke(runner, "restore", original, "--path", str(app_dir), "-y").output
    )


# -- request-review --------------------------------------------------------------------------------
def test_request_review_shows_changes_and_never_publishes(  # noqa: PLR0917 - pytest fixtures
    runner: CliRunner,
    logged_in: Any,
    cp: Any,
    app_dir: Path,
    sample_files: dict[str, bytes],
    opened: list[str],
) -> None:
    app = cp.add_app("purchase-requests", sample_files)
    cp.add_release(app)
    manifest = (app_dir / "papaia-studio.yaml").read_text("utf-8")
    widened = manifest.replace(
        "tables: [requests]\n", "tables: [requests]\n    - kind: export\n      formats: [csv]\n"
    )
    (app_dir / "papaia-studio.yaml").write_text(widened, "utf-8")
    invoke(runner, "push", str(app_dir), "-m", "Export")
    result = invoke(runner, "request-review", str(app_dir), "--open")
    assert result.exit_code == 0, result.output
    assert "export:csv" in result.output
    assert f"/build/{app.id}?draft=main&action=request-publish" in result.output
    assert opened == [f"https://tools.example.com/build/{app.id}?draft=main&action=request-publish"]
    data = json.loads(invoke(runner, "request-review", str(app_dir), "--json").stdout)
    assert data["published"] is False
    assert data["base_release"] == 1
    assert data["capability_changes"][0]["subject"] == "export:csv"
    assert all(m == "GET" for m, t, _ in cp.calls if "releases" in t)
    _never_published(cp)


def test_request_review_shows_the_server_tier(
    runner: CliRunner, logged_in: Any, cp: Any, app_dir: Path, sample_files: dict[str, bytes]
) -> None:
    """The tier comes from the server (tenant catalog), not from the local estimate."""
    cp.add_app("purchase-requests", sample_files)
    cp.preview_tier = "T"
    data = json.loads(invoke(runner, "request-review", str(app_dir), "--json").stdout)
    assert data["risk_tier"] == "T"
    assert data["risk_tier_source"] == "server"
    assert data["blocked"] is False
    assert "Expected review tier: T" in invoke(runner, "request-review", str(app_dir)).output
    cp.preview_blocked = True
    blocked = invoke(runner, "request-review", str(app_dir), "--json")
    assert json.loads(blocked.stdout)["blocked"] is True
    _never_published(cp)


def test_request_review_falls_back_to_the_local_estimate(
    runner: CliRunner, logged_in: Any, cp: Any, app_dir: Path, sample_files: dict[str, bytes]
) -> None:
    """An older server (or a refused preview) still gives the local estimate."""
    cp.add_app("purchase-requests", sample_files)
    cp.overrides["GET /api/v1/apps/{app_id}/drafts/{draft}/publish-preview"] = lambda _r: problem(
        403, "channel_forbidden"
    )
    data = json.loads(invoke(runner, "request-review", str(app_dir), "--json").stdout)
    assert data["risk_tier_source"] == "local"
    assert data["risk_tier"] in {"G", "T", "H", "K"}


def test_request_review_without_release(
    runner: CliRunner, logged_in: Any, cp: Any, app_dir: Path, sample_files: dict[str, bytes]
) -> None:
    cp.add_app("purchase-requests", sample_files)
    result = invoke(runner, "request-review", str(app_dir))
    assert result.exit_code == 0, result.output
    assert "an empty app" in result.output
    _never_published(cp)


# -- versions / rollback --------------------------------------------------
def test_versions_and_rollback_preview(  # noqa: PLR0917 - pytest fixtures
    runner: CliRunner,
    logged_in: Any,
    cp: Any,
    app_dir: Path,
    sample_files: dict[str, bytes],
    opened: list[str],
) -> None:
    app = cp.add_app("purchase-requests", sample_files)
    assert "No releases yet" in invoke(runner, "versions", str(app_dir)).output
    first = cp.add_release(app)
    second = cp.add_release(app)
    table = invoke(runner, "versions", str(app_dir))
    assert "2 (live)" in table.output
    data = json.loads(invoke(runner, "versions", "--app", "purchase-requests", "--json").stdout)
    assert [r["version"] for r in data] == [2, 1]
    link = f"https://tools.example.com/apps/{app.id}/versions?action=rollback"
    result = invoke(runner, "rollback", "--path", str(app_dir), "--open")
    assert result.exit_code == 0, result.output
    assert "from version 2 to version 1" in result.output
    assert link in result.output.replace("\n", "")
    assert opened == [link]
    preview = json.loads(invoke(runner, "rollback", "--path", str(app_dir), "--json").stdout)
    assert preview["rolled_back"] is False
    assert preview["to"]["version"] == 1
    assert preview["console_url"] == link
    # The live release did not change: the CLI never sends the rollback itself.
    assert app.current_release_id == second["id"]
    assert first["id"] != second["id"]
    assert not any(m == "POST" for m, _, _ in cp.calls)


def test_rollback_without_target_or_app(
    runner: CliRunner, logged_in: Any, cp: Any, app_dir: Path, sample_files: dict[str, bytes]
) -> None:
    result = invoke(runner, "rollback", "--path", str(app_dir))
    assert result.exit_code == 1
    assert "Push it first" in result.output
    app = cp.add_app("purchase-requests", sample_files)
    assert "no live release" in invoke(runner, "rollback", "--path", str(app_dir)).output
    cp.add_release(app)
    single = invoke(runner, "rollback", "--path", str(app_dir), "--json")
    assert json.loads(single.stdout)["error"]["code"] == "no_rollback_target"


# -- whoami / login / logout / session --------------------------------------------------
def test_whoami(runner: CliRunner, logged_in: Any, cp: Any) -> None:
    result = invoke(runner, "whoami")
    assert result.exit_code == 0, result.output
    assert "user-1" in result.output
    assert "Q2" in result.output
    assert json.loads(invoke(runner, "whoami", "--json").stdout)["tenant"] == "default"


def _device_routes(cp: Any, server: str) -> None:
    cp.router.get(f"{server}/.well-known/oauth-authorization-server").respond(json=METADATA)
    cp.router.post(METADATA["device_authorization_endpoint"]).respond(
        json={
            "device_code": "d",
            "user_code": "WXYZ-1234",
            "verification_uri": "https://tools.example.com/device",
            "verification_uri_complete": "https://tools.example.com/device?code=WXYZ-1234",
            "expires_in": 600,
            "interval": 1,
        }
    )
    cp.router.post(METADATA["token_endpoint"]).respond(
        json={
            "access_token": "secret",
            "refresh_token": "r",
            "token_type": "bearer",
            "expires_in": 600,
        }
    )


@pytest.fixture
def no_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    async def skip(_: float) -> None:
        return None

    monkeypatch.setattr("papaia_studio_cli.oauth.asyncio.sleep", skip)


def test_login_with_file_fallback_warns_and_logout_revokes(  # noqa: PLR0917 - pytest fixtures
    runner: CliRunner,
    cp: Any,
    server: str,
    broken_keyring: Any,
    monkeypatch: pytest.MonkeyPatch,
    no_sleep: None,
    opened: list[str],
) -> None:
    file_store = CredentialStore(backend=broken_keyring)
    monkeypatch.setattr(cli_main, "store_factory", lambda: file_store)
    _device_routes(cp, server)
    result = invoke(runner, "login", "--server", server, "--open")
    assert result.exit_code == 0, result.output
    assert "no system keychain" in result.output
    assert "secret" not in result.output
    assert opened == ["https://tools.example.com/device?code=WXYZ-1234"]
    assert file_store.file_path.stat().st_mode & 0o777 == 0o600
    revoke = cp.router.post(METADATA["revocation_endpoint"]).respond(200)
    result = invoke(runner, "logout", "--json")
    assert json.loads(result.stdout) == {"server": server, "revoked": True, "deleted": True}
    assert len(revoke.calls) == 2
    assert file_store.load(server) is None


def test_login_json_and_unconfirmed_logout(
    runner: CliRunner, cp: Any, server: str, store: CredentialStore, no_sleep: None
) -> None:
    _device_routes(cp, server)
    result = invoke(runner, "login", "--server", server, "--json")
    assert json.loads(result.stdout) == {"server": server, "storage": "keyring"}
    cp.router.post(METADATA["revocation_endpoint"]).respond(503)
    result = invoke(runner, "logout")
    assert "could not confirm" in result.output
    assert store.load(server) is None
    assert "could not confirm" in invoke(runner, "logout").output


def test_logout_when_discovery_fails(
    runner: CliRunner, logged_in: Any, cp: Any, server: str
) -> None:
    cp.router.get(f"{server}/.well-known/oauth-authorization-server").respond(404)
    result = invoke(runner, "logout")
    assert result.exit_code == 0
    assert logged_in.load(server) is None


def test_expired_session_is_refreshed(
    runner: CliRunner, store: CredentialStore, server: str, cp: Any
) -> None:
    store.save(server, StoredToken("old", 1.0, "refresh-me"))
    Settings(server=server).save()
    cp.router.get(f"{server}/.well-known/oauth-authorization-server").respond(json=METADATA)
    cp.router.post(METADATA["token_endpoint"]).respond(
        json={"access_token": "fresh", "token_type": "bearer", "expires_in": 3600}
    )
    result = invoke(runner, "whoami")
    assert result.exit_code == 0, result.output
    me_call = next(c for c in cp.router.calls if c.request.url.path == "/api/v1/me")
    assert me_call.request.headers["Authorization"] == "Bearer fresh"
    token = store.load(server)
    assert token is not None
    assert token.refresh_token == "refresh-me"


def test_expired_session_without_refresh(
    runner: CliRunner, store: CredentialStore, server: str, cp: Any
) -> None:
    store.save(server, StoredToken("old", 1.0))
    Settings(server=server).save()
    cp.router.get(f"{server}/.well-known/oauth-authorization-server").respond(json=METADATA)
    result = invoke(runner, "whoami", "--json")
    assert result.exit_code == 2
    assert json.loads(result.stdout)["error"]["code"] == "session_expired"


# -- doctor --------------------------------------------------
def test_doctor_all_good(runner: CliRunner, logged_in: Any, cp: Any, server: str) -> None:
    cp.router.get(f"{server}/healthz").respond(
        200, headers={"Date": "Sat, 14 Nov 2026 08:00:00 GMT"}
    )
    cp.router.get(f"{server}/.well-known/oauth-authorization-server").respond(json=METADATA)
    result = invoke(runner, "doctor", "--json")
    data = json.loads(result.stdout)
    statuses = {c["name"]: c["status"] for c in data["checks"]}
    assert statuses["api"] == "ok"
    assert statuses["login"] == "ok"
    assert statuses["session"] == "ok"
    assert "clock" in statuses
    human = invoke(runner, "doctor")
    assert "API access works" in human.output
    assert human.exit_code == result.exit_code


def test_doctor_reports_problems(
    runner: CliRunner, store: CredentialStore, cp: Any, server: str
) -> None:
    result = invoke(runner, "doctor")
    assert result.exit_code == 1
    assert "No papaia Studio server" in result.output
    Settings(server=server).save()
    cp.router.get(f"{server}/healthz").mock(side_effect=httpx.ConnectError("down"))
    data = json.loads(invoke(runner, "doctor", "--json").stdout)
    statuses = {c["name"]: c["status"] for c in data["checks"]}
    assert statuses["reachable"] == "fail"
    assert statuses["login"] == "skip"
    assert data["ok"] is False


# -- admin --------------------------------------------------
CONFIG = """\
apiVersion: papaia-studio/v1
kind: Connector
metadata: {name: erp}
spec:
  url: https://erp.internal/mcp
  auth_mode: gateway_sts
  audience: erp
  tools:
    - {name: list_orders, access: read, class: internal}
---
apiVersion: papaia-studio/v1
kind: DataSource
metadata: {name: erp-sql}
spec: {kind: postgres, dsn_ref: "env:ERP_DSN"}
---
apiVersion: papaia-studio/v1
kind: View
metadata: {name: open-orders}
spec:
  connector: erp-sql
  query: SELECT 1
  class: internal
  owner: purchasing-lead
  purpose: Purchasing overview
---
apiVersion: papaia-studio/v1
kind: LlmBackend
metadata: {name: local-default}
spec:
  base_url: http://llm.internal/v1
  models: {default: some-model}
  location: local
  max_class: confidential
"""


def _preset_doc() -> str:
    import yaml  # noqa: PLC0415

    from papaia_studio_core.presets import load_preset  # noqa: PLC0415

    spec = load_preset("strict").model_dump(mode="json")
    spec.pop("name")
    return yaml.safe_dump(
        {
            "apiVersion": "papaia-studio/v1",
            "kind": "Preset",
            "metadata": {"name": "custom"},
            "spec": spec,
        }
    )


def test_admin_apply_dry_run_then_apply(
    runner: CliRunner, logged_in: Any, cp: Any, tmp_path: Path
) -> None:
    config = tmp_path / "config.yaml"
    config.write_text(CONFIG + "---\n" + _preset_doc(), "utf-8")
    dry = invoke(runner, "admin", "apply", "-f", str(config), "--dry-run")
    assert dry.exit_code == 0, dry.output
    assert "Connector/erp: create" in dry.output
    assert "+url: https://erp.internal/mcp" in dry.output
    assert "Dry run: nothing was changed." in dry.output
    assert not any(m in {"PUT", "POST"} for m, _, _ in cp.calls)
    result = invoke(runner, "admin", "apply", "-f", str(config))
    assert result.exit_code == 0, result.output
    assert "waiting for approval" in result.output
    assert cp.collections["connectors"][0]["audience"] == "erp"
    assert cp.tools["erp"][0]["data_class"] == "internal"
    assert cp.collections["views"][0]["definition"]["source"] == "erp-sql"
    assert cp.collections["llm-models"][0]["alias"] == "default"
    assert cp.collections["data-sources"][0]["dsn_ref"] == "env:ERP_DSN"
    assert "name: custom" in cp.policies[0]
    cp.calls.clear()
    again = json.loads(invoke(runner, "admin", "apply", "-f", str(config), "--json").stdout)
    actions = {op["name"]: op["action"] for op in again["operations"]}
    assert actions["erp"] == "unchanged"
    assert actions["default"] == "unchanged"
    assert not any(m == "PUT" for m, _, _ in cp.calls), again


@pytest.mark.parametrize(
    ("line", "stored"), [("", None), ("images: false", None), ("images: true", True)]
)
def test_admin_apply_marks_models_that_read_images(  # noqa: PLR0917 - fixtures and cases
    runner: CliRunner, logged_in: Any, cp: Any, tmp_path: Path, line: str, stored: bool | None
) -> None:
    config = tmp_path / "models.yaml"
    config.write_text(
        "apiVersion: papaia-studio/v1\nkind: LlmBackend\nmetadata: {name: eyes}\nspec:\n"
        "  base_url: http://llm.internal/v1\n  models: {documents: some-model}\n"
        f"  location: local\n  max_class: internal\n  {line}\n---\n"
        "apiVersion: papaia-studio/v1\nkind: LlmModel\nmetadata: {name: direct}\nspec:\n"
        "  backends:\n    - {id: b, base_url: 'http://llm.internal/v1', model: m, location: local, "
        f"max_class: internal{', ' + line if line else ''}}}\n",
        "utf-8",
    )
    assert invoke(runner, "admin", "apply", "-f", str(config)).exit_code == 0
    models = {m["alias"]: m["backends"][0] for m in cp.collections["llm-models"]}
    assert [models[name].get("images") for name in ("documents", "direct")] == [stored, stored]
    again = json.loads(invoke(runner, "admin", "apply", "-f", str(config), "--json").stdout)
    assert {op["action"] for op in again["operations"]} == {"unchanged"}


def test_admin_apply_refusals(runner: CliRunner, logged_in: Any, cp: Any, tmp_path: Path) -> None:
    bad = tmp_path / "bad.yaml"
    bad.write_text(
        "apiVersion: papaia-studio/v1\nkind: Nope\nmetadata: {name: x}\nspec: {}\n", "utf-8"
    )
    assert invoke(runner, "admin", "apply", "-f", str(bad)).exit_code == 1
    empty = tmp_path / "empty"
    empty.mkdir()
    assert "No configuration" in invoke(runner, "admin", "apply", "-f", str(empty)).output
    roles = tmp_path / "roles.yaml"
    roles.write_text(
        "apiVersion: papaia-studio/v1\nkind: RoleMapping\nmetadata: {name: default}\nspec: {}\n",
        "utf-8",
    )
    result = invoke(runner, "admin", "apply", "-f", str(roles), "--json")
    assert json.loads(result.stdout)["error"]["code"] == "kind_not_api_managed"
    cp.overrides["GET /api/v1/connectors"] = lambda _: httpx.Response(
        403, json={"code": "forbidden"}
    )
    config = tmp_path / "config.yaml"
    config.write_text(CONFIG.split("---", maxsplit=1)[0], "utf-8")
    denied = invoke(runner, "admin", "apply", "-f", str(config))
    assert "administrator role" in denied.output


def test_admin_export(runner: CliRunner, logged_in: Any, cp: Any, tmp_path: Path) -> None:
    config = tmp_path / "config.yaml"
    config.write_text(CONFIG, "utf-8")
    invoke(runner, "admin", "apply", "-f", str(config))
    text = invoke(runner, "admin", "export").output
    assert "kind: Connector" in text
    assert "list_orders" in text
    docs = json.loads(invoke(runner, "admin", "export", "-k", "LlmModel", "--json").stdout)
    assert docs[0]["metadata"]["name"] == "default"
    out_dir = tmp_path / "export"
    result = invoke(runner, "admin", "export", "-o", str(out_dir))
    assert result.exit_code == 0, result.output
    assert (out_dir / "connectors" / "erp.yaml").is_file()
    assert (out_dir / "presets" / "midsize.yaml").is_file()
    refused = invoke(runner, "admin", "export", "-k", "RoleMapping")
    assert refused.exit_code == 1
    cp.collections["views"].append({**cp.collections["views"][0], "name": "../evil"})
    bad = invoke(runner, "admin", "export", "-o", str(out_dir))
    assert bad.exit_code == 2
    assert "usable name" in bad.output


def test_admin_apply_refuses_collections_before_upload(
    runner: CliRunner, logged_in: Any, cp: Any, tmp_path: Path
) -> None:
    """M4: ``spec.collections`` is refused locally; nothing reaches the server."""
    config = tmp_path / "docs.yaml"
    config.write_text(
        "apiVersion: papaia-studio/v1\nkind: Connector\nmetadata: {name: docs}\n"
        "spec: {collections: [hr]}\n",
        "utf-8",
    )
    before = len(cp.calls)
    result = invoke(runner, "admin", "apply", "-f", str(config), "--json")
    assert result.exit_code == 1
    assert json.loads(result.stdout)["error"]["code"] == "invalid_config"
    assert "collections" in result.stdout
    assert len(cp.calls) == before


def test_admin_apply_says_what_waits_and_goes_on(
    runner: CliRunner, logged_in: Any, cp: Any, tmp_path: Path
) -> None:
    """A proposal is not "applied", and one refusal does not hide the other documents."""
    config = tmp_path / "config.yaml"
    config.write_text(CONFIG, "utf-8")
    waiting = "11111111-1111-1111-1111-111111111111"

    def propose(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        entry = {**cp._entry_out("connectors", body), "enabled": False}  # noqa: SLF001
        entry["state"] = "pending_creation"
        cp.collections["connectors"] = [entry]
        return httpx.Response(200, json={**entry, "pending_change_id": waiting})

    cp.overrides["PUT /api/v1/connectors/{name}"] = propose
    cp.overrides["PUT /api/v1/views/{name}"] = lambda _: httpx.Response(
        422, json={"code": "source_unknown", "detail": "The data source is not registered."}
    )
    first = invoke(runner, "admin", "apply", "-f", str(config))
    assert first.exit_code == 1, first.output
    assert "Connector/erp: waiting for approval" in first.output
    assert "View/open-orders: not applied" in first.output
    # Documents after the refused one are still sent, and no function of a mere proposal is.
    assert "LlmModel/default: applied" in first.output
    assert "Run the command again after the approval" in first.output
    assert not [path for m, path, _ in cp.calls if m == "PUT" and path.endswith("/tools")]

    # A second run leaves the proposal alone instead of replacing it.
    del cp.overrides["PUT /api/v1/views/{name}"]
    cp.calls.clear()
    again = invoke(runner, "admin", "apply", "-f", str(config))
    assert again.exit_code == 0, again.output
    assert "Connector/erp: waiting for approval" in again.output
    assert not [path for m, path, _ in cp.calls if m == "PUT" and "/connectors/" in path]

    # Approved: the functions follow.
    del cp.overrides["PUT /api/v1/connectors/{name}"]
    cp.collections["connectors"][0].update(state="active", enabled=True)
    done = invoke(runner, "admin", "apply", "-f", str(config))
    assert "Connector/erp: applied" in done.output
    assert cp.tools["erp"][0]["name"] == "list_orders"


def test_admin_apply_sends_what_the_document_says(
    runner: CliRunner, logged_in: Any, cp: Any, tmp_path: Path
) -> None:
    """Rules for single documents and the key of a model backend are not dropped silently."""
    config = tmp_path / "config.yaml"
    config.write_text(
        """
apiVersion: papaia-studio/v1
kind: Connector
metadata: {name: dms}
spec:
  url: https://dms.internal/mcp
  auth_mode: gateway_sts
  audience: dms
  document_classification:
    tools: [search]
    items: results
    attribute: tags
    rules: [{match: hr, class: employee}]
---
apiVersion: papaia-studio/v1
kind: LlmBackend
metadata: {name: local}
spec:
  base_url: http://llm.internal/v1
  credential_ref: env:PAPAIA_STUDIO_SECRET_LLM
  models: {default: m}
  location: local
  max_class: internal
""",
        "utf-8",
    )
    dry = invoke(runner, "admin", "apply", "-f", str(config), "--dry-run")
    assert dry.exit_code == 0, dry.output
    assert "document_classification" in dry.output
    assert "api_key_ref: env:PAPAIA_STUDIO_SECRET_LLM" in dry.output


APPROVAL_RULES = """\
apiVersion: papaia-studio/v1
kind: ApprovalRules
metadata: {name: default}
spec:
  tiers:
    T: {mode: none}
    H:
      mode: before_use
      entries:
        - alternatives:
            - {kind: person, id: u-pia, label: {de: Pia, en: Pia}}
            - {kind: role, id: iso}
"""


def test_approval_rules_as_code(runner: CliRunner, logged_in: Any, cp: Any, tmp_path: Path) -> None:
    config = tmp_path / "rules.yaml"
    config.write_text(APPROVAL_RULES, "utf-8")
    dry = invoke(runner, "admin", "apply", "-f", str(config), "--dry-run")
    assert "ApprovalRules/default: create" in dry.output and "mode: none" in dry.output
    cp.config_waits = True
    waiting = invoke(runner, "admin", "apply", "-f", str(config))
    assert waiting.exit_code == 0 and "waiting for approval" in waiting.output
    cp.config_waits = False
    assert invoke(runner, "admin", "apply", "-f", str(config)).exit_code == 0
    [stored] = cp.config["approval-rules"]
    # The server names people itself; a difference in names alone is no change.
    assert "label" not in json.dumps(stored["spec"])
    stored["spec"]["tiers"]["H"]["entries"][0]["alternatives"][0]["label"] = {
        "de": "Pia Neu",
        "en": "Pia Neu",
    }
    again = json.loads(invoke(runner, "admin", "apply", "-f", str(config), "--json").stdout)
    assert [op["action"] for op in again["operations"]] == ["unchanged"]
    exported = invoke(runner, "admin", "export", "-k", "ApprovalRules").output
    assert "u-pia" in exported and "Pia" not in exported


@pytest.mark.parametrize(
    ("old", "new"),
    [("name: default", "name: other"), ("T: {mode: none}", "K: {mode: none}")],
)
def test_wrong_approval_rules_are_refused_before_anything_is_sent(  # noqa: PLR0917 - fixtures
    runner: CliRunner, logged_in: Any, cp: Any, tmp_path: Path, old: str, new: str
) -> None:
    config = tmp_path / "rules.yaml"
    config.write_text(APPROVAL_RULES.replace(old, new), "utf-8")
    before = len(cp.calls)
    result = invoke(runner, "admin", "apply", "-f", str(config), "--json")
    assert json.loads(result.stdout)["error"]["code"] == "invalid_config"
    assert len(cp.calls) == before
