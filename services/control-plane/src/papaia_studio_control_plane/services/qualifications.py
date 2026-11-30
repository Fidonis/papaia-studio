"""Qualification evidence: signed attribute store, imports, quiz, expiry (spec 6.1).

Only the five fields the spec allows are stored per evidence: level,
achieved_at, source, module_version, valid_until. Quiz answers are graded in
memory and discarded; no scores, attempts or durations are persisted.

Every row is signed (HMAC over tenant, subject and the five fields). Rows
that fail verification are ignored when building a principal, so tampering
in the database lowers rather than raises a qualification.

The built-in quiz grants at most Q2 (:data:`papaia_studio_core.qualification.QUIZ_MAX_LEVEL`):
the cap is applied when the evidence is written *and* again by the core
when it is read, so neither a module definition nor a database edit can
produce a quiz-based Q3.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import cache
from importlib import resources
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from papaia_studio_control_plane.auth import Actor
from papaia_studio_control_plane.context import AppContext
from papaia_studio_control_plane.crypto import AttributeSigner
from papaia_studio_control_plane.errors import not_found, unprocessable
from papaia_studio_control_plane.governance_trail import TrailEventType
from papaia_studio_control_plane.models import ConfigDocument, QualificationEvidence
from papaia_studio_control_plane.roles import Role
from papaia_studio_core.presets import Preset
from papaia_studio_core.qualification import (
    QUIZ_MAX_LEVEL,
    Evidence,
    EvidenceSource,
    QualificationLevel,
    QualificationStatus,
    add_months,
    qualification_status,
)

__all__ = [
    "ImportRecord",
    "QuizModule",
    "evidence_fields",
    "grade_quiz",
    "import_records",
    "load_valid_evidence",
    "parse_csv",
    "quiz_module",
    "public_view",
    "quiz_modules",
    "submit_quiz",
    "status_for",
    "store_evidence",
]

MAX_IMPORT_ROWS = 10_000
IMPORTABLE_SOURCES = frozenset(
    {EvidenceSource.LMS, EvidenceSource.ADMIN_IMPORT, EvidenceSource.IDP_GROUP}
)


def evidence_fields(
    tenant: str,
    sub: str,
    level: int,
    source: str,
    achieved_at: datetime,
    valid_until: datetime | None,
    module_version: str | None,
) -> dict[str, Any]:
    """Exactly the signed fields of one evidence row."""
    return {
        "tenant": tenant,
        "sub": sub,
        "level": level,
        "source": source,
        "achieved_at": achieved_at,
        "valid_until": valid_until,
        "module_version": module_version,
    }


def row_fields(row: QualificationEvidence) -> dict[str, Any]:
    return evidence_fields(
        row.tenant_id,
        row.sub,
        row.level,
        row.source,
        row.achieved_at,
        row.valid_until,
        row.module_version,
    )


async def load_valid_evidence(
    session: AsyncSession, signer: AttributeSigner, tenant: str, sub: str
) -> tuple[Evidence, ...]:
    """Evidence with a valid signature (expired evidence included; the core decides)."""
    rows = (
        (
            await session.execute(
                select(QualificationEvidence).where(
                    QualificationEvidence.tenant_id == tenant,
                    QualificationEvidence.sub == sub,
                    QualificationEvidence.revoked_at.is_(None),
                )
            )
        )
        .scalars()
        .all()
    )
    result: list[Evidence] = []
    for row in rows:
        if not signer.verify(row_fields(row), row.signature):
            continue
        try:
            result.append(
                Evidence(
                    level=QualificationLevel(row.level),
                    source=EvidenceSource(row.source),
                    achieved_at=row.achieved_at,
                    valid_until=row.valid_until,
                    module_version=row.module_version,
                )
            )
        except ValueError:
            continue
    return tuple(result)


async def store_evidence(
    ctx: AppContext,
    session: AsyncSession,
    *,
    tenant: str,
    sub: str,
    level: QualificationLevel,
    source: EvidenceSource,
    achieved_at: datetime,
    valid_until: datetime | None,
    module_version: str | None,
) -> QualificationEvidence:
    """Write one signed evidence row (quiz levels capped at Q2)."""
    if source is EvidenceSource.QUIZ:
        level = min(level, QUIZ_MAX_LEVEL)
    fields = evidence_fields(
        tenant, sub, int(level), source.value, achieved_at, valid_until, module_version
    )
    row = QualificationEvidence(
        tenant_id=tenant,
        sub=sub,
        level=int(level),
        source=source.value,
        achieved_at=achieved_at,
        valid_until=valid_until,
        module_version=module_version,
        signature=ctx.signer.sign(fields),
    )
    session.add(row)
    await session.flush()
    return row


def status_for(actor: Actor, preset: Preset, now: datetime) -> QualificationStatus:
    """Qualification status of the caller under the active preset."""
    return qualification_status(
        actor.principal.qualifications,
        now,
        baseline=preset.baseline_level,
        grace_days=preset.qualification.grace_days,
        reminder_days=preset.qualification.reminder_days,
    )


# ---------------------------------------------------------------------------
# Import (LMS, CSV, admin)
# ---------------------------------------------------------------------------


class ImportRecord(BaseModel):
    """One evidence record to import."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    sub: str = Field(min_length=1, max_length=255)
    level: QualificationLevel
    source: EvidenceSource = EvidenceSource.LMS
    achieved_at: datetime
    valid_until: datetime | None = None
    module_version: str | None = Field(default=None, max_length=64)

    @field_validator("level", mode="before")
    @classmethod
    def _level(cls, value: Any) -> Any:
        if isinstance(value, str):
            return QualificationLevel.parse(value)
        return value

    @field_validator("achieved_at", "valid_until")
    @classmethod
    def _aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value


