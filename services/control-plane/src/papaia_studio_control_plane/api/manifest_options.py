"""``GET /api/v1/builder/manifest-options``: choices for the console's manifest form.

Read-only and scoped to the signed-in author (see
:mod:`papaia_studio_control_plane.services.manifest_options`): catalog entries
the author holds the groups for, each with the author-ceiling decision the
release request would reach, the review tier it implies on its own, the
author's teams and the facts of the active preset the form explains.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

from papaia_studio_control_plane.api.schemas import ApprovalEntryOut
from papaia_studio_control_plane.context import ActorDep, ContextDep, SessionDep
from papaia_studio_control_plane.services.manifest_options import manifest_options

__all__ = ["router"]

router = APIRouter(prefix="/builder", tags=["builder"])

Tier = Literal["G", "T", "H", "K"]


class OptionDecisionOut(BaseModel):
    """Whether the author may request a scope (author ceiling) and the tier it implies."""

    allowed: bool
    #: ``ok`` or the core reason code (``qualification_required``, ...).
    reason_code: str
    #: Qualification level the request needs (``Q1``..``Q4``).
    required_level: str
    #: Review tier this scope implies on its own (``risk.scope_tier``).
    tier: Tier


class OptionAuthorOut(BaseModel):
    """The author's usable qualification and the names of their claims."""

    level: str
    state: str
    #: Claim names a view parameter can be bound to (``from_claim``); names only.
    attribute_names: list[str]


class TeamOptionOut(BaseModel):
    """A team the author belongs to."""

    name: str
    display_name: str


class ViewParamOut(BaseModel):
    """A declared parameter of a data view."""

    name: str
    type: str
    required: bool
    enum: list[str | int]


class ViewColumnOut(BaseModel):
    """A result column of a data view."""

    name: str
    #: Type from the view's result schema; ``None`` when the administrator declared none.
    type: str | None = None
    #: Column class when it differs from the view's class; ``None`` otherwise.
    data_class: str | None = None


class ViewOptionOut(BaseModel):
    """A data view the author may use."""

    name: str
    purpose: str
    data_class: str
    aggregating: bool
    identity_mode: str
    columns: list[ViewColumnOut]
    params: list[ViewParamOut]
    #: Employee data with a works council: the purpose category decides its role.
    works_council: bool
    decision: OptionDecisionOut


class ToolAccessOut(OptionDecisionOut):
    """One access mode of a tool, up to the tool's maximum."""

    access: Literal["read", "write", "delete"]


class ToolArgumentOut(BaseModel):
    """One top-level argument of a pinned tool."""

    type: str | None = None
    enum: list[str | int | float] | None = None
    description: str | None = None
    #: Largest number the function takes; the builder loads as many entries as it may.
    maximum: float | None = None


class ToolInputOut(BaseModel):
    """Compact form of a pinned input schema: top-level arguments and the required ones."""

    properties: dict[str, ToolArgumentOut]
    required: list[str]


class ToolFieldOut(BaseModel):
    """One field of the entries a tool answers with."""

    name: str
    #: ``None`` when the schema does not say, or says something else.
    type: Literal["text", "number", "boolean", "date", "datetime"] | None = None
    options: list[str] | None = None


class ToolListOut(BaseModel):
    """A list of entries in the answer of a tool."""

    #: Dotted path from the answer to the list; empty when the answer is the list.
    path: str
    fields: list[ToolFieldOut]


class ToolOptionOut(BaseModel):
    """A pinned tool the author may use."""

    name: str
    description: str
    data_class: str
    max_access: Literal["read", "write", "delete"]
    #: Top-level argument names of the pinned input schema (constraint keys).
    arguments: list[str]
    input_schema: ToolInputOut
    #: Lists of entries in the pinned output schema; empty when it names none.
    output_lists: list[ToolListOut]
    access: list[ToolAccessOut]


class ConnectorOptionOut(BaseModel):
    """A connector with the tools the author may use."""

    name: str
    auth_mode: str
    tools: list[ToolOptionOut]


class LlmOptionOut(BaseModel):
    """An LLM alias the author may use."""

    alias: str
    location: str
    #: Highest data class this alias may receive.
    max_class: str
    #: The alias reads images, so an app may send it documents (ADR-0103).
    images: bool
    decision: OptionDecisionOut
    #: Decision for ``with_data`` (data from views, tools or the store in prompts).
    with_data: OptionDecisionOut


class ExportOptionOut(OptionDecisionOut):
    """A server-side export format."""

    format: Literal["xlsx", "csv", "pdf"]


class EgressOptionOut(OptionDecisionOut):
    """An allowlisted egress target (no URL or recipients: those stay with the administrator)."""

    channel: Literal["workflow", "mail", "web_search", "flow"]
    target: str
    max_class: str


class PurposeCategoriesOut(BaseModel):
    """Purpose categories of the works-council policy."""

    allowed: list[str]
    case_by_case: list[str]
    forbidden: list[str]


class ReviewTierOut(BaseModel):
    """Who approves a tier under the approval rules and the active preset."""

    tier: Tier
    #: Keys of ``entries``; empty where nobody has to approve.
    approver_roles: list[str]
    entries: list[ApprovalEntryOut]
    sla_working_days: int
    post_review: bool
    blocked: bool


class PresetFactsOut(BaseModel):
    """Facts of the active preset that the form explains."""

    name: str
    testgroup_max: int
    reach_review_threshold: int
    offline_max_class: str
    #: Highest class an answer to assistants may have (ADR-0072).
    assistant_max_class: str
    egress_max_class: str
    works_council_enabled: bool
    purpose_categories: PurposeCategoriesOut
    export_rules: dict[str, str]
    review: list[ReviewTierOut]


class ManifestOptionsOut(BaseModel):
    """Choices for the manifest form of the signed-in author."""

    author: OptionAuthorOut
    teams: list[TeamOptionOut]
    views: list[ViewOptionOut]
    connectors: list[ConnectorOptionOut]
    llm_models: list[LlmOptionOut]
    export_formats: list[ExportOptionOut]
    egress_targets: list[EgressOptionOut]
    preset: PresetFactsOut


@router.get(
    "/manifest-options",
    response_model=ManifestOptionsOut,
    summary="What the signed-in author may choose in the manifest form",
)
async def get_manifest_options(
    ctx: ContextDep, session: SessionDep, actor: ActorDep
) -> ManifestOptionsOut:
    """Catalog entries, teams and preset facts for the builder's manifest form (read-only)."""
    options = await manifest_options(ctx, session, actor)
    return ManifestOptionsOut.model_validate(
        {
            "author": options.author,
            "teams": options.teams,
            "views": options.views,
            "connectors": options.connectors,
            "llm_models": options.llm_models,
            "export_formats": options.export_formats,
            "egress_targets": options.egress_targets,
            "preset": options.preset,
        }
    )
