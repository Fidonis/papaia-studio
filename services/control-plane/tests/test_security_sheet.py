"""The app's security sheet: generated from the release, visible by role."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from papaia_studio_control_plane.api.schemas_console import (
    ReviewDataSheetOut,
    ReviewGrantOut,
    ReviewTableOut,
)
from papaia_studio_control_plane.api.security_sheet import _files, _user_tables
from papaia_studio_control_plane.models import FileSafetyReport
from papaia_studio_core.manifest import Manifest, manifest_from_mapping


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


# ------------------------------------------------------------- files (ADR-0117)

INTERNAL = {"Authorization": "Bearer " + "i" * 40}


def _file_manifest(capture: list[str], retention: int | None = 90) -> Manifest:
    metadata: dict[str, Any] = {"slug": "belege", "name": "Belege", "team": "finance"}
    if retention is not None:
        metadata["retention_days"] = retention
    return manifest_from_mapping(
        {
            "apiVersion": "papaia-studio/v1",
            "kind": "App",
            "metadata": metadata,
            "spec": {
                "permissions": [{"kind": "media", "capture": capture, "class": "confidential"}]
            },
        }
    )


class _Session:
    def __init__(self, report: FileSafetyReport | None) -> None:
        self.report = report

    async def get(self, model: Any, key: str) -> FileSafetyReport | None:
        return self.report


async def test_the_sheet_names_files_types_size_scanner_and_retention() -> None:
    report = FileSafetyReport(
        tenant_id="acme",
        max_bytes=20 * 1024 * 1024,
        kinds=["image", "office", "pdf", "text"],
        scanner="clamav",
        scanner_required=True,
        reported_at=datetime.now(UTC),
    )
    files = await _files(_Session(report), "acme", _file_manifest(["file"]))  # type: ignore[arg-type]
    assert files is not None
    assert files.model_dump() == {
        "data_class": "confidential",
        "kinds": ["image", "office", "pdf", "text"],
        "max_bytes": 20 * 1024 * 1024,
        "scanner": "on",
        "scanner_required": True,
        "retention_days": 90,
    }
    unknown = await _files(
        _Session(None),  # type: ignore[arg-type]
        "acme",
        _file_manifest(["photo", "file"], None),
    )
    assert unknown is not None
    assert (unknown.scanner, unknown.max_bytes, unknown.retention_days) == ("unknown", None, None)
    assert await _files(_Session(report), "acme", _file_manifest(["photo"])) is None  # type: ignore[arg-type]


async def test_the_gateway_reports_its_file_handling(flow: Any) -> None:
    body = {
        "max_bytes": 1024,
        "kinds": ["pdf", "text", "pdf"],
        "scanner": None,
        "scanner_required": False,
        "added_later": "ignored",
    }
    url = "/internal/v1/tenants/acme/file-safety"
    first = await flow.api.client.put(url, headers=INTERNAL, json=body)
    assert first.status_code == 204, first.text
    again = await flow.api.client.put(
        url, headers=INTERNAL, json=body | {"scanner": "clamav", "max_bytes": 2048}
    )
    assert again.status_code == 204
    bad = await flow.api.client.put(url, headers=INTERNAL, json=body | {"max_bytes": 0})
    assert bad.status_code == 422
    assert (await flow.api.client.put(url, json=body)).status_code in {401, 403}
