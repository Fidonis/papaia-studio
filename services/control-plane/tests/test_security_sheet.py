"""The app's security sheet: generated from the release, visible by role."""

from __future__ import annotations

from typing import Any

from papaia_studio_control_plane.api.schemas_console import (
    ReviewDataSheetOut,
    ReviewGrantOut,
    ReviewTableOut,
)
from papaia_studio_control_plane.api.security_sheet import _user_tables


async def _released(flow: Any) -> str:
    app_id, release = await flow.shared_app_in_review()
    reviewer = {"roles": ("team_reviewer",), "qual": "Q4", "person": "p-carol"}
    await flow.touch(flow.REVIEWER, **reviewer)
    review = await flow.review_of(release["id"], **reviewer)
    approved = await flow.api.request(
        "POST",
        f"/api/v1/reviews/{review['id']}:approve",
        flow.REVIEWER,
        claims=reviewer,
        json={"role": "team_reviewer", "comment": "ok"},
    )
    assert approved.status_code == 200, approved.text
    return str(app_id)


async def test_owner_reads_the_full_sheet_with_named_approvals(flow: Any) -> None:
    app_id = await _released(flow)
    response = await flow.api.request(
        "GET", f"/api/v1/apps/{app_id}/security-sheet", flow.AUTHOR, claims=flow.author_claims()
    )
    assert response.status_code == 200, response.text
    sheet = response.json()
    assert sheet["view"] == "full"
    assert sheet["purpose"] == "KPIs"
    assert sheet["connectors"] == ["view:open-orders"]
    assert sheet["connector_count"] == 1
    assert sheet["groups"] == ["controlling"]
    assert sheet["data_leaves_infrastructure"] is False
    assert sheet["personal_data"] is False  # an internal view, no personal columns
    assert sheet["approvals"] and sheet["approvals"][0]["role"] == "team_reviewer"
    assert sheet["approvals"][0]["approver"] is not None


async def test_user_reads_the_short_sheet_without_names(flow: Any) -> None:
    app_id = await _released(flow)
    viewer = {"groups": ("controlling",)}
    response = await flow.api.request(
        "GET", f"/api/v1/apps/{app_id}/security-sheet", "u-viewer", claims=viewer
    )
    assert response.status_code == 200, response.text
    sheet = response.json()
    assert sheet["view"] == "user"
    # Names of sources, groups and approvers stay with owners and reviewers.
    assert sheet["connectors"] == []
    assert sheet["connector_count"] == 1
    assert sheet["groups"] == []
    assert all(a["approver"] is None for a in sheet["approvals"])


async def test_outsider_gets_the_404_of_an_unknown_app(flow: Any) -> None:
    app_id = await _released(flow)
    response = await flow.api.request(
        "GET",
        f"/api/v1/apps/{app_id}/security-sheet",
        "u-stranger",
        claims={"groups": ("sales",)},
    )
    assert response.status_code == 404


async def test_no_sheet_before_a_version_is_live(flow: Any) -> None:
    app_id, _ = await flow.shared_app_in_review()
    response = await flow.api.request(
        "GET",
        f"/api/v1/apps/{app_id}/security-sheet",
        "u-viewer",
        claims={"groups": ("controlling",)},
    )
    assert response.status_code == 404


def test_user_view_keeps_only_the_tables_and_grants_that_reach_the_person() -> None:
    def grant(who: str, group: str | None = None) -> ReviewGrantOut:
        return ReviewGrantOut(who=who, group=group, operations=["read"], rows="own")  # type: ignore[arg-type]

    sheet = ReviewDataSheetOut(
        retention_days=30,
        tables=[
            ReviewTableOut(
                name="visits",
                data_class="personal",
                columns=3,
                personal_columns=["name"],
                grants=[grant("audience"), grant("group", "hr")],
                not_personal=[{"column": "note", "reason": "free text about rooms"}],  # type: ignore[list-item]
            ),
            ReviewTableOut(
                name="salaries",
                data_class="personal",
                columns=2,
                personal_columns=["name"],
                grants=[grant("group", "hr"), grant("owner")],
            ),
        ],
    )

    class _Principal:
        groups = frozenset({"sales"})

    class _Actor:
        principal = _Principal()

    out = _user_tables(sheet, _Actor(), is_owner=False)  # type: ignore[arg-type]
    assert [t.name for t in out.tables] == ["visits"]
    assert [g.who for g in out.tables[0].grants] == ["audience"]
    assert out.tables[0].not_personal == []
    # The owner of the app sees the table its owner grant reaches.
    owner = _user_tables(sheet, _Actor(), is_owner=True)  # type: ignore[arg-type]
    assert [t.name for t in owner.tables] == ["visits", "salaries"]
