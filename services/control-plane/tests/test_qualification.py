"""Qualification: quiz capped at Q2, signed evidence store, imports."""

from __future__ import annotations

from typing import Any

from sqlalchemy import update

from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.models import QualificationEvidence
from papaia_studio_control_plane.services.qualifications import quiz_module
from papaia_studio_core.qualification import QualificationLevel


def _answers(module_id: str) -> tuple[str, dict[str, list[str]]]:
    module = quiz_module(module_id)
    return module.version, {q.id: list(q.correct) for q in module.questions}


async def test_quiz_grants_at_most_q2(api: Any) -> None:
    listing = await api.request("GET", "/api/v1/quiz", "u-alice")
    assert listing.status_code == 200
    assert '"correct"' not in listing.text  # answers are never sent to clients
    version, answers = _answers("team-builder")
    response = await api.request(
        "POST",
        "/api/v1/quiz/team-builder:submit",
        "u-alice",
        json={"version": version, "answers": answers},
    )
    assert response.status_code == 200, response.text
    assert response.json()["passed"] is True
    assert response.json()["qualification"]["level"] == "Q2"


async def test_quiz_level_above_q2_is_capped(api: Any, monkeypatch: Any) -> None:
    from papaia_studio_control_plane.services import qualifications  # noqa: PLC0415

    # A module that claims to grant Q4 (for example a modified YAML file).
    forged = quiz_module("team-builder").model_copy(update={"level": QualificationLevel.Q4})
    monkeypatch.setattr(qualifications, "quiz_module", lambda _id: forged)
    version, answers = _answers("team-builder")
    response = await api.request(
        "POST",
        "/api/v1/quiz/team-builder:submit",
        "u-bob",
        json={"version": version, "answers": answers},
    )
    assert response.status_code == 200, response.text
    assert response.json()["qualification"]["level"] == "Q2"


async def test_wrong_answers_store_nothing(api: Any) -> None:
    version, answers = _answers("team-builder")
    wrong = {key: ["zz"] for key in answers}
    response = await api.request(
        "POST",
        "/api/v1/quiz/team-builder:submit",
        "u-carl",
        json={"version": version, "answers": wrong},
    )
    assert response.status_code == 200
    assert response.json()["passed"] is False
    me = await api.request("GET", "/api/v1/qualifications/me", "u-carl")
    assert me.json()["level"] == "Q1"


async def test_tampered_evidence_is_ignored(api: Any, ctx: AppContext) -> None:
    version, answers = _answers("team-builder")
    await api.request(
        "POST",
        "/api/v1/quiz/team-builder:submit",
        "u-dina",
        json={"version": version, "answers": answers},
    )
    async with ctx.db.session() as session:
        await session.execute(
            update(QualificationEvidence)
            .where(QualificationEvidence.sub == "u-dina")
            .values(level=4)
        )
    me = await api.request("GET", "/api/v1/qualifications/me", "u-dina")
    assert me.json()["level"] == "Q1"  # signature no longer matches: fail closed


async def test_import_requires_role_and_accepts_csv(api: Any) -> None:
    csv_body = "sub,level,achieved_at\nu-eve,Q3,2026-01-15T00:00:00Z\n"
    denied = await api.request(
        "POST",
        "/api/v1/qualifications:import-csv",
        "u-alice",
        content=csv_body,
        headers={"Content-Type": "text/csv"},
    )
    assert denied.status_code == 403
    admin = {"roles": ("qualification_admin",)}
    imported = await api.request(
        "POST",
        "/api/v1/qualifications:import-csv",
        "u-qa",
        claims=admin,
        content=csv_body,
        headers={"Content-Type": "text/csv"},
    )
    assert imported.status_code == 200, imported.text
    assert imported.json() == {"imported": 1}
    me = await api.request("GET", "/api/v1/qualifications/me", "u-eve")
    assert me.json()["level"] == "Q3"


async def test_quiz_source_cannot_be_imported(api: Any) -> None:
    response = await api.request(
        "POST",
        "/api/v1/qualifications:import",
        "u-qa",
        claims={"roles": ("qualification_admin",)},
        json={
            "records": [
                {
                    "sub": "u-x",
                    "level": "Q4",
                    "source": "quiz",
                    "achieved_at": "2026-01-01T00:00:00Z",
                }
            ]
        },
    )
    assert response.status_code == 422
