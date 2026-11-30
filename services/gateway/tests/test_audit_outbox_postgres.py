"""The gateway's audit outbox in PostgreSQL (GV-01): kit writer, gapless rows, delivery."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from typing import Any

import pytest
from papaia_kit.audit import AuditEventError
from psycopg_pool import AsyncConnectionPool
from test_postgres import database, pool  # noqa: F401 - shared fixtures

from papaia_studio_gateway.platform_audit import (
    AuditTarget,
    PostgresAuditRecorder,
    operation_event,
)

pytestmark = pytest.mark.postgres

TARGET = AuditTarget("paperless.documents", "set_tag", "write", "papaia-studio-gateway")


def _event(correlation_id: str) -> dict[str, Any]:
    return operation_event(
        target=TARGET,
        correlation_id=correlation_id,
        sub="u-anna",
        app_id="app-1",
        result="allowed",
        error_code=None,
        now=datetime.now(UTC),
    )


class Ingest:
    """papaia-audit double: acknowledges every line with a rising ``seq``."""

    def __init__(self) -> None:
        self.lines: list[dict[str, Any]] = []

    async def send(self, body: bytes) -> bytes:
        lines = [json.loads(line) for line in body.decode().splitlines()]
        self.lines.extend(lines)
        ack = [{"source_seq": line["source_seq"], "seq": line["source_seq"]} for line in lines]
        return json.dumps({"acknowledged": ack}).encode()


async def test_rows_land_in_the_gateway_schema_and_are_delivered(
    pool: AsyncConnectionPool[Any],  # noqa: F811 - fixture
) -> None:
    ingest = Ingest()
    recorder = PostgresAuditRecorder(pool, ingest, idle_interval=0.05)
    await recorder.record(_event("cid-1"))
    await recorder.record(_event("cid-2"))
    with pytest.raises(AuditEventError):
        await recorder.record({**_event("cid-3"), "payload": "x"})
    status = await recorder.status()
    assert status.depth == 2
    async with pool.connection() as conn:
        rows = await (
            await conn.execute("SELECT source_seq FROM gateway.audit_outbox ORDER BY 1")
        ).fetchall()
        path = await (await conn.execute("SHOW search_path")).fetchone()
    assert [r[0] for r in rows] == [1, 2]  # the refused row took no number
    assert path is not None and "gateway" not in path[0]  # the pool's sessions are untouched
    stop = asyncio.Event()
    runner = asyncio.create_task(recorder.run(stop))
    for _ in range(100):
        if (await recorder.status()).depth == 0:
            break
        await asyncio.sleep(0.05)
    stop.set()
    await runner
    assert [line["correlation_id"] for line in ingest.lines] == ["cid-1", "cid-2"]
    assert (await recorder.status()).depth == 0


async def test_without_an_ingest_rows_wait_in_the_outbox(
    pool: AsyncConnectionPool[Any],  # noqa: F811 - fixture
) -> None:
    recorder = PostgresAuditRecorder(pool)
    assert recorder.delivers is False
    await recorder.record(_event("cid-1"))
    assert (await recorder.status()).depth == 1
