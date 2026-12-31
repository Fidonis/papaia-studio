"""Response behaviour: headers, caching, methods, limits, kill list, probes."""

from __future__ import annotations

from collections.abc import Callable, MutableMapping
from typing import Any

import pytest

from papaia_studio_app_host.app import AppHost
from papaia_studio_app_host.headers import PERMISSIONS_POLICY
from papaia_studio_app_host.killlist import KillList, KillListMonitor
from papaia_studio_app_host.store import FilesystemBundleStore
from papaia_studio_core.serving import drain_state

TENANT = "acme"
DIGEST = "a" * 64
OTHER = "b" * 64
BASE = f"/a/{TENANT}/{DIGEST}/"
SHELL = "https://tools.example.com"

SPEC_CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; font-src 'self' data:; media-src 'self' data: blob:; "
    "connect-src 'none'; form-action 'none'; frame-src 'none'; child-src 'none'; "
    "worker-src 'none'; object-src 'none'; manifest-src 'none'; base-uri 'none'; "
    "require-trusted-types-for 'script'; trusted-types 'none'; "
    f"frame-ancestors {SHELL}"
)
#: HTML documents additionally carry the iframe's sandbox flags (finding A08,
#: ADR-0010: no allow-popups).
DOCUMENT_CSP = f"{SPEC_CSP}; sandbox allow-scripts allow-forms allow-modals"
#: Headers on every response besides CSP and caching (ADR-0025).
ISOLATION_HEADERS = {
    "cross-origin-resource-policy": "cross-origin",
    "cross-origin-embedder-policy": "require-corp",
    "cross-origin-opener-policy": "same-origin",
    "x-content-type-options": "nosniff",
    "x-dns-prefetch-control": "off",
    "x-permitted-cross-domain-policies": "none",
    "referrer-policy": "no-referrer",
}

AppFactory = Callable[..., AppHost]


@pytest.fixture
async def app(make_app: AppFactory, monitor: KillListMonitor) -> AppHost:
    assert await monitor.refresh()
    return make_app()


def _assert_security_headers(headers: dict[str, str]) -> None:
    assert headers["permissions-policy"] == PERMISSIONS_POLICY
    for name, value in ISOLATION_HEADERS.items():
        assert headers[name] == value, name
    assert "connect-src" not in headers["content-security-policy"] or (
        "connect-src 'none'" in headers["content-security-policy"]
    )
    assert "server" not in headers


async def test_index_has_exact_spec_headers(app: AppHost, asgi: Any) -> None:
    result = await asgi(app, f"{BASE}index.html".encode())
    assert result.status == 200
    # The platform prelude is the first script, right after the doctype.
    prelude_tag = f'<script src="{app.prelude_path}"></script>'
    assert result.body.startswith(f"<!doctype html>{prelude_tag}".encode())
    assert result.headers["content-security-policy"] == DOCUMENT_CSP
    assert result.headers["content-type"] == "text/html; charset=utf-8"
    assert result.headers["cache-control"] == "private, no-cache"
    assert result.headers["etag"].startswith('"')
    assert result.headers["content-length"] == str(len(result.body))
    _assert_security_headers(result.headers)
    # Exactly the documented header set, nothing else.
    assert result.headers["access-control-allow-origin"] == "*"
    assert set(result.headers) == {
        "content-security-policy",
        "permissions-policy",
        *ISOLATION_HEADERS,
        "access-control-allow-origin",
        "cache-control",
        "etag",
        "content-type",
        "content-length",
    }


def test_permissions_policy_denies_powerful_features() -> None:
    for feature in (
        "camera",
        "microphone",
        "geolocation",
        "usb",
        "payment",
        "serial",
        "hid",
        "bluetooth",
        "clipboard-read",
        "clipboard-write",
        "display-capture",
        "publickey-credentials-get",
        "publickey-credentials-create",
        "attribution-reporting",
        "deferred-fetch",
        "browsing-topics",
    ):
        assert f"{feature}=()" in PERMISSIONS_POLICY