def parse_csv(text: str) -> list[ImportRecord]:
    """Parse ``sub,level,achieved_at[,valid_until,module_version,source]`` CSV."""
    reader = csv.DictReader(io.StringIO(text))
    required = {"sub", "level", "achieved_at"}
    if reader.fieldnames is None or not required <= set(reader.fieldnames):
        raise unprocessable("invalid_csv", "CSV needs the columns sub, level and achieved_at.")
    allowed = {"sub", "level", "achieved_at", "valid_until", "module_version", "source"}
    if not set(reader.fieldnames) <= allowed:
        raise unprocessable("invalid_csv", "CSV contains unknown columns.")
    records: list[ImportRecord] = []
    errors: list[dict[str, Any]] = []
    for index, row in enumerate(reader, start=2):
        if index - 1 > MAX_IMPORT_ROWS:
            raise unprocessable("too_many_rows", f"At most {MAX_IMPORT_ROWS} rows per import.")
        cleaned = {k: v for k, v in row.items() if k is not None and v not in (None, "")}
        try:
            records.append(ImportRecord.model_validate(cleaned))
        except (ValidationError, ValueError) as exc:
            errors.append({"line": index, "error": str(exc).splitlines()[0][:200]})
    if errors:
        raise unprocessable("invalid_csv", "Some rows are invalid.", errors=errors[:100])
    return records


async def import_records(
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    records: list[ImportRecord],
    preset: Preset,
) -> int:
    """Import evidence (all or nothing). Quiz evidence cannot be imported."""
    actor.require_role(Role.QUALIFICATION_ADMIN, Role.PLATFORM_ADMIN)
    if len(records) > MAX_IMPORT_ROWS:
        raise unprocessable("too_many_rows", f"At most {MAX_IMPORT_ROWS} rows per import.")
    for record in records:
        if record.source not in IMPORTABLE_SOURCES:
            raise unprocessable(
                "source_not_importable", "Only lms, admin_import and idp_group can be imported."
            )
    now = ctx.clock()
    for record in records:
        valid_until = record.valid_until
        if valid_until is None:
            months = preset.qualification.validity_for(record.level)
            valid_until = add_months(record.achieved_at, months) if months else None
        if valid_until is not None and valid_until <= record.achieved_at:
            raise unprocessable("invalid_validity", "valid_until must be after achieved_at.")
        await store_evidence(
            ctx,
            session,
            tenant=actor.tenant,
            sub=record.sub,
            level=record.level,
            source=record.source,
            achieved_at=record.achieved_at,
            valid_until=valid_until,
            module_version=record.module_version,
        )
    await ctx.trail.append(
        session,
        tenant=actor.tenant,
        event_type=TrailEventType.QUALIFICATION_IMPORTED,
        actor_sub=actor.sub,
        now=now,
        data={"records": len(records)},
    )
    return len(records)


# ---------------------------------------------------------------------------
# Built-in quiz
# ---------------------------------------------------------------------------


class QuizOption(BaseModel):
    """One answer option."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    en: str
    de: str


class QuizQuestion(BaseModel):
    """One question with its correct option ids."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    text: dict[str, str]
    options: tuple[QuizOption, ...]
    correct: frozenset[str]


