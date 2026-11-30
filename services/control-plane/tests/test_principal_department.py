"""B-DEPT: the department reaches the principal cache and the administration's user list."""

from __future__ import annotations

from typing import Any

ADMIN = {"roles": ("platform_admin",)}


async def _department(api: Any, sub: str) -> str | None:
    response = await api.request("GET", "/api/v1/admin/users", "u-admin", claims=ADMIN)
    assert response.status_code == 200, response.text
    rows = {row["sub"]: row for row in response.json()["items"]}
    department: str | None = rows[sub]["department"]
    return department


async def test_department_from_attributes_fills_the_user_list(api: Any) -> None:
    """The gateway sends ``ty_attrs.department``; the users table shows it."""
    me = await api.request(
        "GET", "/api/v1/me", "q2-builder", claims={"ty_attrs": {"department": "purchasing"}}
    )
    assert me.status_code == 200, me.text
    assert await _department(api, "q2-builder") == "purchasing"


async def test_legacy_department_claim_still_works(api: Any) -> None:
    """Gateways that still send ``ty_dept`` keep working."""
    me = await api.request("GET", "/api/v1/me", "u-legacy", claims={"ty_dept": "finance"})
    assert me.status_code == 200, me.text
    assert await _department(api, "u-legacy") == "finance"


async def test_later_assertion_updates_the_department(api: Any) -> None:
    """A mover's new department is written on the next assertion, not after the refresh window."""
    for department in ("sales", "logistics"):
        me = await api.request(
            "GET", "/api/v1/me", "u-mover", claims={"ty_attrs": {"department": department}}
        )
        assert me.status_code == 200, me.text
    assert await _department(api, "u-mover") == "logistics"


async def test_attribute_wins_over_legacy_claim(api: Any) -> None:
    """When both are present, the attribute map is the source of truth."""
    await api.request(
        "GET",
        "/api/v1/me",
        "u-both",
        claims={"ty_attrs": {"department": "hr"}, "ty_dept": "old"},
    )
    assert await _department(api, "u-both") == "hr"