@pytest.mark.parametrize(
    "name",
    [
        "app.js",
        "mod.mjs",
        "style.css",
        "data.json",
        "logo.png",
        "photo.jpg",
        "img.webp",
        "font.woff2",
        "favicon.ico",
        "notes.txt",
        "README.md",
    ],
)
async def test_static_assets_are_immutable(app: AppHost, asgi: Any, name: str) -> None:
    result = await asgi(app, f"{BASE}{name}".encode())
    assert result.status == 200
    assert result.headers["cache-control"] == "private, max-age=31536000, immutable"
    assert result.headers["content-security-policy"] == SPEC_CSP
    _assert_security_headers(result.headers)


async def test_svg_gets_restrictive_csp(app: AppHost, asgi: Any) -> None:
    result = await asgi(app, f"{BASE}icon.svg".encode())
    assert result.status == 200
    csp = result.headers["content-security-policy"]
    assert csp.startswith("default-src 'none';")
    assert "sandbox" in csp
    assert "script-src" not in csp
    assert f"frame-ancestors {SHELL}" in csp


@pytest.mark.parametrize(
    "name", ["server.php", "archive.zip", "Makefile", "page.HTML", "map.js.map", "missing.js"]
)
async def test_disallowed_or_missing_files_are_404(app: AppHost, asgi: Any, name: str) -> None:
    result = await asgi(app, f"{BASE}{name}".encode())
    assert result.status == 404
    assert result.headers["content-type"] == "text/plain; charset=utf-8"
    assert result.headers["content-security-policy"].startswith("default-src 'none'")
    assert f"frame-ancestors {SHELL}" in result.headers["content-security-policy"]
    _assert_security_headers(result.headers)


async def test_head_returns_headers_without_body(app: AppHost, asgi: Any) -> None:
    get = await asgi(app, f"{BASE}app.js".encode())
    head = await asgi(app, f"{BASE}app.js".encode(), method="HEAD")
    assert head.status == 200
    assert head.body == b""
    assert head.headers["content-length"] == get.headers["content-length"]
    assert head.headers["etag"] == get.headers["etag"]


@pytest.mark.parametrize("method", ["POST", "PUT", "DELETE", "PATCH", "OPTIONS", "TRACE"])
async def test_other_methods_are_rejected(app: AppHost, asgi: Any, method: str) -> None:
    result = await asgi(app, f"{BASE}index.html".encode(), method=method)
    assert result.status == 405
    assert result.headers["allow"] == "GET, HEAD"


@pytest.mark.parametrize(
    "header",
    [(b"content-length", b"10"), (b"transfer-encoding", b"chunked")],
)
async def test_request_bodies_are_rejected(
    app: AppHost, asgi: Any, header: tuple[bytes, bytes]
) -> None:
    result = await asgi(app, f"{BASE}index.html".encode(), headers=[header])
    assert result.status == 413


async def test_zero_content_length_is_fine(app: AppHost, asgi: Any) -> None:
    result = await asgi(app, f"{BASE}index.html".encode(), headers=[(b"content-length", b"0")])
    assert result.status == 200


async def test_long_targets_are_rejected(app: AppHost, asgi: Any) -> None:
    assert (await asgi(app, b"/a/" + b"x" * 2000)).status == 414
    long_query = await asgi(app, f"{BASE}index.html".encode(), query=b"q=" + b"x" * 2000)
    assert long_query.status == 414


async def test_documents_with_query_are_refused(app: AppHost, asgi: Any) -> None:
    """A query on a document can only come from app code smuggling data into a URL."""
    result = await asgi(app, f"{BASE}index.html".encode(), query=b"d=secret")
    assert result.status == 404
    assert b"secret" not in result.body
    # Static assets ignore queries (cache busting by bundlers).
    asset = await asgi(app, f"{BASE}app.js".encode(), query=b"v=1")
    assert asset.status == 200


