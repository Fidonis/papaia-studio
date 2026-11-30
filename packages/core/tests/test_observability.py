"""Shared log format and request-id middleware."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

import pytest

from papaia_studio_core.observability import (
    JsonFormatter,
    RequestIdMiddleware,
    TextFormatter,
    configure_logging,
    current_request_id,
    set_request_id,
)


def _record(exc: BaseException | None = None, **extra: Any) -> logging.LogRecord:
    exc_info = None
    if exc is not None:
        try:
            raise exc
        except BaseException as caught:  # noqa: BLE001 - test helper
            exc_info = (type(caught), caught, caught.__traceback__)
    record = logging.LogRecord(
        "papaia_studio.test", logging.ERROR, __file__, 1, "rpc failed", None, exc_info
    )
    for key, value in extra.items():
        setattr(record, key, value)
    return record


def test_json_formatter_omits_exception_message_and_traceback() -> None:
    secret = "Key (email)=(alice@example.com) already exists"
    line = JsonFormatter().format(_record(ValueError(secret), method="data.call"))
    entry = json.loads(line)
    assert "alice@example.com" not in line
    assert entry["exc_type"] == "ValueError"
    assert entry["exc_at"].startswith("test_observability.py:")
    assert entry["method"] == "data.call"
    assert entry["msg"] == "rpc failed"


def test_non_scalar_extras_are_dropped() -> None:
    entry = json.loads(JsonFormatter().format(_record(payload={"rows": [1, 2]}, count=3)))
    assert "payload" not in entry
    assert entry["count"] == 3


def test_text_formatter_has_same_privacy_rules() -> None:
    line = TextFormatter().format(_record(RuntimeError("secret value")))
    assert "secret value" not in line
    assert "exc_type=RuntimeError" in line


def test_request_id_is_included_when_bound() -> None:
    token = set_request_id("abcdef0123456789")
    try:
        entry = json.loads(JsonFormatter().format(_record()))
    finally:
        from papaia_studio_core import observability  # noqa: PLC0415

        observability._request_id.reset(token)  # noqa: SLF001
    assert entry["request_id"] == "abcdef0123456789"


def test_invalid_incoming_id_is_replaced() -> None:
    set_request_id("bad id with spaces")
    assert current_request_id() != "bad id with spaces"
    assert len(current_request_id()) == 32  # noqa: PLR2004


def test_configure_logging_silences_access_log() -> None:
    configure_logging("info", "json")
    assert isinstance(logging.getLogger().handlers[0].formatter, JsonFormatter)
    assert logging.getLogger("uvicorn.access").disabled
    configure_logging("warning", "text")
    assert isinstance(logging.getLogger().handlers[0].formatter, TextFormatter)
    with pytest.raises(ValueError, match="json or text"):
        configure_logging("info", "xml")


async def _run(trust: bool, headers: list[tuple[bytes, bytes]]) -> tuple[str, str]:
    seen: dict[str, str] = {}

    async def app(scope: Any, receive: Any, send: Any) -> None:
        seen["inner"] = current_request_id()
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    sent: list[dict[str, Any]] = []

    async def send(message: Any) -> None:
        sent.append(message)

    async def receive() -> dict[str, Any]:
        return {"type": "http.request"}

    await RequestIdMiddleware(app, trust_incoming=trust)(
        {"type": "http", "headers": headers}, receive, send
    )
    echoed = dict(sent[0]["headers"])[b"x-request-id"].decode()
    return seen["inner"], echoed


def test_middleware_adopts_incoming_only_when_trusted() -> None:
    headers = [(b"x-request-id", b"0123456789abcdef")]
    inner, echoed = asyncio.run(_run(True, headers))
    assert inner == echoed == "0123456789abcdef"
    inner, echoed = asyncio.run(_run(False, headers))
    assert inner == echoed != "0123456789abcdef"


def test_middleware_passes_non_http_scopes() -> None:
    called: list[str] = []

    async def app(scope: Any, receive: Any, send: Any) -> None:
        called.append(scope["type"])

    async def noop(*_: Any) -> Any:
        return {}

    asyncio.run(RequestIdMiddleware(app, trust_incoming=True)({"type": "lifespan"}, noop, noop))
    assert called == ["lifespan"]
