"""Preset editor support (C6) and the builder prompt pack route (S3).

``POST /presets:validate`` gives the console's editor the same verdict the
proposal would get (floors included) without proposing anything.
``GET /policies/{id}/diff`` shows a proposal against the active preset with
the changes that *weaken* protection marked, so the second person sees what
they are asked to accept. ``POST /presets:diff`` gives the proposer the same
view before proposing, so nobody proposes a weakening by accident. Proposal
and approval stay on ``/policies``.

The weakening marks are a reading aid, not a gate: the approval is four
eyes for every preset change anyway. The rules are deliberately simple:
a lower k, a higher class ceiling, fewer approvers, a shorter period, a lower
sample rate or a protection switched off counts as weaker.
"""

from __future__ import annotations

import difflib
import json
import uuid
from typing import Annotated, Any, Literal

import yaml
from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from papaia_studio_control_plane.context import ActorDep, ContextDep, SessionDep
from papaia_studio_control_plane.errors import not_found, unprocessable
from papaia_studio_control_plane.models import PolicyVersion
from papaia_studio_control_plane.roles import COMPLIANCE_READERS, Role
from papaia_studio_control_plane.services import policies
from papaia_studio_core._yaml import YamlDocumentError, load_yaml_document
from papaia_studio_core.classes import DataClass
from papaia_studio_core.presets import PresetError, parse_preset
from papaia_studio_core.promptpack import prompt_pack

__all__ = ["builder_router", "router"]

router = APIRouter(tags=["policies"])
builder_router = APIRouter(prefix="/builder", tags=["builder"])
_READERS = (Role.PLATFORM_ADMIN, *COMPLIANCE_READERS)
_CLASS_ORDER = {c.value: i for i, c in enumerate(DataClass)}
#: Numeric fields where a *smaller* value is weaker.
_SMALLER_WEAKER = ("k_min", "review_sample_rate", "objection_period_days", "role_minimums")
#: Switches whose ``true`` protects.
_PROTECTING_SWITCHES = ("works_council.enabled", "employee_data_views_only")
#: Switches whose ``true`` opens something.
_OPENING_SWITCHES = ("post_review.enabled", "builder_clients_enabled")


class PresetYamlIn(BaseModel):
    """A preset document as YAML."""

    model_config = ConfigDict(extra="forbid")

    yaml: Annotated[str, Field(min_length=1, max_length=200_000)]


class PresetIssueOut(BaseModel):
    """One problem."""

    field: str
    code: str
    message_key: str


class PresetValidationOut(BaseModel):
    """Whether the document would be accepted as a proposal.

    ``document`` is the parsed YAML mapping (also when it breaks a floor), so
    the console's form can follow edits made in its YAML tab without a second
    YAML parser in the browser; ``None`` when the text is not a YAML mapping.
    """

    valid: bool
    errors: list[PresetIssueOut]
    document: dict[str, Any] | None = None


@router.post("/presets:validate", response_model=PresetValidationOut)
async def validate_preset(body: PresetYamlIn, actor: ActorDep) -> PresetValidationOut:
    """Validate a preset document (floors included) without proposing it."""
    actor.require_role(*_READERS)
    document = _document(body.yaml)
    try:
        parse_preset(body.yaml)
    except PresetError as exc:
        issues = list(exc.issues) or []
        errors = [
            PresetIssueOut(field=i.field, code=i.code, message_key=i.message_key) for i in issues
        ] or [PresetIssueOut(field="", code="preset.invalid", message_key="preset.invalid")]
        return PresetValidationOut(valid=False, errors=errors, document=document)
    return PresetValidationOut(valid=True, errors=[], document=document)


def _document(text: str) -> dict[str, Any] | None:
    """The YAML mapping as JSON-compatible data, or ``None``."""
    try:
        data, _ = load_yaml_document(text)
    except YamlDocumentError:
        return None
    if not isinstance(data, dict):
        return None
    try:
        # Round trip through JSON: YAML dates and other non-JSON scalars become strings.
        loaded: Any = json.loads(json.dumps(data, default=str))
    except (TypeError, ValueError):
        return None
    return loaded if isinstance(loaded, dict) else None


def _flatten(value: Any, prefix: str = "") -> dict[str, Any]:
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for key, item in value.items():
            out.update(_flatten(item, f"{prefix}.{key}" if prefix else str(key)))
        return out
    return {prefix: value}