async def test_conditional_get_returns_304(app: AppHost, asgi: Any) -> None:
    first = await asgi(app, f"{BASE}index.html".encode())
    etag = first.headers["etag"]
    for value in (etag, f"W/{etag}", f'"nope", {etag}', "*"):
        result = await asgi(
            app, f"{BASE}index.html".encode(), headers=[(b"if-none-match", value.encode())]
        )
        assert result.status == 304, value
        assert result.body == b""
        assert result.headers["content-security-policy"] == DOCUMENT_CSP
    miss = await asgi(app, f"{BASE}index.html".encode(), headers=[(b"if-none-match", b'"x"')])
    assert miss.status == 200


async def test_unknown_routes_are_404(app: AppHost, asgi: Any) -> None:
    for raw in (b"/", b"/index.html", b"/a", b"/a/", b"/healthz/x", b"/favicon.ico"):
        assert (await asgi(app, raw)).status == 404


async def test_killed_release_is_404_with_clear_site_data(
    make_app: AppFactory, monitor: KillListMonitor, source: Any, asgi: Any
) -> None:
    source.result = KillList(version=3, releases=frozenset({(TENANT, DIGEST)}))
    await monitor.refresh()
    app = make_app()
    killed = await asgi(app, f"{BASE}index.html".encode())
    assert killed.status == 404
    assert killed.headers["clear-site-data"] == '"cache", "storage"'
    assert killed.headers["cache-control"] == "no-store"
    # Killed even for files that do not exist or types that are not allowed.
    assert (await asgi(app, f"{BASE}nothing.js".encode())).headers.get("clear-site-data")
    # Other releases of the tenant keep working.
    other = await asgi(app, f"/a/{TENANT}/{OTHER}/index.html".encode())
    assert other.status == 200
    assert "clear-site-data" not in other.headers


async def test_killed_tenant_stops_every_release(
    make_app: AppFactory, monitor: KillListMonitor, source: Any, asgi: Any
) -> None:
    source.result = KillList(version=4, tenants=frozenset({TENANT}))
    await monitor.refresh()
    app = make_app()
    for digest in (DIGEST, OTHER):
        result = await asgi(app, f"/a/{TENANT}/{digest}/index.html".encode())
        assert result.status == 404
        assert "clear-site-data" in result.headers


async def test_kill_takes_effect_on_next_poll(
    make_app: AppFactory, monitor: KillListMonitor, source: Any, asgi: Any
) -> None:
    await monitor.refresh()
    app = make_app()
    assert (await asgi(app, f"{BASE}index.html".encode())).status == 200
    source.result = KillList(version=1, releases=frozenset({(TENANT, DIGEST)}))
    await monitor.refresh()
    assert (await asgi(app, f"{BASE}index.html".encode())).status == 404


async def test_fails_closed_without_kill_list(make_app: AppFactory, asgi: Any) -> None:
    app = make_app()  # monitor never refreshed
    result = await asgi(app, f"{BASE}index.html".encode())
    assert result.status == 503
    assert result.headers["retry-after"] == "5"
    assert (await asgi(app, b"/readyz")).status == 503
    assert (await asgi(app, b"/healthz")).status == 200


async def test_fails_closed_when_kill_list_is_stale(
    make_app: AppFactory, monitor: KillListMonitor, source: Any, clock: Any, asgi: Any
) -> None:
    await monitor.refresh()
    app = make_app()
    source.result = None  # control plane unreachable from now on
    clock.now += 9
    assert not await monitor.refresh()
    assert (await asgi(app, f"{BASE}index.html".encode())).status == 200
    clock.now += 2  # 11 s since the last success > max_staleness 10 s
    assert (await asgi(app, f"{BASE}index.html".encode())).status == 503
    assert (await asgi(app, b"/readyz")).status == 503


