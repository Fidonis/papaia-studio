"""End-to-end tests of the ``papaia-studio`` commands with Typer's CliRunner and respx."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
from typer.testing import CliRunner

from papaia_studio_cli import main as cli_main
from papaia_studio_cli.config import Settings
from papaia_studio_cli.credentials import CredentialStore, StoredToken

API = "https://tools.example.com/api/v1"
METADATA = {
    "issuer": "https://tools.example.com",
    "token_endpoint": "https://tools.example.com/gw/oauth/token",
    "device_authorization_endpoint": "https://tools.example.com/gw/oauth/device",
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


def invoke(runner: CliRunner, *args: str) -> Any:
    """Run the CLI; any exception other than a clean exit is a test failure."""
    result = runner.invoke(cli_main.app, list(args))
    assert result.exception is None or isinstance(result.exception, SystemExit), repr(
        result.exception
    )
    return result


# -- check --------------------------------------------------
def test_check_clean_app(runner: CliRunner, app_dir: Path) -> None:
    result = invoke(runner, "check", str(app_dir))
    assert result.exit_code == 0, result.output
    assert "Ready for review" in result.output


def test_check_blocking_finding_json(
    runner: CliRunner, make_app: Callable[..., Path], tmp_path: Path
) -> None:
    app = make_app(tmp_path / "bad", {"app.js": "eval('1+1');\n"})
    result = invoke(runner, "check", str(app), "--json", "--lang", "de")
    assert result.exit_code == 1
    report = json.loads(result.output)
    assert report["blocked"] is True
    finding = next(f for f in report["findings"] if f["code"] == "js.eval")
    assert finding["file"] == "app.js"
    assert finding["message"]  # localized text included


def test_check_pretty_blocking(
    runner: CliRunner, make_app: Callable[..., Path], tmp_path: Path
) -> None:
    app = make_app(tmp_path / "bad", {"app.js": "eval('1+1');\n"})
    result = invoke(runner, "check", str(app), "--all")
    assert result.exit_code == 1
    assert "Not ready" in result.output
    assert "app.js:1" in result.output


def test_check_fail_on_warn(
    runner: CliRunner, make_app: Callable[..., Path], tmp_path: Path
) -> None:
    app = make_app(tmp_path / "w", {"fixtures/people.csv": "name,mail\nA,anna@mail.zz\n"})
    assert invoke(runner, "check", str(app)).exit_code == 0
    assert invoke(runner, "check", str(app), "--fail-on", "warn").exit_code == 1


def test_check_fix_moves_inline_script_and_reports_guided_hints(
    runner: CliRunner, make_app: Callable[..., Path], tmp_path: Path
) -> None:
    html = (
        "<!doctype html><html><body><p id=out></p>\n"
        '<script>\nconst o = document.getElementById("out");\no.innerHTML = "Hi";\n</script>\n'
        '<button onclick="go()">Go</button>\n</body></html>\n'
    )
    app = make_app(tmp_path / "gen", {"index.html": html})
    result = invoke(runner, "check", str(app), "--fix", "--json")
    data = json.loads(result.output)
    assert "index.html" in data["fixes"]["written"]
    assert "inline-1.js" in data["fixes"]["written"]
    assert {h["code"] for h in data["fixes"]["guided"]} == {"html.inline_handler"}
    assert (app / "inline-1.js").read_text("utf-8") == (
        'const o = document.getElementById("out");\no.textContent = "Hi";\n'
    )
    assert "<script" not in (app / "index.html").read_text("utf-8").replace(
        '<script type="module" src="inline-1.js"></script>', ""
    )
    codes = {f["code"] for f in data["findings"]}
    assert "html.inline_script" not in codes and "js.inner_html" not in codes
    pretty = invoke(runner, "check", str(app), "--fix")
    assert "to do" in pretty.output


def test_check_usage_errors(runner: CliRunner, app_dir: Path, tmp_path: Path) -> None:
    assert invoke(runner, "check", str(tmp_path / "missing")).exit_code == 2
    result = invoke(runner, "check", str(app_dir), "--preset", "nope")
    assert result.exit_code == 2
    assert "Unknown preset" in result.output
    bad_catalog = tmp_path / "cat.yaml"
    bad_catalog.write_text("kind: x\n", "utf-8")
    result = invoke(runner, "check", str(app_dir), "--catalog", str(bad_catalog))
    assert result.exit_code == 2
    assert "catalog files are not valid" in result.output


def test_check_with_catalog(
    runner: CliRunner, make_app: Callable[..., Path], tmp_path: Path
) -> None:
    manifest_extra = (Path(__file__).parent / "conftest.py").read_text("utf-8")
    assert "purchase-requests" in manifest_extra
    catalog = tmp_path / "catalog.yaml"
    catalog.write_text(
        "apiVersion: papaia-studio/v1\nkind: View\nmetadata: {name: open-orders}\n"
        "spec: {connector: erp, class: internal}\n",
        "utf-8",
    )
    app = make_app(tmp_path / "a")
    result = invoke(runner, "check", str(app), "--catalog", str(catalog), "--json")
    assert result.exit_code == 0, result.output


# -- init --------------------------------------------------
@pytest.fixture
def template_dir(
    tmp_path: Path, make_app: Callable[..., Path], monkeypatch: pytest.MonkeyPatch
) -> Path:
    root = tmp_path / "templates"
    make_app(root / "purchase", {"fixtures/gateway.json": "{}"})
    monkeypatch.setenv("PAPAIA_STUDIO_TEMPLATES_DIR", str(root))
    return root


def test_init_lists_templates(runner: CliRunner, template_dir: Path) -> None:
    result = invoke(runner, "init", "--list")
    assert result.exit_code == 0
    assert "purchase" in result.output
    result = invoke(runner, "init")
    assert "Choose one with" in result.output


def test_init_creates_personalised_app(
    runner: CliRunner, template_dir: Path, tmp_path: Path
) -> None:
    target = tmp_path / "my-orders"
    result = invoke(runner, "init", str(target), "--template", "purchase", "--name", "My orders")
    assert result.exit_code == 0, result.output
    text = (target / "papaia-studio.yaml").read_text("utf-8")
    assert "slug: my-orders" in text
    assert 'name: "My orders"' in text
    assert (target / "fixtures" / "gateway.json").is_file()
    assert invoke(runner, "check", str(target)).exit_code == 0


def test_init_refuses_non_empty_and_unknown(
    runner: CliRunner, template_dir: Path, app_dir: Path, tmp_path: Path
) -> None:
    result = invoke(runner, "init", str(app_dir), "--template", "purchase")
    assert result.exit_code == 2
    assert "not empty" in result.output
    result = invoke(runner, "init", str(tmp_path / "x-app"), "--template", "missing")
    assert "Unknown template" in result.output
    assert not (tmp_path / "x-app").exists()
    result = invoke(runner, "init", "--template", "purchase")
    assert "Name the new app directory" in result.output


def test_init_without_templates(
    runner: CliRunner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PAPAIA_STUDIO_TEMPLATES_DIR", str(tmp_path / "none"))
    result = invoke(runner, "init", "--list")
    assert result.exit_code == 2
    assert "No templates" in result.output


def test_init_cleans_up_on_write_failure(
    runner: CliRunner, template_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(self: Path, data: bytes) -> int:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(Path, "write_bytes", fail)
    target = tmp_path / "fails"
    result = invoke(runner, "init", str(target), "--template", "purchase")
    assert result.exit_code == 2
    assert "Permission denied" in result.output
    assert not target.exists()


# -- login / logout --------------------------------------------------
@respx.mock
def test_login_stores_token_and_server(
    runner: CliRunner, store: CredentialStore, server: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def no_sleep(_: float) -> None:
        return None

    monkeypatch.setattr("papaia_studio_cli.oauth.asyncio.sleep", no_sleep)
    respx.get(f"{server}/.well-known/oauth-authorization-server").respond(json=METADATA)
    respx.post(METADATA["device_authorization_endpoint"]).respond(
        json={
            "device_code": "d",
            "user_code": "WXYZ-1234",
            "verification_uri": "https://tools.example.com/device",
            "expires_in": 600,
            "interval": 1,
        }
    )
    respx.post(METADATA["token_endpoint"]).respond(
        json={"access_token": "secret-token", "token_type": "Bearer", "expires_in": 600}
    )
    result = invoke(runner, "login", "--server", server)
    assert result.exit_code == 0, result.output
    assert "WXYZ-1234" in result.output
    assert "secret-token" not in result.output
    assert "system keychain" in result.output
    token = store.load(server)
    assert token is not None
    assert token.access_token == "secret-token"
    assert Settings.load().server == server
    assert invoke(runner, "logout").exit_code == 0
    assert store.load(server) is None


def test_login_requires_server(runner: CliRunner, store: CredentialStore) -> None:
    result = invoke(runner, "login")
    assert result.exit_code == 2
    assert "No papaia Studio server" in result.output


def test_version_flag(runner: CliRunner) -> None:
    result = invoke(runner, "--version")
    assert result.exit_code == 0
    assert "papaia-studio 0.2.0" in result.output


def test_dev_command_wires_runner(
    runner: CliRunner, app_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from papaia_studio_cli.dev import server as dev_server  # noqa: PLC0415

    captured: dict[str, Any] = {}

    async def fake_run(config: Any, on_reload: Callable[[], None]) -> None:
        captured["config"] = config
        on_reload()
        raise KeyboardInterrupt

    monkeypatch.setattr(dev_server, "run_dev_server", fake_run)
    monkeypatch.setattr(dev_server, "find_sdk_dist", lambda: tmp_path)
    (app_dir / "fixtures").mkdir()
    (app_dir / "fixtures" / "x.json").write_text("[]", "utf-8")
    result = invoke(runner, "dev", str(app_dir), "--port", "5000")
    assert result.exit_code == 0, result.output
    assert captured["config"].app_port == 5001
    assert "http://127.0.0.1:5000/" in result.output
    assert "Change detected" in result.output
    assert "Stopped." in result.output
    assert "must contain a JSON object" in result.output


def test_dev_requires_directory(runner: CliRunner, app_dir: Path) -> None:
    result = invoke(runner, "dev", str(app_dir / "app.js"))
    assert result.exit_code == 2


def test_module_entry_point() -> None:
    import runpy  # noqa: PLC0415
    import sys  # noqa: PLC0415

    argv = sys.argv
    sys.argv = ["papaia-studio", "--version"]
    try:
        with pytest.raises(SystemExit) as info:
            runpy.run_module("papaia_studio_cli", run_name="__main__")
    finally:
        sys.argv = argv
    assert info.value.code == 0


def test_http_client_defaults() -> None:
    from papaia_studio_cli.api import ApiClient  # noqa: PLC0415

    client = ApiClient.new_http_client()
    assert isinstance(client, httpx.AsyncClient)
    assert client.follow_redirects is False
