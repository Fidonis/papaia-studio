"""Path parsing and traversal protection, at the parser and through the app."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from papaia_studio_app_host.app import AppHost
from papaia_studio_app_host.content import (
    MAX_PATH_SEGMENTS,
    MAX_RAW_PATH_LENGTH,
    content_type_for,
    parse_bundle_path,
)

DIGEST = "a" * 64
BASE = f"/a/acme/{DIGEST}/"


def test_parses_valid_path() -> None:
    parsed = parse_bundle_path(f"{BASE}assets/deep/x.js".encode())
    assert parsed is not None
    assert parsed.tenant == "acme"
    assert parsed.digest == DIGEST
    assert parsed.file_path == "assets/deep/x.js"


TRAVERSAL = [
    # plain dot segments
    f"{BASE}../{'b' * 64}/index.html",
    f"{BASE}./index.html",
    f"{BASE}sub/../index.html",
    f"/a/acme/{DIGEST}/../../../etc/passwd",
    "/a/../etc/passwd",
    # percent-encoded and double-encoded
    f"{BASE}%2e%2e/index.html",
    f"{BASE}%2E%2E%2Findex.html",
    f"{BASE}..%2findex.html",
    f"{BASE}%252e%252e/index.html",
    f"{BASE}index%2ehtml",
    f"{BASE}sub%2finner.js",
    f"{BASE}%00index.html",
    # overlong UTF-8 and full-width / Unicode look-alikes, encoded
    f"{BASE}%c0%ae%c0%ae/index.html",
    f"{BASE}%ef%bc%8e%ef%bc%8e/index.html",
    f"{BASE}%e2%80%a4%e2%80%a4/index.html",
    # separators and absolute forms
    f"{BASE}sub\\..\\index.html",
    f"{BASE}/index.html",
    f"{BASE}sub//inner.js",
    f"{BASE}",
    f"/a/acme/{DIGEST}",
    "//a/acme/x/index.html",
    # hidden files
    f"{BASE}.hidden.js",
    f"{BASE}sub/.x.js",
    # malformed tenant and digest
    f"/a/ACME!/{DIGEST}/index.html",
    f"/a/-acme/{DIGEST}/index.html",
    f"/a/acme/{'A' * 64}/index.html",
    f"/a/acme/{'a' * 63}/index.html",
    "/a/acme/latest/index.html",
    "/b/acme/" + DIGEST + "/index.html",
    "/A/acme/" + DIGEST + "/index.html",
]


@pytest.mark.parametrize("raw", TRAVERSAL)
def test_parser_rejects_traversal_and_malformed(raw: str) -> None:
    assert parse_bundle_path(raw.encode("ascii")) is None


@pytest.mark.parametrize(
    "raw",
    [
        f"{BASE}．．/index.html".encode(),  # full-width dots as raw UTF-8
        f"{BASE}indéx.html".encode(),  # combining character
        BASE.encode() + b"\xc0\xae\xc0\xae/index.html",  # overlong raw bytes
        BASE.encode() + b"index.html\x00.png",
    ],
)
def test_parser_rejects_non_ascii_raw_bytes(raw: bytes) -> None:
    assert parse_bundle_path(raw) is None


def test_parser_limits_length_and_depth() -> None:
    long = (BASE + "x" * MAX_RAW_PATH_LENGTH + ".js").encode()
    assert parse_bundle_path(long) is None
    deep = (BASE + "d/" * MAX_PATH_SEGMENTS + "x.js").encode()
    assert parse_bundle_path(deep) is None
    ok = (BASE + "d/" * (MAX_PATH_SEGMENTS - 1) + "x.js").encode()
    assert parse_bundle_path(ok) is not None


@pytest.mark.parametrize("raw", TRAVERSAL)
async def test_app_answers_404_for_traversal(
    make_app: Callable[..., AppHost], asgi: Any, monitor: Any, raw: str
) -> None:
    await monitor.refresh()
    result = await asgi(make_app(), raw.encode("ascii"))
    assert result.status == 404
    assert b"SECRET" not in result.body
    assert result.headers["cache-control"] == "no-store"


async def test_symlinks_are_never_followed(
    make_app: Callable[..., AppHost], asgi: Any, monitor: Any
) -> None:
    await monitor.refresh()
    app = make_app()
    for raw in (f"{BASE}link.txt", f"{BASE}linkdir/inner.js", f"/a/acme/{'c' * 64}/secret.txt"):
        result = await asgi(app, raw.encode())
        assert result.status == 404, raw
        assert b"SECRET" not in result.body
    # The real file behind the directory symlink is served via its real path.
    assert (await asgi(app, f"{BASE}sub/inner.js".encode())).status == 200


async def test_directories_are_not_listed(
    make_app: Callable[..., AppHost], asgi: Any, monitor: Any
) -> None:
    await monitor.refresh()
    app = make_app()
    for raw in (f"{BASE}emptydir.js", f"{BASE}assets", f"{BASE}sub/"):
        assert (await asgi(app, raw.encode())).status == 404


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("index.html", "text/html; charset=utf-8"),
        ("a.js", "text/javascript; charset=utf-8"),
        ("a.mjs", "text/javascript; charset=utf-8"),
        ("a.css", "text/css; charset=utf-8"),
        ("a.json", "application/json"),
        ("a.svg", "image/svg+xml"),
        ("a.png", "image/png"),
        ("a.jpg", "image/jpeg"),
        ("a.jpeg", "image/jpeg"),
        ("a.webp", "image/webp"),
        ("a.woff2", "font/woff2"),
        ("a.ico", "image/vnd.microsoft.icon"),
        ("a.txt", "text/plain; charset=utf-8"),
        ("a.md", "text/markdown; charset=utf-8"),
    ],
)
def test_content_type_allowlist(path: str, expected: str) -> None:
    content_type = content_type_for(path)
    assert content_type is not None
    assert content_type.media_type == expected


@pytest.mark.parametrize(
    "path",
    ["a.php", "a.zip", "Makefile", "a.HTML", "a.js.map", "a.wasm", "a.xml", "a.htm", "a.", "a"],
)
def test_content_type_denies_everything_else(path: str) -> None:
    assert content_type_for(path) is None


@pytest.mark.parametrize(
    "file",
    [
        "vendor/preact@10.24.3/preact.module.js",
        "vendor/chart.js@4.4.4/chart.umd.js",
        "vendor/@picocss/pico@2.0.6/pico.min.css",
    ],
)
def test_parser_accepts_vetted_library_folders(file: str) -> None:
    parsed = parse_bundle_path(f"{BASE}{file}".encode("ascii"))
    assert parsed is not None
    assert parsed.file_path == file


@pytest.mark.parametrize(
    "file",
    [
        "preact@10.24.3/preact.module.js",  # not under vendor/
        "vendor/preact@10.24.3",  # a folder, not a file
        "vendor/preact@latest/preact.module.js",  # no exact version
        "vendor/x/preact@10.24.3/preact.module.js",  # not directly under vendor/
        "vendor/preact@10.24.3/sub@1.0.0/a.js",  # only the library folder may carry "@"
        "vendor/@scope/a.js",  # a scope needs a library folder
        "vendor/@scope@1.0.0/a.js",
        "vendor/..@1.0.0/a.js",
        "vendor/preact@10.24.3/@x.js",
    ],
)
def test_parser_keeps_at_sign_out_of_other_segments(file: str) -> None:
    assert parse_bundle_path(f"{BASE}{file}".encode("ascii")) is None