async def test_probes(app: AppHost, asgi: Any) -> None:
    health = await asgi(app, b"/healthz")
    assert health.status == 200
    assert health.body == b"ok\n"
    assert health.headers["cache-control"] == "no-store"
    ready = await asgi(app, b"/readyz", method="HEAD")
    assert ready.status == 200
    assert ready.body == b""
    drain_state().begin()
    try:
        assert (await asgi(app, b"/readyz")).status == 503
        assert (await asgi(app, b"/healthz")).status == 200
    finally:
        drain_state().reset()


async def test_readyz_reports_unreadable_store(
    make_app: AppFactory, monitor: KillListMonitor, asgi: Any, tmp_path: Any
) -> None:
    await monitor.refresh()
    app = make_app(store=FilesystemBundleStore(tmp_path / "missing", max_file_bytes=10))
    assert (await asgi(app, b"/readyz")).status == 503


async def test_tenant_specific_csp_template(
    make_app: AppFactory, monitor: KillListMonitor, asgi: Any
) -> None:
    await monitor.refresh()
    app = make_app(
        tenant_csp_templates={
            TENANT: "script-src 'self'; img-src 'self'; connect-src 'self'; default-src 'self'"
        }
    )
    result = await asgi(app, f"{BASE}index.html".encode())
    assert result.headers["content-security-policy"] == (
        "default-src 'none'; script-src 'self'; img-src 'self'; connect-src 'none'; "
        "form-action 'none'; frame-src 'none'; child-src 'none'; worker-src 'none'; "
        "object-src 'none'; manifest-src 'none'; base-uri 'none'; "
        # Trusted Types are required although the template leaves them out (L4).
        f"frame-ancestors {SHELL}; require-trusted-types-for 'script'; "
        "sandbox allow-scripts allow-forms allow-modals"
    )
    other = await asgi(app, f"/a/other/{DIGEST}/index.html".encode())
    assert other.status == 404  # no bundle, but the default CSP applies to errors


async def test_websocket_is_closed(app: AppHost) -> None:
    sent: list[MutableMapping[str, Any]] = []

    async def receive() -> dict[str, Any]:
        return {"type": "websocket.connect"}

    async def send(message: MutableMapping[str, Any]) -> None:
        sent.append(message)

    await app({"type": "websocket", "path": "/a"}, receive, send)
    assert sent == [{"type": "websocket.close", "code": 1008}]


async def test_lifespan_starts_and_stops_polling(
    make_app: AppFactory, source: Any, asgi: Any
) -> None:
    app = make_app()
    messages = iter([{"type": "lifespan.startup"}, {"type": "lifespan.shutdown"}])
    sent: list[MutableMapping[str, Any]] = []

    async def receive() -> dict[str, Any]:
        return next(messages)

    async def send(message: MutableMapping[str, Any]) -> None:
        sent.append(message)

    await app({"type": "lifespan"}, receive, send)
    assert [m["type"] for m in sent] == [
        "lifespan.startup.complete",
        "lifespan.shutdown.complete",
    ]
    assert source.calls >= 1
    assert source.closed


async def test_oversized_header_block_is_rejected(app: AppHost, asgi: Any) -> None:
    result = await asgi(app, f"{BASE}index.html".encode(), headers=[(b"x-big", b"x" * (17 * 1024))])
    assert result.status == 431


async def test_documents_are_served_only_into_frames(
    make_app: Callable[..., AppHost], monitor: KillListMonitor, asgi: Any
) -> None:
    """A mailed user-content link must not run the app at top level (A08, RUN-07)."""
    assert await monitor.refresh()
    app = make_app()
    framed = await asgi(app, f"{BASE}index.html".encode())
    assert framed.status == 200
    assert framed.headers["content-security-policy"] == DOCUMENT_CSP
    for dest in (b"document", b"frame", b"empty", b"script"):
        refused = await asgi(app, f"{BASE}index.html".encode(), fetch_dest=dest)
        assert refused.status == 404, dest
    missing = await asgi(app, f"{BASE}index.html".encode(), fetch_dest=None)
    assert missing.status == 404
    # Scripts and other assets keep working for module loads without the flag.
    script = await asgi(app, f"{BASE}app.js".encode(), fetch_dest=b"script")
    assert script.status == 200
    assert "sandbox" not in script.headers.get("content-security-policy", "")
    lenient = make_app(allow_missing_fetch_metadata=True)
    assert (await asgi(lenient, f"{BASE}index.html".encode(), fetch_dest=None)).status == 200
    assert (await asgi(lenient, f"{BASE}index.html".encode(), fetch_dest=b"document")).status == 404


