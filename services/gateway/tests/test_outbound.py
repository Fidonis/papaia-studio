"""Size caps on outbound answers (SR-09)."""

from __future__ import annotations

import gzip
from collections.abc import AsyncIterator

import httpx
import pytest

from papaia_studio_gateway.outbound import ResponseTooLargeError, capped_request


def _client(handler: httpx.MockTransport) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=handler, base_url="http://upstream")


async def test_small_answers_pass_through_and_decode() -> None:
    packed = gzip.compress(b'{"rows": [1, 2]}')

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=packed, headers={"Content-Encoding": "gzip"})

    async with _client(httpx.MockTransport(handler)) as client:
        response = await capped_request(client, "GET", "/x", cap=1024)
    assert response.json() == {"rows": [1, 2]}


async def test_declared_and_streamed_oversize_answers_are_refused() -> None:
    def declared(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"x" * 2048)

    async with _client(httpx.MockTransport(declared)) as client:
        with pytest.raises(ResponseTooLargeError):
            await capped_request(client, "GET", "/x", cap=1024)

    async def chunks() -> AsyncIterator[bytes]:
        for _ in range(64):
            yield b"y" * 64

    def streamed(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=chunks())

    async with _client(httpx.MockTransport(streamed)) as client:
        with pytest.raises(ResponseTooLargeError):
            await capped_request(client, "GET", "/x", cap=1024)


async def test_a_compression_bomb_is_capped_after_decoding() -> None:
    bomb = gzip.compress(b"0" * 100_000)
    assert len(bomb) < 1024

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=bomb, headers={"Content-Encoding": "gzip"})

    async with _client(httpx.MockTransport(handler)) as client:
        with pytest.raises(ResponseTooLargeError):
            await capped_request(client, "GET", "/x", cap=4096)
