"""Size-capped outbound HTTP requests (SR-09).

A data source or language-model backend that answers with gigabytes must not
exhaust the gateway's memory. The answer is streamed and the request is
aborted as soon as it exceeds the cap; a declared ``Content-Length`` above the
cap is refused before any body is read.
"""

from __future__ import annotations

from typing import Any

import httpx

__all__ = ["DEFAULT_RESPONSE_CAP", "ResponseTooLargeError", "capped_request"]

#: Upper bound of one outbound answer the gateway reads into memory.
DEFAULT_RESPONSE_CAP = 16 * 1024 * 1024


class ResponseTooLargeError(Exception):
    """The answer exceeded the byte cap."""


async def capped_request(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    cap: int = DEFAULT_RESPONSE_CAP,
    **kwargs: Any,
) -> httpx.Response:
    """Send a request and read at most ``cap`` bytes of the answer.

    Returns a response whose body is fully read (``.json()`` works). Raises
    :class:`ResponseTooLargeError` when the answer is larger, and the usual
    :class:`httpx.HTTPError` subclasses on transport errors.
    """
    async with client.stream(method, url, **kwargs) as response:
        declared = response.headers.get("content-length")
        if declared is not None and declared.isdigit() and int(declared) > cap:
            raise ResponseTooLargeError(f"answer declares {declared} bytes")
        body = bytearray()
        # Decoded bytes: a small compressed answer that inflates is capped too.
        async for chunk in response.aiter_bytes():
            body.extend(chunk)
            if len(body) > cap:
                raise ResponseTooLargeError("answer exceeds the size cap")
        headers = [
            (k, v)
            for k, v in response.headers.multi_items()
            if k.lower() not in {"content-encoding", "content-length", "transfer-encoding"}
        ]
        return httpx.Response(
            response.status_code, headers=headers, content=bytes(body), request=response.request
        )
