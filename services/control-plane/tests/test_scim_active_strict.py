"""SCIM ``active`` is read strictly (RT-01, third review round).

Attack: Entra ID in its non-compliant SCIM mode sends ``"active": "False"`` as
a string. ``bool("False")`` is ``True``, so the leaver stayed active: no
handover, no revocation entry, sessions and grants kept working.
"""

from __future__ import annotations

from typing import Any

import pytest

from papaia_studio_control_plane.api.scim import ScimError, _apply_user, _parse_active
from papaia_studio_control_plane.models import PrincipalRecord

SCIM = {"Authorization": "Bearer " + "s" * 40, "Content-Type": "application/scim+json"}
INTERNAL = {"Authorization": "Bearer " + "i" * 40}
PATCH = "urn:ietf:params:scim:api:messages:2.0:PatchOp"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (True, True),
        (False, False),
        ("True", True),
        ("true", True),
        ("False", False),
        ("false", False),
        (" FALSE ", False),
    ],
)
def test_active_accepts_booleans_and_boolean_strings(raw: Any, expected: bool) -> None:
    assert _parse_active(raw) is expected


@pytest.mark.parametrize("raw", [0, 1, "", "no", "0", None, [], {"v": False}])
def test_active_refuses_everything_else(raw: Any) -> None:
    with pytest.raises(ScimError) as info:
        _parse_active(raw)
    assert info.value.status == 400
    assert info.value.scim_type == "invalidValue"


def test_apply_user_reads_the_string_false_as_false() -> None:
    row = PrincipalRecord(tenant_id="t", sub="s", groups=[], roles=[], active=True)
    assert _apply_user(row, {"active": "False"}) is False
    assert _apply_user(row, {"active": "false"}) is False
    assert _apply_user(row, {"Active": "False"}) is False
    assert _apply_user(row, {"active": "True"}) is True


async def _user(api: Any, sub: str) -> str:
    response = await api.client.post(
        "/scim/v2/Users",
        headers=SCIM,
        json={"userName": f"{sub}@example.test", "externalId": sub, "active": "True"},
    )
    assert response.status_code == 201, response.text
    assert response.json()["active"] is True
    return str(response.json()["id"])


async def _feed_kinds(api: Any) -> list[tuple[str, str]]:
    response = await api.client.get(
        "/internal/v1/revocations", params={"after_seq": 0, "limit": 500}, headers=INTERNAL
    )
    assert response.status_code == 200, response.text
    return [(i["sub"], i["kind"]) for i in response.json()["items"]]


async def test_patch_without_path_and_string_false_is_a_leaver(api: Any) -> None:
    user = await _user(api, "u-str-leaver")
    response = await api.client.patch(
        f"/scim/v2/Users/{user}",
        headers=SCIM,
        json={"schemas": [PATCH], "Operations": [{"op": "replace", "value": {"active": "False"}}]},
    )
    assert response.status_code == 200, response.text
    assert response.json()["active"] is False
    assert ("u-str-leaver", "deactivated") in await _feed_kinds(api)


async def test_patch_with_path_and_string_false_is_a_leaver(api: Any) -> None:
    user = await _user(api, "u-str-path")
    response = await api.client.patch(
        f"/scim/v2/Users/{user}",
        headers=SCIM,
        json={
            "schemas": [PATCH],
            "Operations": [{"op": "Replace", "path": "active", "value": "False"}],
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["active"] is False
    assert ("u-str-path", "deactivated") in await _feed_kinds(api)


async def test_an_unreadable_active_value_is_refused(api: Any) -> None:
    user = await _user(api, "u-str-bad")
    response = await api.client.patch(
        f"/scim/v2/Users/{user}",
        headers=SCIM,
        json={
            "schemas": [PATCH],
            "Operations": [{"op": "replace", "path": "active", "value": "no"}],
        },
    )
    assert response.status_code == 400
    assert response.json()["scimType"] == "invalidValue"


async def test_a_leaver_never_seen_at_the_gateway_raises_an_event(api: Any, ctx: Any) -> None:
    """RT-08: a SCIM subject that never signed in probably does not match the gateway's sub.

    Entra's default mapping sends ``mailNickname``/UPN, not the object id the
    gateway uses; the revocation then ends nothing. That must not stay silent.
    """
    from sqlalchemy import select  # noqa: PLC0415

    from papaia_studio_control_plane.models import Notification, SecurityEvent  # noqa: PLC0415

    unknown = await _user(api, "erin.entra")
    known = await _user(api, "u-known")
    # u-known has signed in through the gateway (principal assertion seen).
    assert (await api.request("GET", "/api/v1/me", "u-known")).status_code == 200
    for user in (unknown, known):
        response = await api.client.patch(
            f"/scim/v2/Users/{user}",
            headers=SCIM,
            json={
                "schemas": [PATCH],
                "Operations": [{"op": "replace", "path": "active", "value": False}],
            },
        )
        assert response.status_code == 200, response.text
    async with ctx.db.session() as session:
        events = list(
            (
                await session.execute(
                    select(SecurityEvent).where(
                        SecurityEvent.kind == "scim.leaver_subject_never_seen"
                    )
                )
            ).scalars()
        )
        kinds = list((await session.execute(select(Notification.kind))).scalars())
    assert [e.details["scim_id"] for e in events] == [unknown]
    assert "scim.subject_unmatched" in kinds