class QuizModule(BaseModel):
    """A built-in quiz module."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    version: str
    level: QualificationLevel
    pass_ratio_percent: int = Field(ge=50, le=100)
    title: dict[str, str]
    questions: tuple[QuizQuestion, ...] = Field(min_length=1)

    @field_validator("level", mode="before")
    @classmethod
    def _level(cls, value: Any) -> Any:
        return QualificationLevel.parse(value) if isinstance(value, str) else value

    @property
    def module_version(self) -> str:
        """Value stored as ``module_version`` on the evidence."""
        return f"{self.id}@{self.version}"

    @property
    def granted_level(self) -> QualificationLevel:
        """Level granted on success (never above Q2)."""
        return min(self.level, QUIZ_MAX_LEVEL)


@cache
def quiz_modules() -> dict[str, QuizModule]:
    """Built-in modules shipped with the package."""
    modules: dict[str, QuizModule] = {}
    folder = resources.files("papaia_studio_control_plane").joinpath("quiz")
    for entry in sorted(folder.iterdir(), key=lambda e: e.name):
        if entry.name.endswith(".yaml"):
            module = QuizModule.model_validate(yaml.safe_load(entry.read_text(encoding="utf-8")))
            modules[module.id] = module
    return modules


def quiz_module(module_id: str) -> QuizModule:
    """A module by id or 404."""
    module = quiz_modules().get(module_id)
    if module is None:
        raise not_found("quiz module")
    return module


@dataclass(frozen=True, slots=True)
class QuizOutcome:
    """Pass/fail only; nothing else leaves this function."""

    passed: bool


def grade_quiz(module: QuizModule, answers: dict[str, list[str]]) -> QuizOutcome:
    """Grade answers in memory. Unknown question ids count as wrong."""
    correct = sum(
        1
        for question in module.questions
        if frozenset(answers.get(question.id, ())) == question.correct
    )
    return QuizOutcome(correct * 100 >= module.pass_ratio_percent * len(module.questions))


async def submit_quiz(
    ctx: AppContext,
    session: AsyncSession,
    actor: Actor,
    module: QuizModule,
    version: str,
    answers: dict[str, list[str]],
    preset: Preset,
) -> tuple[bool, QualificationEvidence | None]:
    """Grade and, on success, store capped, signed quiz evidence."""
    if version != module.version:
        raise unprocessable("quiz_version_mismatch", "The quiz module has changed; reload it.")
    if not actor.principal.is_personal_account:
        raise unprocessable("account_not_personal", "Only personal accounts can qualify.")
    outcome = grade_quiz(module, answers)
    if not outcome.passed:
        return False, None
    now = ctx.clock()
    level = module.granted_level
    months = preset.qualification.validity_for(level)
    row = await store_evidence(
        ctx,
        session,
        tenant=actor.tenant,
        sub=actor.sub,
        level=level,
        source=EvidenceSource.QUIZ,
        achieved_at=now,
        valid_until=add_months(now, months) if months else None,
        module_version=module.module_version,
    )
    await ctx.trail.append(
        session,
        tenant=actor.tenant,
        event_type=TrailEventType.QUALIFICATION_QUIZ,
        actor_sub=actor.sub,
        now=now,
        data={"level": level.name, "module_version": module.module_version},
    )
    return True, row


#: Configuration collection of tenant-specific courses (ADR-0023).
COURSES_COLLECTION = "qualification-courses"


async def tenant_quiz_modules(session: AsyncSession, tenant: str) -> dict[str, QuizModule]:
    """Built-in modules, overridden or extended by the tenant's applied courses.

    Administrators apply courses as configuration documents
    (``qualification-courses/<id>``); a tenant course with the id of a
    built-in module replaces it, so an organisation can adapt questions to
    its own rules. The cap on the granted level (never above Q2) applies to
    every course, built-in or not.
    """
    modules = dict(quiz_modules())
    rows = (
        await session.execute(
            select(ConfigDocument).where(
                ConfigDocument.tenant_id == tenant,
                ConfigDocument.collection == COURSES_COLLECTION,
            )
        )
    ).scalars()
    for row in rows:
        try:
            modules[row.name] = QuizModule.model_validate({**row.spec, "id": row.name})
        except ValueError:  # pragma: no cover - documents are validated on apply
            continue
    return modules


async def tenant_quiz_module(session: AsyncSession, tenant: str, module_id: str) -> QuizModule:
    """One module of the tenant (an applied course wins over the built-in one) or 404."""
    row = (
        await session.execute(
            select(ConfigDocument).where(
                ConfigDocument.tenant_id == tenant,
                ConfigDocument.collection == COURSES_COLLECTION,
                ConfigDocument.name == module_id,
            )
        )
    ).scalar_one_or_none()
    if row is not None:
        return QuizModule.model_validate({**row.spec, "id": row.name})
    return quiz_module(module_id)


def public_view(module: QuizModule, locale: str) -> dict[str, Any]:
    """Public view of a module (no correct answers) in one locale."""
    lang = "de" if locale.lower().startswith("de") else "en"
    return {
        "id": module.id,
        "version": module.version,
        "level": module.granted_level.name,
        "title": module.title.get(lang, module.title["en"]),
        "questions": [
            {
                "id": q.id,
                "text": q.text.get(lang, q.text["en"]),
                "options": [{"id": o.id, "text": getattr(o, lang)} for o in q.options],
                "multiple": len(q.correct) > 1,
            }
            for q in module.questions
        ],
    }
