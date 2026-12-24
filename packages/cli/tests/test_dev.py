"""Local development runner: headers, file serving, fixtures, hot reload stream."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from collections.abc import AsyncGenerator, Callable
from contextlib import suppress
from pathlib import Path
from typing import Any

import httpx
import pytest
from starlette.testclient import TestClient

from papaia_studio_cli.dev import server as dev_server
from papaia_studio_cli.dev.fixtures import load_dev_state
from papaia_studio_cli.dev.headers import (
    APP_CSP_TEMPLATE,
    PERMISSIONS_POLICY,
    SANDBOX_TOKENS,
    app_headers,
    shell_headers,
)
from papaia_studio_cli.dev.server import (
    DevServerConfig,
    ReloadHub,
    create_app_origin,
    create_dispatcher,
    create_shell_origin,
    find_sdk_dist,
)
from papaia_studio_cli.errors import CliError
from papaia_studio_core.checks.runtime import prelude_path

SPEC_CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; font-src 'self' data:; media-src 'self' data: blob:; "
    "connect-src 'none'; form-action 'none'; frame-ancestors http://127.0.0.1:4870; "
    "frame-src 'none'; child-src 'none'; worker-src 'none'; object-src 'none'; "
    "manifest-src 'none'; base-uri 'none'; require-trusted-types-for 'script'; "
    "trusted-types 'none'"
)


def _directives(policy: str) -> dict[str, str]:
    return {
        part.split(" ", 1)[0]: part.split(" ", 1)[1] if " " in part else ""
        for part in (p.strip() for p in policy.split(";"))
        if part
    }


@pytest.fixture
def sdk_dist(tmp_path: Path) -> Path:
    dist = tmp_path / "sdk-dist"
    (dist / "bridge").mkdir(parents=True)
    (dist / "mock").mkdir()
    (dist / "bridge" / "index.js").write_text("export const createBridge = 1;\n", "utf-8")
    (dist / "mock" / "index.js").write_text("export const createMockTransport = 1;\n", "utf-8")
    (dist / "index.d.ts").write_text("export {};\n", "utf-8")
    return dist


@pytest.fixture
def config(app_dir: Path, sdk_dist: Path) -> DevServerConfig:
    return DevServerConfig(app_dir=app_dir, sdk_dist=sdk_dist, shell_port=4870, app_port=4871)


# -- headers --------------------------------------------------
def test_app_csp_matches_spec_directive_by_directive() -> None:
    headers = app_headers("http://127.0.0.1:4870")
    assert headers["access-control-allow-origin"] == "*"
    assert _directives(headers["content-security-policy"]) == _directives(SPEC_CSP)
    assert headers["cross-origin-resource-policy"] == "cross-origin"
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["referrer-policy"] == "no-referrer"
    assert "camera=()" in headers["permissions-policy"]
    assert SANDBOX_TOKENS == ("allow-scripts", "allow-forms", "allow-modals")


def test_headers_identical_to_app_host_when_installed() -> None:
    csp = pytest.importorskip("papaia_studio_app_host.csp")
    host_headers = pytest.importorskip("papaia_studio_app_host.headers")
    assert csp.DEFAULT_TEMPLATE == APP_CSP_TEMPLATE
    assert host_headers.PERMISSIONS_POLICY == PERMISSIONS_POLICY
    host = dict(host_headers.security_headers("x", bundle=True))
    dev = app_headers("http://127.0.0.1:4870")
    for name, value in host.items():
        if name != "content-security-policy":
            assert dev[name] == value, name


def test_shell_csp_frames_only_the_app_origin() -> None:
    directives = _directives(shell_headers("http://127.0.0.1:4871")["content-security-policy"])
    assert directives["frame-src"] == "http://127.0.0.1:4871"
    assert directives["script-src"] == "'self'"
    assert directives["frame-ancestors"] == "'none'"


# -- app origin --------------------------------------------------
def test_app_origin_serves_files_with_production_headers(config: DevServerConfig) -> None:
    client = TestClient(create_app_origin(config))
    response = client.get("/app.js")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/javascript")
    assert "connect-src 'none'" in response.headers["content-security-policy"]
    root = client.get("/")
    assert "<!doctype html>" in root.text
    # Documents get the prelude first and the sandbox flags in their CSP.
    prelude = prelude_path(config.shell_origin)
    assert root.text.index(f'<script src="{prelude}">') < root.text.index("app.js")
    assert root.headers["content-security-policy"].endswith(
        "sandbox allow-scripts allow-forms allow-modals"
    )
    script = client.get(prelude)
    assert script.status_code == 200
    assert config.shell_origin in script.text


@pytest.mark.parametrize(
    "path",
    ["/../secret.txt", "/%2e%2e/secret.txt", "/.env", "/sub/.git/config", "/missing.js", "/sub"],
)
def test_app_origin_blocks_traversal_hidden_and_missing(
    config: DevServerConfig, tmp_path: Path, path: str
) -> None:
    (tmp_path / "secret.txt").write_text("secret", "utf-8")
    (config.app_dir / ".env").write_text("TOKEN=x", "utf-8")
    (config.app_dir / "sub" / ".git").mkdir(parents=True)
    (config.app_dir / "sub" / ".git" / "config").write_text("x", "utf-8")
    response = TestClient(create_app_origin(config)).get(path)
    assert response.status_code == 404
    assert "frame-ancestors" in response.headers["content-security-policy"]
    assert "secret" not in response.text


def test_app_origin_refuses_symlinks(config: DevServerConfig, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "x.js").write_text("leak", "utf-8")
    os.symlink(outside, config.app_dir / "linked")
    os.symlink(outside / "x.js", config.app_dir / "file.js")
    client = TestClient(create_app_origin(config))
    assert client.get("/linked/x.js").status_code == 404
    assert client.get("/file.js").status_code == 404


def test_unreadable_file_is_not_found(
    config: DevServerConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(_: Path) -> bytes:
        raise PermissionError("denied")

    monkeypatch.setattr(Path, "read_bytes", fail)
    assert TestClient(create_app_origin(config)).get("/app.js").status_code == 404


def test_content_types() -> None:
    assert dev_server._content_type("a.png") == "image/png"
    assert dev_server._content_type("a.unknownext") == "application/octet-stream"
    assert dev_server._content_type("A.CSS").startswith("text/css")


# -- shell origin --------------------------------------------------
def test_shell_page_and_assets(config: DevServerConfig) -> None:
    client = TestClient(create_shell_origin(config))
    page = client.get("/")
    assert page.status_code == 200
    assert 'data-sandbox="allow-scripts allow-forms allow-modals"' in page.text
    assert 'src="/_dev/static/shell.js"' in page.text
    assert "<script>" not in page.text  # no inline scripts on the shell either
    assert "Purchase requests" in page.text
    assert client.get("/a/purchase-requests/orders/7").status_code == 200
    assert "createBridge" in client.get("/_dev/static/shell.js").text
    assert client.get("/_dev/static/shell.css").status_code == 200
    assert client.get("/_dev/static/other.js").status_code == 404
    assert client.get("/_sdk/bridge/index.js").status_code == 200
    assert client.get("/_sdk/index.d.ts").status_code == 404
    assert client.get("/_sdk/../secret.js").status_code == 404
    assert client.get("/_sdk/nothing.js").status_code == 404
    missing = client.get("/favicon.ico")
    assert missing.status_code == 404
    assert "frame-ancestors 'none'" in missing.headers["content-security-policy"]


def test_shell_config_contains_scopes_fixtures_and_problems(
    config: DevServerConfig,
) -> None:
    fixtures = config.app_dir / "fixtures"
    fixtures.mkdir()
    (fixtures / "a.json").write_text(
        json.dumps({"data": {"erp/get": {"result": 1}}, "store": {"requests": [{"id": "1"}]}}),
        "utf-8",
    )
    (fixtures / "b.json").write_text(
        json.dumps({"data": {"erp/list": {"result": []}}, "latencyMs": 5}), "utf-8"
    )
    (fixtures / "c.json").write_text("[]", "utf-8")
    (fixtures / "d.json").write_text("{broken", "utf-8")
    data = TestClient(create_shell_origin(config)).get("/_dev/config.json").json()
    assert data["app_origin"] == "http://127.0.0.1:4871"
    assert data["entry"] == "index.html"
    assert data["scopes"] == ["store:requests"]
    assert data["app"]["slug"] == "purchase-requests"
    assert set(data["fixtures"]["data"]) == {"erp/get", "erp/list"}
    assert data["fixtures"]["store"]["requests"] == [{"id": "1"}]
    # The mock refuses figures over a wrong column as the gateway does (ADR-0096).
    assert "decimal" in data["fixtures"]["columns"]["requests"].values()
    assert data["fixtures"]["latencyMs"] == 5
    assert any("c.json" in p and "object" in p for p in data["problems"])
    assert any("d.json" in p and "line 1" in p for p in data["problems"])


def test_dev_state_without_manifest_and_with_recorded(tmp_path: Path) -> None:
    app = tmp_path / "bare"
    app.mkdir()
    recorded = tmp_path / "recorded.json"
    recorded.write_text(json.dumps({"views": {"v": {"result": 1}}}), "utf-8")
    state = load_dev_state(app, recorded)
    assert state.entry == "index.html"
    assert state.fixtures == {"views": {"v": {"result": 1}}}
    assert "missing" in state.problems[0]
    config = state.to_config("http://127.0.0.1:1")
    assert config["app"]["slug"] == "app"
    assert config["scopes"] == []


def test_dev_state_reports_invalid_manifest_and_bad_fixture_files(
    tmp_path: Path, make_app: Callable[..., Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    app = make_app(
        tmp_path / "x", {"papaia-studio.yaml": "apiVersion: papaia-studio/v1\nkind: App\n"}
    )
    fixtures = app / "fixtures"
    fixtures.mkdir()
    os.symlink(tmp_path / "nowhere.json", fixtures / "link.json")
    (fixtures / "bin.json").write_bytes(b"\xff\xfe\x00")
    state = load_dev_state(app, tmp_path / "missing.json")
    text = " ".join(state.problems)
    assert "not valid" in text
    assert "link.json: not a regular file" in text
    assert "bin.json: cannot be read" in text
    assert "missing.json: not a regular file" in text
    monkeypatch.setattr("papaia_studio_cli.dev.fixtures.MAX_FIXTURE_BYTES", 1)
    (fixtures / "bin.json").write_text("{}", "utf-8")
    assert any("larger than" in p for p in load_dev_state(app).problems)


def test_dev_state_unreadable_manifest(tmp_path: Path) -> None:
    app = tmp_path / "x"
    app.mkdir()
    (app / "papaia-studio.yaml").write_bytes(b"\xff\xfe")
    assert "cannot be read" in load_dev_state(app).problems[0]


# -- dispatcher and reload --------------------------------------------------
async def test_dispatcher_routes_by_local_port(config: DevServerConfig) -> None:
    dispatch = create_dispatcher(config)
    for port, marker in ((4871, "connect-src 'none'"), (4870, "frame-src")):
        transport = httpx.ASGITransport(app=dispatch, client=("127.0.0.1", 5000))
        async with httpx.AsyncClient(
            transport=transport, base_url=f"http://127.0.0.1:{port}"
        ) as client:
            response = await client.get("/index.html" if port == 4871 else "/")
        assert marker in response.headers["content-security-policy"], port


async def test_reload_hub_streams_events() -> None:
    hub = ReloadHub()
    stream = hub.stream(heartbeat=0.01)
    assert await anext(stream) == "retry: 1000\n\n"
    assert await anext(stream) == ": heartbeat\n\n"
    assert hub.subscriber_count == 1
    hub.publish("change")
    event = await anext(stream)
    assert event.startswith("event: reload\ndata: ")
    assert json.loads(event.split("data: ", 1)[1])["generation"] == 1
    hub.close()
    with pytest.raises(StopAsyncIteration):
        await anext(stream)
    assert hub.subscriber_count == 0


async def test_reload_hub_drops_events_for_slow_subscribers() -> None:
    hub = ReloadHub()
    stream = hub.stream(heartbeat=10)
    assert isinstance(stream, AsyncGenerator)
    await anext(stream)
    for _ in range(40):
        hub.publish()
    hub.close()  # queue is full: the close marker is dropped too, which must not raise
    assert hub.generation == 40
    await stream.aclose()


def test_shell_event_stream_endpoint(config: DevServerConfig) -> None:
    async def finite(heartbeat: float = 0) -> Any:
        yield "retry: 1000\n\n"

    config.hub.stream = finite  # type: ignore[method-assign]
    response = TestClient(create_shell_origin(config)).get("/_dev/events")
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.text == "retry: 1000\n\n"


# -- SDK discovery and sockets --------------------------------------------------
def test_find_sdk_dist(monkeypatch: pytest.MonkeyPatch, sdk_dist: Path, tmp_path: Path) -> None:
    monkeypatch.setenv("PAPAIA_STUDIO_SDK_DIST", str(sdk_dist))
    assert find_sdk_dist() == sdk_dist
    monkeypatch.setenv("PAPAIA_STUDIO_SDK_DIST", str(tmp_path / "nothing"))
    monkeypatch.setattr(dev_server, "__file__", str(tmp_path / "a" / "b" / "server.py"))
    with pytest.raises(CliError, match="SDK build was not found"):
        find_sdk_dist()


def test_bind_reports_busy_port() -> None:
    sock = dev_server._bind(0)
    try:
        port = sock.getsockname()[1]
        with pytest.raises(CliError, match=f"Port {port}"):
            dev_server._bind(port)
    finally:
        sock.close()


async def test_run_dev_server_starts_and_stops(
    config: DevServerConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Start the real server on free ports, fetch both origins, then shut down."""
    probe = [dev_server._bind(0), dev_server._bind(0)]
    config.shell_port, config.app_port = (s.getsockname()[1] for s in probe)
    for sock in probe:
        sock.close()
    reloaded = asyncio.Event()
    task = asyncio.create_task(dev_server.run_dev_server(config, reloaded.set))
    async with httpx.AsyncClient() as client:
        for _ in range(100):
            try:
                shell = await client.get(f"{config.shell_origin}/")
                break
            except httpx.ConnectError:
                await asyncio.sleep(0.05)
        app = await client.get(f"{config.app_origin}/app.js")
        assert shell.status_code == 200
        assert "connect-src 'none'" in app.headers["content-security-policy"]
        # The origins answer only once the watch is registered, so the first
        # change must be detected. Linux (inotify) reports it within
        # milliseconds. macOS (FSEvents) batches events with seconds of latency
        # under load and may drop them; there every further attempt is another
        # real change of the served file.
        attempts = 6 if sys.platform == "darwin" else 1
        answer = 42
        for _ in range(attempts):
            answer += 1
            (config.app_dir / "app.js").write_text(f"export const answer = {answer};\n", "utf-8")
            with suppress(TimeoutError):
                await asyncio.wait_for(reloaded.wait(), timeout=5)
                break
        assert reloaded.is_set(), "file-watch reload not detected"
        assert config.hub.generation >= 1
        changed = await client.get(f"{config.app_origin}/app.js")
        assert f"answer = {answer};" in changed.text
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


@pytest.mark.parametrize("failure", [OSError("inotify watch limit reached"), None])
async def test_run_dev_server_does_not_serve_without_a_watch(
    config: DevServerConfig, monkeypatch: pytest.MonkeyPatch, failure: OSError | None
) -> None:
    """A watcher that ends before it watches stops the server before it answers."""

    async def broken(*_: object) -> None:
        if failure is not None:
            raise failure

    monkeypatch.setattr(dev_server, "_watch", broken)
    config.shell_port = config.app_port = 0  # any free port
    expected = OSError if failure is not None else CliError
    with pytest.raises(expected):
        await dev_server.run_dev_server(config, lambda: None)
