"""High-availability locks (C1): one git writer per app, one job leader.

Two control-plane replicas share the database. Commits to one app must
serialise (none lost, no forked history), and only one replica runs the jobs.
"""

from __future__ import annotations

import asyncio
from typing import Any

from sqlalchemy import text

from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.db import JOBS_LOCK
from papaia_studio_control_plane.jobs import FOLLOWER_RETRY_SECONDS, Scheduler


async def test_concurrent_commits_to_one_app_serialise(flow: Any) -> None:
    app = await flow.create_app("busy")
    app_id = str(app["id"])
    head = await flow.head(app_id)

    async def commit(i: int) -> Any:
        return await flow.api.request(
            "POST",
            f"/api/v1/apps/{app_id}/commits",
            flow.AUTHOR,
            claims=flow.author_claims(),
            json={
                "parent": head,
                "message": f"change {i}",
                "changes": [{"path": f"f{i}.txt", "content_base64": "eA=="}],
            },
        )

    results = await asyncio.gather(*(commit(i) for i in range(4)))
    codes = sorted(r.status_code for r in results)
    # Exactly one commit on the shared parent wins; the others see the new head
    # and are refused instead of silently forking or overwriting history.
    assert codes.count(201) == 1, [r.text for r in results]
    assert all(c in {201, 409} for c in codes), codes
    log = await flow.api.request(
        "GET", f"/api/v1/apps/{app_id}/commits", flow.AUTHOR, claims=flow.author_claims()
    )
    assert log.status_code == 200


async def test_only_the_lock_holder_runs_jobs(ctx: AppContext) -> None:
    other = Scheduler(ctx)
    async with ctx.db.connection() as conn:
        await conn.execute(
            text("SELECT pg_advisory_lock(hashtextextended(:n, 0))"), {"n": JOBS_LOCK}
        )
        await conn.commit()
        assert await other.tick() is False
        await conn.execute(
            text("SELECT pg_advisory_unlock(hashtextextended(:n, 0))"), {"n": JOBS_LOCK}
        )
        await conn.commit()
    assert await other.tick() is True
    assert FOLLOWER_RETRY_SECONDS == 30
    other.start()
    await asyncio.sleep(0)
    await other.stop()