def weakens(field: str, old: Any, new: Any) -> bool:  # noqa: PLR0911 - one rule per kind
    """Whether changing ``field`` from ``old`` to ``new`` lowers protection (reading aid)."""
    if field in _PROTECTING_SWITCHES:
        return old is True and new is not True
    if field in _OPENING_SWITCHES:
        return new is True and old is not True
    if isinstance(old, str) and isinstance(new, str) and {old, new} <= set(_CLASS_ORDER):
        # Class ceilings: a higher ceiling lets more through.
        return _CLASS_ORDER[new] > _CLASS_ORDER[old]
    leaf = field.rsplit(".", 1)[-1]
    if isinstance(old, int | float) and isinstance(new, int | float):
        if leaf in _SMALLER_WEAKER or field.split(".", 1)[0] in _SMALLER_WEAKER:
            return new < old
        return False
    if isinstance(old, list) and isinstance(new, list):
        if "approver" in field or field.endswith("forbidden"):
            return bool(set(map(str, old)) - set(map(str, new)))
        if field.endswith("allowed"):
            return bool(set(map(str, new)) - set(map(str, old)))
    return old is not None and new is None


class PolicyChangeOut(BaseModel):
    """One changed field."""

    field: str
    old: Any
    new: Any
    weakens: bool


class PolicyDiffOut(BaseModel):
    """A proposal against the active preset."""

    unified_diff: str
    changes: list[PolicyChangeOut]


def diff_presets(active: dict[str, Any], proposed: dict[str, Any]) -> PolicyDiffOut:
    """Unified YAML diff plus one entry per changed leaf, weakening ones marked."""
    old_text = yaml.safe_dump(active, sort_keys=True, allow_unicode=True).splitlines(True)
    new_text = yaml.safe_dump(proposed, sort_keys=True, allow_unicode=True).splitlines(True)
    unified = "".join(difflib.unified_diff(old_text, new_text, "active", "proposed"))
    old_flat, new_flat = _flatten(active), _flatten(proposed)
    changes = [
        PolicyChangeOut(
            field=field,
            old=old_flat.get(field),
            new=new_flat.get(field),
            weakens=weakens(field, old_flat.get(field), new_flat.get(field)),
        )
        for field in sorted(set(old_flat) | set(new_flat))
        if old_flat.get(field) != new_flat.get(field)
    ]
    return PolicyDiffOut(unified_diff=unified, changes=changes)


@router.get("/policies/{policy_id}/diff", response_model=PolicyDiffOut)
async def policy_diff(
    policy_id: uuid.UUID,
    ctx: ContextDep,
    session: SessionDep,
    actor: ActorDep,
    against: Annotated[Literal["active"], Query()] = "active",
) -> PolicyDiffOut:
    """Differences of a policy version against the active preset."""
    actor.require_role(*_READERS)
    row = (
        await session.execute(
            select(PolicyVersion).where(
                PolicyVersion.tenant_id == actor.tenant, PolicyVersion.id == policy_id
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise not_found("policy")
    active = await policies.active_preset(ctx, session, actor.tenant)
    return diff_presets(
        active.model_dump(mode="json"), parse_preset(row.content).model_dump(mode="json")
    )


@router.post("/presets:diff", response_model=PolicyDiffOut)
async def preview_preset_diff(
    body: PresetYamlIn, ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> PolicyDiffOut:
    """Differences of an unsaved preset document against the active preset.

    Answers ``422 invalid_preset`` for a document that would not validate: a
    diff of an invalid preset would show changes that can never take effect.
    """
    actor.require_role(*_READERS)
    try:
        proposed = parse_preset(body.yaml)
    except PresetError as exc:
        raise unprocessable("invalid_preset", "the preset does not validate") from exc
    active = await policies.active_preset(ctx, session, actor.tenant)
    return diff_presets(active.model_dump(mode="json"), proposed.model_dump(mode="json"))


class PromptPackOut(BaseModel):
    """Rules for building apps with any chat assistant, plus the vetted libraries (S3)."""

    locale: str
    markdown: str
    libraries: list[dict[str, Any]]


@builder_router.get("/prompt-pack", response_model=PromptPackOut)
async def builder_prompt_pack(
    actor: ActorDep, locale: Annotated[Literal["de", "en"] | None, Query()] = None
) -> PromptPackOut:
    """The prompt pack in the caller's language (read-only, no personal data)."""
    del actor  # any signed-in person may read it
    pack = prompt_pack(locale)
    return PromptPackOut(
        locale=str(pack["locale"]),
        markdown=str(pack["markdown"]),
        libraries=[dict(lib) for lib in pack.get("libraries", [])],
    )
