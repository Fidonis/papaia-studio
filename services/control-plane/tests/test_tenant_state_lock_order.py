"""Counter bumps take the tenant's trail lock first (no deadlock with trail appends).

Two catalog changes in parallel deadlocked during the 0.2 integration run: one
request held the trail lock and waited for the ``kill_switch_state`` row, the
other held the row and waited for the trail lock. Both bumps now queue behind
the trail lock, so the second request waits instead of failing with a 500.
"""

from __future__ import annotations

import asyncio
import time

import pytest
from sqlalchemy import text

from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.db import advisory_xact_lock
from papaia_studio_control_plane.governance_trail import bump_policy_version
from papaia_studio_control_plane.services.killswitches import _bump


@pytest.mark.parametrize("bump", [bump_policy_version, _bump], ids=["policy", "kill-switch"])
async def test_bumps_wait_for_the_trail_lock(ctx: AppContext, bump: object) -> None:
    """While another transaction holds the trail lock, a bump does not touch the row."""
    async with ctx.db.session() as holder:
        await advisory_xact_lock(holder, "trail", "acme")
        async with ctx.db.session() as other:
            await other.execute(text("SET LOCAL lock_timeout = '300ms'"))
            with pytest.raises(Exception, match="lock timeout"):
                await bump(other, "acme")  # type: ignore[operator]
            await other.rollback()
    # Once the lock is free the bump goes through.
    async with ctx.db.session() as session:
        assert await asyncio.wait_for(bump(session, "acme"), 5) >= 1  # type: ignore[operator]


async def test_recording_revocations_waits_for_the_trail_lock_first(ctx: AppContext) -> None:
    """RT-07: revocations take the trail lock before the global revocation lock.

    A SCIM leaver appends to the trail and then records; an administrator's
    revocation used to record first and append after. With both orders in
    flight PostgreSQL aborted one with a deadlock. Now a recording that cannot
    get the trail lock does not hold the revocation lock either.
    """
    from papaia_studio_control_plane.services import revocations  # noqa: PLC0415

    async with ctx.db.session() as holder:
        await advisory_xact_lock(holder, "trail", "acme")
        async with ctx.db.session() as other:
            await other.execute(text("SET LOCAL lock_timeout = '300ms'"))
            with pytest.raises(Exception, match="lock timeout"):
                await revocations.record_many(
                    ctx, other, "acme", ["u-x"], "deactivated", reason="test", created_by="test"
                )
            await other.rollback()
        # Meanwhile the global revocation lock is free for another tenant.
        async with ctx.db.session() as third:
            await third.execute(text("SET LOCAL lock_timeout = '2s'"))
            await revocations.record_many(
                ctx, third, "globex", ["u-y"], "deactivated", reason="test", created_by="test"
            )
            await third.rollback()


async def test_scim_leaver_and_admin_revocation_run_in_parallel(api: object) -> None:
    """RT-07: both lock orders used to deadlock; now both requests succeed."""
    from typing import Any  # noqa: PLC0415

    client: Any = api
    scim = {"Authorization": "Bearer " + "s" * 40, "Content-Type": "application/scim+json"}
    created = []
    for sub in ("u-par-a", "u-par-b"):
        response = await client.client.post(
            "/scim/v2/Users",
            headers=scim,
            json={"userName": f"{sub}@example.test", "externalId": sub, "active": True},
        )
        assert response.status_code == 201, response.text
        created.append(response.json()["id"])
    patch = {
        "schemas": ["urn:ietf:params:scim:api:messages:2.0:PatchOp"],
        "Operations": [{"op": "replace", "path": "active", "value": False}],
    }
    results = await asyncio.gather(
        *(
            client.client.patch(f"/scim/v2/Users/{user}", headers=scim, json=patch)
            for user in created
        ),
        *(
            client.request(
                "POST",
                f"/api/v1/admin/users/{sub}:revoke-access",
                "u-padm",
                claims={"roles": ("platform_admin",), "auth_time": int(time.time())},
                json={"reason": "Parallel revocation test"},
            )
            for sub in ("u-par-a", "u-par-b")
        ),
    )
    assert [r.status_code for r in results[:2]] == [200, 200]
    assert [r.status_code for r in results[2:]] == [202, 202], [r.text for r in results[2:]]