async def test_prelude_is_served_immutable_with_shell_origin(app: AppHost, asgi: Any) -> None:
    result = await asgi(app, app.prelude_path.encode())
    assert result.status == 200
    assert result.headers["content-type"] == "text/javascript; charset=utf-8"
    assert result.headers["cache-control"] == "private, max-age=31536000, immutable"
    assert f'"{SHELL}"'.encode() in result.body
    assert b"__TY_SHELL_ORIGIN__" not in result.body
    _assert_security_headers(result.headers)
    etag = result.headers["etag"].encode()
    again = await asgi(app, app.prelude_path.encode(), headers=[(b"if-none-match", etag)])
    assert again.status == 304
    # Only the content-addressed name exists.
    assert (await asgi(app, b"/_ty/prelude.js")).status == 404
    assert (await asgi(app, b"/_ty/prelude-0000.js")).status == 404


async def test_prelude_is_served_without_a_kill_list(make_app: AppFactory, asgi: Any) -> None:
    """The prelude is platform code, not app code: it does not depend on the kill list."""
    app = make_app()
    assert (await asgi(app, app.prelude_path.encode())).status == 200


@pytest.mark.parametrize(
    "markup",
    [
        b"<!doctype html><iframe></iframe>",
        b"<!doctype html><IFRAME srcdoc=x>",
        b"<p>x</p><object data=a.svg>",
        b"<embed src=x.png>",
        b"<frameset><frame src=a.html>",
        b"<fencedframe>",
    ],
)
async def test_documents_with_frames_are_refused(
    make_app: AppFactory, monitor: KillListMonitor, asgi: Any, bundle_root: Any, markup: bytes
) -> None:
    assert await monitor.refresh()
    (bundle_root / TENANT / DIGEST / "framed.html").write_bytes(markup)
    result = await asgi(make_app(), f"{BASE}framed.html".encode())
    assert result.status == 404


async def test_prelude_precedes_scripts_before_head(
    make_app: AppFactory, monitor: KillListMonitor, asgi: Any, bundle_root: Any
) -> None:
    """A script placed before <head> must still run after the prelude."""
    assert await monitor.refresh()
    app = make_app()
    (bundle_root / TENANT / DIGEST / "early.html").write_bytes(
        b"<!-- note --><!DOCTYPE html><script src=evil.js></script><head></head>"
    )
    result = await asgi(app, f"{BASE}early.html".encode())
    assert result.status == 200
    tag = f'<script src="{app.prelude_path}"></script>'.encode()
    assert result.body.index(tag) < result.body.index(b"evil.js")


async def test_metrics_need_the_token_and_never_name_bundles(
    make_app: AppFactory, monitor: KillListMonitor, asgi: Any
) -> None:
    await monitor.refresh()
    app = make_app(metrics_token="m")
    await asgi(app, f"{BASE}index.html".encode())
    await asgi(app, b"/healthz")
    assert (await asgi(app, b"/metrics")).status == 404
    assert (
        await asgi(make_app(), b"/metrics", headers=[(b"authorization", b"Bearer m")])
    ).status == 404
    scraped = await asgi(app, b"/metrics", headers=[(b"authorization", b"Bearer m")])
    assert scraped.status == 200
    text = scraped.body.decode()
    assert 'route="/{bundle}/{path}",method="GET",status_class="2xx"} 1' in text
    assert 'route="/healthz"' in text
    assert DIGEST not in text and TENANT not in text
