"""Kill list parsing, sources and the freshness rules of the monitor."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from papaia_studio_app_host.killlist import (
    MAX_DOCUMENT_BYTES,
    FileKillListSource,
    HttpKillListSource,
    KillList,
    KillListError,
    KillListMonitor,
    parse_kill_list,
)

DIGEST = "d" * 64


def test_parse_valid_document() -> None:
    killed = parse_kill_list(
        {"version": 7, "tenants": ["t1"], "releases": [{"tenant": "t2", "digest": DIGEST}]}
    )
    assert killed.version == 7
    assert killed.is_killed("t1", "e" * 64)
    assert killed.is_killed("t2", DIGEST)
    assert not killed.is_killed("t2", "e" * 64)


@pytest.mark.parametrize(
    "document",
    [
        [],
        {"version": -1},
        {"version": True},
        {"version": "1"},
        {"tenants": []},
        {"version": 1, "extra": 1},
        {"version": 1, "tenants": "t1"},
        {"version": 1, "tenants": ["bad tenant"]},
        {"version": 1, "tenants": [1]},
        {"version": 1, "releases": {}},
        {"version": 1, "releases": [{"tenant": "t"}]},
        {"version": 1, "releases": [{"tenant": "t", "digest": DIGEST, "x": 1}]},
        {"version": 1, "releases": [{"tenant": "t", "digest": "short"}]},
        {"version": 1, "releases": [{"tenant": "t", "digest": DIGEST.upper()}]},
        {"version": 1, "releases": [{"tenant": "../x", "digest": DIGEST}]},
        {"version": 1, "releases": ["t"]},
    ],
)
def test_parse_rejects_malformed(document: Any) -> None:
    with pytest.raises(KillListError):
        parse_kill_list(document)


def _http_source(handler: Any) -> HttpKillListSource:
    client = httpx.AsyncClient(
        base_url="https://control-plane.internal", transport=httpx.MockTransport(handler)
    )
    return HttpKillListSource(client)


async def test_http_source_refetches_only_on_version_change() -> None:
    seen: list[str] = []
    version = {"value": 1}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        if request.url.path == "/internal/v1/killswitch/version":
            return httpx.Response(200, json={"version": version["value"]})
        return httpx.Response(
            200,
            json={"version": version["value"], "tenants": [], "releases": []},
        )

    source = _http_source(handler)
    first = await source.fetch(None)
    assert first.version == 1
    same = await source.fetch(first)
    assert same is first
    version["value"] = 2
    second = await source.fetch(first)
    assert second.version == 2
    assert seen == [
        "/internal/v1/killswitch/version",
        "/internal/v1/killswitch/releases",
        "/internal/v1/killswitch/version",
        "/internal/v1/killswitch/version",
        "/internal/v1/killswitch/releases",
    ]
    await source.aclose()


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(500),
        httpx.Response(401),
        httpx.Response(200, content=b"not json"),
        httpx.Response(200, json=[1]),
        httpx.Response(200, json={"version": "x"}),
        httpx.Response(200, content=b"x" * (MAX_DOCUMENT_BYTES + 1)),
    ],
)
async def test_http_source_errors(response: httpx.Response) -> None:
    source = _http_source(lambda request: response)
    with pytest.raises(KillListError):
        await source.fetch(None)


async def test_http_source_sends_secret() -> None:
    source = HttpKillListSource.create(
        "https://cp.internal", secret="s3cret", mtls_cert=None, mtls_ca=None, timeout=1.0
    )
    assert source._client.headers["authorization"] == "Bearer s3cret"
    await source.aclose()
    anonymous = HttpKillListSource.create(
        "https://cp.internal", secret=None, mtls_cert=None, mtls_ca=None, timeout=1.0
    )
    assert "authorization" not in anonymous._client.headers
    await anonymous.aclose()


async def test_file_source(tmp_path: Path) -> None:
    path = tmp_path / "kill.json"
    source = FileKillListSource(path)
    with pytest.raises(KillListError):
        await source.fetch(None)
    path.write_text(json.dumps({"version": 2, "tenants": ["t"], "releases": []}))
    assert (await source.fetch(None)).tenants == {"t"}
    path.write_text("{broken")
    with pytest.raises(KillListError):
        await source.fetch(None)
    await source.aclose()


class _Sequence:
    def __init__(self, *results: KillList | Exception) -> None:
        self.results = list(results)

    async def fetch(self, current: KillList | None) -> KillList:
        del current
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    async def aclose(self) -> None:
        return None


async def test_monitor_ignores_older_versions() -> None:
    now = [0.0]
    monitor = KillListMonitor(
        _Sequence(KillList(version=5), KillList(version=3), httpx.ConnectError("x")),
        clock=lambda: now[0],
    )
    assert not monitor.fresh()
    assert await monitor.refresh()
    assert await monitor.refresh()
    assert monitor.current == KillList(version=5)
    assert not await monitor.refresh()
    assert monitor.fresh()
    now[0] = 31.0
    assert not monitor.fresh()


def test_monitor_validates_intervals() -> None:
    source = _Sequence()
    with pytest.raises(ValueError, match="positive"):
        KillListMonitor(source, poll_interval=0)
    with pytest.raises(ValueError, match="at least"):
        KillListMonitor(source, poll_interval=5, max_staleness=1)
