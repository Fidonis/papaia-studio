"""App manifest models (spec sections 5.2 and 10).

The manifest (``papaia-studio.yaml``) is the only place where an app declares what
it wants to do. Everything else in the platform (scopes, risk tier, review
diff, gateway enforcement) is derived from these models, so validation is
deliberately strict:

* unknown keys are rejected everywhere (``extra="forbid"``), so a typo such as
  ``constraint:`` instead of ``constraints:`` cannot silently drop a limit;
* booleans and integers are strict (``"yes"`` is not ``true``);
* identifiers are matched against narrow patterns so that they can be embedded
  in canonical scope strings and space-separated token claims unambiguously;
* YAML aliases and duplicate keys are rejected by :func:`load_manifest`.

Semantic rules that need context (risk tier, preset, bundle contents) live in
:mod:`papaia_studio_core.checks.manifest_lint`, not here.

The committed JSON Schema ``schema/manifest.v1.json`` is generated from these
models by :func:`manifest_json_schema`; a test asserts the two never drift.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    StrictStr,
    ValidationError,
    field_validator,
    model_validator,
)

from papaia_studio_core._yaml import YamlDocumentError, load_yaml_document
from papaia_studio_core.classes import DataClass

__all__ = [
    "API_VERSION",
    "MANIFEST_FILENAME",
    "MANIFEST_SCHEMA_ID",
    "Access",
    "ColumnType",
    "Criticality",
    "HOME_SCREEN_COLORS",
    "HomeScreenColor",
    "HomeScreenIcon",
    "HomeScreenSpec",
    "EgressChannel",
    "EgressPermission",
    "ExportFormat",
    "ExportPermission",
    "HandoverLink",
    "LlmPermission",
    "LlmSpec",
    "Manifest",
    "ManifestError",
    "ManifestIssue",
    "MediaCapture",
    "MediaPermission",
    "Metadata",
    "OfflineSpec",
    "ParamBinding",
    "Permission",
    "Reach",
    "ArgumentConstraint",
    "ASSISTANT_QUERY_PATTERN",
    "AssistantBinding",
    "AssistantExamples",
    "AssistantGroupSummary",
    "AssistantInput",
    "AssistantInputType",
    "AssistantQuery",
    "AssistantSource",
    "AssistantSpec",
    "LocalDescription",
    "LocalText",
    "GrantSubject",
    "GrantSubjectKind",
    "RowScope",
    "StepHandover",
    "TableAssignment",
    "Spec",
    "StoreColumn",
    "StoreGrant",
    "StorePermission",
    "StoreSpec",
    "StoreTable",
    "TableOperation",
    "TestsSpec",
    "ToolPermission",
    "ViewPermission",
    "Visibility",
    "load_manifest",
    "manifest_from_mapping",
    "manifest_json_schema",
    "render_manifest_json_schema",
    "may_assign",
    "person_ref",
    "table_access",
]

API_VERSION = "papaia-studio/v1"
MANIFEST_FILENAME = "papaia-studio.yaml"
MANIFEST_SCHEMA_ID = "urn:papaia-studio:schema:manifest:v1"

#: Upper bound for manifest source text. Manifests are small; a large input is
#: either a mistake or an attempt to exhaust the parser.
MAX_MANIFEST_BYTES = 256 * 1024

# ---------------------------------------------------------------------------
# Identifier grammar. Kept narrow on purpose: these values end up inside
# canonical scope strings (``tool:<connector>/<tool>:<access>``) and inside
# space-separated JWT claims, so ``/``, ``:``, whitespace and control
# characters must be impossible where they would create ambiguity.
# ---------------------------------------------------------------------------
SLUG_PATTERN = r"^[a-z0-9-]{3,40}$"
NAME_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$"
EGRESS_TARGET_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$"
SQL_IDENT_PATTERN = r"^[a-z][a-z0-9_]{0,62}$"
CLAIM_PATTERN = r"^[A-Za-z_][A-Za-z0-9_.:-]{0,63}$"
LABEL_PATTERN = r"^[a-z0-9][a-z0-9_.-]{0,62}$"
# Group names come from the IdP (Keycloak uses "/parent/child", Entra uses
# GUIDs or display names) and therefore allow more characters, but never
# control characters or leading/trailing whitespace.
GROUP_PATTERN = r"^[^\s\x00-\x1f\x7f](?:[^\x00-\x1f\x7f]{0,254}[^\s\x00-\x1f\x7f])?$"
PATH_PATTERN = r"^[A-Za-z0-9_.\-][A-Za-z0-9_.\-/]{0,254}$"
SDK_RANGE_PATTERN = r"^[\^~]?\d+(?:\.\d+){0,2}$"

Name = Annotated[str, Field(pattern=NAME_PATTERN)]
EgressTarget = Annotated[str, Field(pattern=EGRESS_TARGET_PATTERN)]
SqlIdent = Annotated[str, Field(pattern=SQL_IDENT_PATTERN)]
ClaimName = Annotated[str, Field(pattern=CLAIM_PATTERN)]
Label = Annotated[str, Field(pattern=LABEL_PATTERN)]
#: Why the author holds a column or table not to be personal data although its
#: name reads so or its class was personal before (a builder declaration, ADR-0061).
NotPersonalReason = Annotated[str, Field(min_length=1, max_length=500)]
GroupName = Annotated[str, Field(pattern=GROUP_PATTERN)]
Scalar = StrictStr | StrictInt | StrictBool


def _check_relative_path(value: str) -> str:
    """Reject absolute paths, traversal and empty segments in bundle paths."""
    segments = value.split("/")
    if value.startswith("/") or any(seg in {"", ".", ".."} for seg in segments):
        raise ValueError("must be a normalized relative path inside the bundle")
    return value


RelPath = Annotated[str, Field(pattern=PATH_PATTERN)]


def _unique(values: Iterable[Any], what: str) -> None:
    seen: set[Any] = set()
    for value in values:
        if value in seen:
            raise ValueError(f"duplicate {what}: {value!r}")
        seen.add(value)


class _Model(BaseModel):
    """Base for all manifest models: immutable and closed."""

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        populate_by_name=True,
        str_strip_whitespace=False,
        validate_default=True,
    )


# ---------------------------------------------------------------------------
# Enumerations
# ---------------------------------------------------------------------------


class Access(StrEnum):
    """Access mode of a connector tool. Ordered read < write < delete."""

    READ = "read"
    WRITE = "write"
    DELETE = "delete"

    @property
    def is_mutating(self) -> bool:
        """True for access modes that change downstream data."""
        return self is not Access.READ


class Reach(StrEnum):
    """Who can run the app. Ordered by audience size."""

    PRIVATE = "private"
    TESTGROUP = "testgroup"
    TEAM = "team"
    DEPARTMENT = "department"
    ORG = "org"

    @property
    def rank(self) -> int:
        """Position on the reach scale (0 = private)."""
        return list(Reach).index(self)


class Criticality(StrEnum):
    """Business criticality of an app (spec section 6.4)."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class ExportFormat(StrEnum):
    """Server-side export formats produced by the gateway exporter."""

    XLSX = "xlsx"
    CSV = "csv"
    PDF = "pdf"


class EgressChannel(StrEnum):
    """Egress channels; each is its own classified permission (principle 4)."""

    WORKFLOW = "workflow"
    MAIL = "mail"
    WEB_SEARCH = "web_search"
    #: Start or signal a papaia Flow workflow as the person (ADR-0071).
    FLOW = "flow"


class ColumnType(StrEnum):
    """Column types for app store tables."""

    TEXT = "text"
    INTEGER = "integer"
    DECIMAL = "decimal"
    BOOLEAN = "boolean"
    DATE = "date"
    DATETIME = "datetime"
    PRINCIPAL = "principal"
    JSON = "json"
    #: Id of a photo or a file uploaded through the shell (ADR-0042, ADR-0117).
    #: The gateway accepts only attachment ids of the same app, and the row label
    #: joins the label of the attachment, so neither can be laundered into a
    #: lower-class row.
    ATTACHMENT = "attachment"


class MediaCapture(StrEnum):
    """Device media an app may ask the shell to capture (ADR-0042, ADR-0090, ADR-0117)."""

    PHOTO = "photo"
    #: Spoken words turned into text; the recording itself is never kept.
    SPEECH = "speech"
    #: A document the person picks in the shell (PDF, picture, text, Office
    #: file); checked by content and optionally scanned before storage (ADR-0117).
    FILE = "file"


#: Limits of ``max_bytes`` on attachment columns (contract section 2.1).
ATTACHMENT_MIN_BYTES = 1024
ATTACHMENT_MAX_BYTES = 10 * 1024 * 1024
ATTACHMENT_DEFAULT_BYTES = 5 * 1024 * 1024


# ---------------------------------------------------------------------------
# Permissions (spec section 5.2)
# ---------------------------------------------------------------------------


class ArgumentConstraint(_Model):
    """Restriction on one call argument, enforced by the gateway.

    ``in`` and ``eq`` are mutually exclusive. ``prefix`` applies to string
    arguments; ``max_rows`` caps an integer row-limit argument and is also
    returned as an obligation so that the gateway truncates results.
    """

    in_: tuple[Scalar, ...] | None = Field(default=None, alias="in", min_length=1, max_length=256)
    eq: Scalar | None = None
    prefix: Annotated[str, Field(min_length=1, max_length=512)] | None = None
    max_rows: Annotated[StrictInt, Field(ge=1, le=100_000)] | None = None

    @model_validator(mode="after")
    def _at_least_one(self) -> ArgumentConstraint:
        if self.in_ is None and self.eq is None and self.prefix is None and self.max_rows is None:
            raise ValueError("a constraint needs at least one of: in, eq, prefix, max_rows")
        if self.in_ is not None and self.eq is not None:
            raise ValueError("'in' and 'eq' are mutually exclusive")
        return self


ConstraintKey = Annotated[
    str, Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*$")
]


class ToolPermission(_Model):
    """Access to tools of a registered connector."""

    kind: Literal["tool"]
    connector: Name
    tools: tuple[Name, ...] = Field(min_length=1, max_length=64)
    access: Access = Access.READ
    constraints: dict[ConstraintKey, ArgumentConstraint] = Field(default_factory=dict)

    @field_validator("tools")
    @classmethod
    def _unique_tools(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        _unique(value, "tool")
        return value


class ParamBinding(_Model):
    """Binds a data-view parameter to a claim of the caller or a fixed value."""

    from_claim: ClaimName | None = None
    value: Scalar | None = None

    @model_validator(mode="after")
    def _exactly_one(self) -> ParamBinding:
        if (self.from_claim is None) == (self.value is None):
            raise ValueError("exactly one of 'from_claim' or 'value' is required")
        return self


class ViewPermission(_Model):
    """Access to an admin-curated data view."""

    kind: Literal["view"]
    view: Name
    params: dict[ClaimName, ParamBinding] = Field(default_factory=dict)


class LlmPermission(_Model):
    """Use of logical LLM model aliases from the LLM catalog.

    ``with_data`` allows connector/view data in prompts. ``tool_use`` lets the
    model invoke the app's declared tool scopes (see ADR-0006); together with
    a write-capable tool this is a critical-tier trigger. ``company_memory``
    lets the platform add what the company keeps to the request (ADR-0102).
    """

    kind: Literal["llm"]
    models: tuple[Name, ...] = Field(min_length=1, max_length=16)
    with_data: StrictBool = False
    tool_use: StrictBool = False
    company_memory: StrictBool = False

    @field_validator("models")
    @classmethod
    def _unique_models(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        _unique(value, "model")
        return value


class StorePermission(_Model):
    """Access to app store tables declared in ``spec.store``."""

    kind: Literal["store"]
    tables: tuple[SqlIdent, ...] = Field(min_length=1, max_length=64)

    @field_validator("tables")
    @classmethod
    def _unique_tables(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        _unique(value, "table")
        return value


class ExportPermission(_Model):
    """Server-side export of data into files."""

    kind: Literal["export"]
    formats: tuple[ExportFormat, ...] = Field(min_length=1)

    @field_validator("formats")
    @classmethod
    def _unique_formats(cls, value: tuple[ExportFormat, ...]) -> tuple[ExportFormat, ...]:
        _unique(value, "format")
        return value


class EgressPermission(_Model):
    """Data leaving the platform through a channel to named targets."""

    kind: Literal["egress"]
    channel: EgressChannel
    targets: tuple[EgressTarget, ...] = Field(min_length=1, max_length=32)

    @field_validator("targets")
    @classmethod
    def _unique_targets(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        _unique(value, "target")
        return value


class MediaPermission(_Model):
    """Capture of device media through the shell, never inside the app frame.

    The frame keeps ``allow`` empty; the shell opens its own dialog, strips
    location and device data and uploads the result (ADR-0042). Speech is
    turned into text and the recording is dropped (ADR-0090). ``class`` is
    how sensitive the author expects the captured content to be; it labels
    every attachment and raises the frame that receives a spoken text. It is
    optional in the model so that a missing class is reported as the
    dedicated, explainable finding ``manifest.media_class_missing`` instead of
    a generic schema error.
    """

    kind: Literal["media"]
    capture: tuple[MediaCapture, ...] = Field(min_length=1, max_length=4)
    class_: DataClass | None = Field(default=None, alias="class")

    @field_validator("capture")
    @classmethod
    def _unique_capture(cls, value: tuple[MediaCapture, ...]) -> tuple[MediaCapture, ...]:
        _unique(value, "capture kind")
        return value


Permission = Annotated[
    ToolPermission
    | ViewPermission
    | LlmPermission
    | StorePermission
    | ExportPermission
    | EgressPermission
    | MediaPermission,
    Field(discriminator="kind"),
]

# ---------------------------------------------------------------------------
# Metadata and spec (spec section 10)
# ---------------------------------------------------------------------------


class Metadata(_Model):
    """Descriptive and governance metadata."""

    slug: Annotated[str, Field(pattern=SLUG_PATTERN)]
    name: Annotated[str, Field(min_length=1, max_length=120)]
    description: Annotated[str, Field(max_length=2000)] = ""
    team: Name
    purpose: Annotated[str, Field(min_length=1, max_length=500)] | None = None
    purpose_category: Label | None = None
    retention_days: Annotated[StrictInt, Field(ge=1, le=36_500)] | None = None
    criticality: Criticality = Criticality.LOW
    report_relevant: StrictBool = False
    #: Every change needs a review, also text-only changes (S11: IFS, ISO 9001,
    #: internal audit). Evaluated by :func:`papaia_studio_core.diff.capability_diff`.
    audit_relevant: StrictBool = False
    labels: tuple[Label, ...] = Field(default=(), max_length=32)


class Visibility(_Model):
    """Reach of the app. ``users`` lists subjects of a test group."""

    reach: Reach = Reach.PRIVATE
    groups: tuple[GroupName, ...] = Field(default=(), max_length=64)
    users: tuple[Annotated[str, Field(min_length=1, max_length=255)], ...] = Field(
        default=(), max_length=64
    )

    @model_validator(mode="after")
    def _users_only_for_testgroup(self) -> Visibility:
        if self.users and self.reach is not Reach.TESTGROUP:
            raise ValueError("'users' is only allowed with reach 'testgroup'")
        _unique(self.groups, "group")
        _unique(self.users, "user")
        return self


class StoreColumn(_Model):
    """A column of an app store table."""

    name: SqlIdent
    type: ColumnType
    personal: StrictBool = False
    class_: DataClass | None = Field(default=None, alias="class")
    #: The author's declaration that the column holds no personal data, with the
    #: reason. Recorded for reviewers and the trail; it never lowers a class itself.
    not_personal: NotPersonalReason | None = None
    #: Size cap for ``attachment`` columns; ``None`` means the default of 5 MiB.
    max_bytes: (
        Annotated[StrictInt, Field(ge=ATTACHMENT_MIN_BYTES, le=ATTACHMENT_MAX_BYTES)] | None
    ) = None

    @model_validator(mode="after")
    def _max_bytes_only_for_attachments(self) -> StoreColumn:
        if self.max_bytes is not None and self.type is not ColumnType.ATTACHMENT:
            raise ValueError("'max_bytes' is only allowed for columns of type 'attachment'")
        if self.not_personal is not None and self.effective_class >= DataClass.PERSONAL:
            raise ValueError("'not_personal' contradicts a personal column")
        return self

    @property
    def attachment_max_bytes(self) -> int | None:
        """Effective size cap of an attachment column (``None`` for other types)."""
        if self.type is not ColumnType.ATTACHMENT:
            return None
        return self.max_bytes if self.max_bytes is not None else ATTACHMENT_DEFAULT_BYTES

    @property
    def effective_class(self) -> DataClass:
        """Declared class, raised to ``personal`` for personal columns."""
        declared = self.class_ or DataClass.PUBLIC
        if self.personal and declared < DataClass.PERSONAL:
            return DataClass.PERSONAL
        return declared


class GrantSubjectKind(StrEnum):
    """Who a table grant is for (spec S-10)."""

    #: The app's owners (the author and the owners of the release).
    OWNER = "owner"
    #: Members of one directory group (the ``groups`` of the sign-in).
    GROUP = "group"
    #: Every person who may open the app (ADR-0093). Never a kiosk device, a
    #: service account or a person the app is not shared with.
    AUDIENCE = "audience"


class RowScope(StrEnum):
    """Which rows a table grant reaches."""

    ALL = "all"
    #: Only rows the person created (system column ``_owner_sub``).
    OWN = "own"
    #: Rows the person created and rows assigned to them (``_assignee_sub``,
    #: ADR-0104); only for a table with ``assignment``.
    INVOLVED = "involved"

    @property
    def rank(self) -> int:
        """Order from narrow to wide: own, involved, all."""
        return ("own", "involved", "all").index(self.value)


class TableOperation(StrEnum):
    """Operations on an app table that a grant allows one by one."""

    READ = "read"
    INSERT = "insert"
    UPDATE = "update"
    DELETE = "delete"


class GrantSubject(_Model):
    """The subject of a table grant.

    The owner, one group (with its display name) or everybody who may open
    the app as a person (``audience``).
    """

    kind: GrantSubjectKind
    id: GroupName | None = None
    #: Display name shown in the builder and the review; never used for decisions.
    label: Annotated[str, Field(min_length=1, max_length=120)] | None = None

    @model_validator(mode="after")
    def _id_matches_kind(self) -> GrantSubject:
        if self.kind is GrantSubjectKind.GROUP and self.id is None:
            raise ValueError("a group grant needs the group 'id'")
        if self.kind is not GrantSubjectKind.GROUP and (
            self.id is not None or self.label is not None
        ):
            raise ValueError(f"an {self.kind.value} grant takes neither 'id' nor 'label'")
        return self

    @property
    def key(self) -> str:
        """Stable identity of the subject (``owner``, ``audience`` or ``group:<id>``)."""
        return self.kind.value if self.id is None else f"{self.kind.value}:{self.id}"


class StoreGrant(_Model):
    """Rights of one subject on one app table (spec S-10).

    Every right defaults to ``false``: a grant names what it allows.
    """

    who: GrantSubject
    read: StrictBool = False
    insert: StrictBool = False
    update: StrictBool = False
    delete: StrictBool = False
    #: May say whom an entry is assigned to (ADR-0104); needs ``read`` and ``rows: all``.
    assign: StrictBool = False
    rows: RowScope = RowScope.ALL

    @model_validator(mode="after")
    def _allows_something(self) -> StoreGrant:
        if not self.operations:
            raise ValueError("a grant must allow at least one of read, insert, update, delete")
        if self.assign and not (self.read and self.rows is RowScope.ALL):
            # Whoever assigns decides about everybody's entries, so they see them.
            raise ValueError("'assign' needs 'read' and 'rows: all'")
        return self

    @property
    def operations(self) -> frozenset[TableOperation]:
        """The operations this grant allows."""
        return frozenset(op for op in TableOperation if getattr(self, op.value))


#: What a table without grants allows: everything to the owners, nothing to others.
_OWNER_DEFAULT = (
    StoreGrant(
        who=GrantSubject(kind=GrantSubjectKind.OWNER),
        read=True,
        insert=True,
        update=True,
        delete=True,
    ),
)


class HandoverLink(_Model):
    """Which field of the process gets the address of the entry, and the screen it opens."""

    field: Annotated[str, Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")]
    screen: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,40}$")]


class StepHandover(_Model):
    """A confirmation that hands the entry over to a papaia Flow process (ADR-0113).

    When ``step``, one of the ``confirm`` columns, gets its first value, the
    gateway starts ``target`` as the person who confirmed, once, with the
    values of the named columns. The mapping is reviewed with the release; an
    app never names it in a call.
    """

    step: SqlIdent
    target: EgressTarget
    #: Names of the process and the column each one gets.
    fields: Annotated[
        dict[Annotated[str, Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")], SqlIdent],
        Field(max_length=50),
    ] = Field(default_factory=dict)
    link: HandoverLink | None = None


class TableAssignment(_Model):
    """Entries of a table are assigned to a person who confirms them (ADR-0104).

    The assignment is no column: no insert or update can touch it, only
    ``store.assign`` by a grant with ``assign``. While an entry is assigned, the
    person it is assigned to may change the ``confirm`` columns and nothing
    else; whoever created it may change it only while it is assigned to nobody.
    """

    confirm: tuple[SqlIdent, ...] = Field(min_length=1, max_length=16)
    #: Screen of the app that lists a person's own entries; tasks open it.
    screen: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,40}$")] | None = None
    #: Confirmations that hand the entry over to a process (ADR-0113).
    handover: tuple[StepHandover, ...] = Field(default=(), max_length=16)

    @field_validator("confirm")
    @classmethod
    def _unique_columns(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        _unique(value, "confirmation column")
        return value

    @model_validator(mode="after")
    def _handover_on_steps(self) -> TableAssignment:
        _unique((h.step for h in self.handover), "hand-over step")
        foreign = sorted({h.step for h in self.handover} - set(self.confirm))
        if foreign:
            raise ValueError("a hand-over needs a confirmation column: " + ", ".join(foreign))
        return self

    def handover_of(self, step: str) -> StepHandover | None:
        """The hand-over of one confirmation column, if it has one."""
        return next((h for h in self.handover if h.step == step), None)


class StoreTable(_Model):
    """An app store table; its class is the floor for every row.

    ``grants`` decide who may read and change the table's rows. Without
    grants only the app's owners may do anything; everybody else nothing.
    """

    name: SqlIdent
    columns: tuple[StoreColumn, ...] = Field(min_length=1, max_length=256)
    class_: DataClass = Field(default=DataClass.INTERNAL, alias="class")
    grants: tuple[StoreGrant, ...] = Field(default=(), max_length=64)
    assignment: TableAssignment | None = None
    #: The author's declaration that the table holds no personal data, with the
    #: reason, after its class was lowered below ``personal`` (ADR-0061).
    not_personal: NotPersonalReason | None = None

    @model_validator(mode="after")
    def _not_personal_fits(self) -> StoreTable:
        if self.not_personal is not None and self.holds_personal_data:
            raise ValueError("'not_personal' contradicts a table that holds personal data")
        return self

    @property
    def not_personal_declarations(self) -> tuple[tuple[str | None, str], ...]:
        """``(column or None for the table, reason)`` of every declaration on this table."""
        own: tuple[tuple[str | None, str], ...] = (
            () if self.not_personal is None else ((None, self.not_personal),)
        )
        return own + tuple(
            (c.name, c.not_personal) for c in self.columns if c.not_personal is not None
        )

    @model_validator(mode="after")
    def _assignment_fits(self) -> StoreTable:
        if self.assignment is None:
            if any(g.assign or g.rows is RowScope.INVOLVED for g in self.grants):
                raise ValueError("'assign' and 'rows: involved' need 'assignment' on the table")
            return self
        missing = set(self.assignment.confirm) - {c.name for c in self.columns}
        if missing:
            raise ValueError("unknown confirmation column(s): " + ", ".join(sorted(missing)))
        kinds = {c.name: c.type for c in self.columns}
        for handover in self.assignment.handover:
            if kinds[handover.step] is not ColumnType.DATETIME:
                # The time of the confirmation, not its photo, is what goes on.
                raise ValueError(f"the hand-over step {handover.step!r} needs a datetime column")
            unknown = sorted(set(handover.fields.values()) - set(kinds))
            if unknown:
                raise ValueError("unknown hand-over column(s): " + ", ".join(unknown))
            files = sorted(
                c
                for c in handover.fields.values()
                if kinds[c] in {ColumnType.ATTACHMENT, ColumnType.JSON}
            )
            if files:
                # Flow takes text, numbers, dates and yes/no; the link leads to a photo.
                raise ValueError(
                    "attachment and JSON columns cannot be handed over: " + ", ".join(files)
                )
        return self

    @field_validator("columns")
    @classmethod
    def _unique_columns(cls, value: tuple[StoreColumn, ...]) -> tuple[StoreColumn, ...]:
        _unique((c.name for c in value), "column")
        return value

    @field_validator("grants")
    @classmethod
    def _unique_grants(cls, value: tuple[StoreGrant, ...]) -> tuple[StoreGrant, ...]:
        _unique((g.who.key for g in value), "grant subject")
        return value

    @property
    def effective_grants(self) -> tuple[StoreGrant, ...]:
        """The declared grants, or the owner default when none are declared."""
        if self.grants:
            return self.grants
        if self.assignment is not None:
            return tuple(g.model_copy(update={"assign": True}) for g in _OWNER_DEFAULT)
        return _OWNER_DEFAULT

    @property
    def holds_personal_data(self) -> bool:
        """True when any column is personal, the class is at least ``personal`` or
        entries are assigned to a person."""
        return self.assignment is not None or self.effective_class >= DataClass.PERSONAL

    @property
    def effective_class(self) -> DataClass:
        """Highest of the table class and all column classes."""
        result = self.class_
        for column in self.columns:
            result = max(result, column.effective_class)
        return result


def _grant_matches(
    who: GrantSubject, *, is_owner: bool, groups: frozenset[str], audience: bool
) -> bool:
    """Whether a grant is for this caller."""
    match who.kind:
        case GrantSubjectKind.OWNER:
            return is_owner
        case GrantSubjectKind.GROUP:
            return who.id in groups
        case GrantSubjectKind.AUDIENCE:
            return audience


def table_access(
    table: StoreTable, *, is_owner: bool, groups: frozenset[str], audience: bool = False
) -> dict[TableOperation, RowScope]:
    """The operations a person may run on ``table`` and the rows each reaches.

    An operation missing from the result is not allowed. When several grants
    match, the widest row scope wins (``all`` over ``involved`` over ``own``). A table without
    grants allows everything to the owners and nothing to anybody else.

    ``audience`` says that the caller is a person (not a device or a service
    account) whom the policy decision let into the app. It defaults to
    ``False``, so a caller that does not know the subject never widens it.
    """
    result: dict[TableOperation, RowScope] = {}
    for grant in table.effective_grants:
        if not _grant_matches(grant.who, is_owner=is_owner, groups=groups, audience=audience):
            continue
        for operation in grant.operations:
            known = result.get(operation)
            if known is None or grant.rows.rank > known.rank:
                result[operation] = grant.rows
    return result


#: Namespace of :func:`person_ref`; another value would change every reference.
_PERSON_REFS = uuid.UUID("6f0b7a52-2f0e-5c0e-9d55-0a1c8f6f3b11")


def person_ref(tenant: str, app_id: str, sub: str) -> str:
    """What an app gets instead of a subject: equal within one app, unrelated between apps."""
    return str(uuid.uuid5(_PERSON_REFS, "\x1f".join((tenant, app_id, sub))))


def may_assign(
    table: StoreTable, *, is_owner: bool, groups: frozenset[str], audience: bool = False
) -> bool:
    """Whether a grant lets the caller say whom entries of ``table`` are assigned to."""
    return table.assignment is not None and any(
        grant.assign
        and _grant_matches(grant.who, is_owner=is_owner, groups=groups, audience=audience)
        for grant in table.effective_grants
    )


class StoreSpec(_Model):
    """App store declaration."""

    tables: tuple[StoreTable, ...] = Field(default=(), max_length=64)

    @field_validator("tables")
    @classmethod
    def _unique_tables(cls, value: tuple[StoreTable, ...]) -> tuple[StoreTable, ...]:
        _unique((t.name for t in value), "table")
        return value


class OfflineSpec(_Model):
    """Store tables whose inserts may be queued offline by the shell (C2).

    Insert only: no offline reads, updates or deletes. The table class must
    stay at or below the preset's ``offline_max_class`` (checked by the
    manifest lint and again by the gateway).
    """

    tables: tuple[SqlIdent, ...] = Field(min_length=1, max_length=16)

    @field_validator("tables")
    @classmethod
    def _unique_tables(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        _unique(value, "offline table")
        return value


class HomeScreenIcon(StrEnum):
    """Symbols an app can carry on a home screen (ADR-0105).

    A fixed set: the gateway draws the picture, so no app brings an image of
    its own that could copy the mark of another product.
    """

    LAYOUT_GRID = "layout-grid"
    TRUCK = "truck"
    PACKAGE = "package"
    CLIPBOARD_CHECK = "clipboard-check"
    LIST_CHECKS = "list-checks"
    FILE_TEXT = "file-text"
    CAMERA = "camera"
    CALENDAR = "calendar"
    CLOCK = "clock"
    CHART_COLUMN = "chart-column"
    GAUGE = "gauge"
    TABLE = "table-2"
    BOXES = "boxes"
    BUILDING = "building-2"
    HOUSE = "house"
    WRENCH = "wrench"
    TRIANGLE_ALERT = "triangle-alert"
    ROUTE = "route"
    USERS = "users"
    MESSAGE = "message-square"
    BOOK = "book-open"
    LIGHTBULB = "lightbulb"
    INBOX = "inbox"
    STAR = "star"


class HomeScreenColor(StrEnum):
    """Ground colours of the home screen symbol; the symbol itself is white."""

    NAVY = "navy"
    BLUE = "blue"
    TEAL = "teal"
    GREEN = "green"
    BROWN = "brown"
    RED = "red"
    PURPLE = "purple"
    GREY = "grey"


#: The colours as the gateway draws them. White on each reaches 4.5:1 (WCAG 1.4.3).
HOME_SCREEN_COLORS: Mapping[HomeScreenColor, str] = {
    HomeScreenColor.NAVY: "#0a2f4d",
    HomeScreenColor.BLUE: "#1b5e8c",
    HomeScreenColor.TEAL: "#0f6b66",
    HomeScreenColor.GREEN: "#0d724e",
    HomeScreenColor.BROWN: "#8a5a00",
    HomeScreenColor.RED: "#a63131",
    HomeScreenColor.PURPLE: "#5b3aa6",
    HomeScreenColor.GREY: "#4e5967",
}

#: One line without control characters and without marks that turn the writing
#: direction: the name stands alone on the home screen, next to other apps.
_HIDDEN = r"\x00-\x1f\x7f-\x9f\u200b-\u200f\u2028-\u202e\u2060-\u2069\ufeff"
HOME_SCREEN_NAME_PATTERN = rf"^[^\s{_HIDDEN}](?:[^{_HIDDEN}]*[^\s{_HIDDEN}])?$"


class HomeScreenSpec(_Model):
    """Name, symbol and colour of the app on a home screen (ADR-0105).

    Appearance only: it changes neither rights nor what the app can do.
    """

    #: Home screens show about twelve characters; without it the app's name is used.
    name: (
        Annotated[StrictStr, Field(min_length=1, max_length=30, pattern=HOME_SCREEN_NAME_PATTERN)]
        | None
    ) = None
    icon: HomeScreenIcon = HomeScreenIcon.LAYOUT_GRID
    color: HomeScreenColor = HomeScreenColor.NAVY


#: Name of an assistant query: part of the scope ``assistant:<name>`` and of the
#: tool name an assistant sees, so it is short and plain.
ASSISTANT_QUERY_PATTERN = r"^[a-z][a-z0-9_]{1,30}$"
#: Most queries one app may expose, inputs per query, columns per answer and rows.
ASSISTANT_MAX_QUERIES = 16
ASSISTANT_MAX_INPUTS = 12
ASSISTANT_MAX_COLUMNS = 20
ASSISTANT_MAX_ROWS = 50
ASSISTANT_DEFAULT_ROWS = 20
#: Example phrases per language (the suite's shared bound for examples).
ASSISTANT_MAX_EXAMPLES = 12
#: Columns a group summary may name (a title, a place, a state).
ASSISTANT_MAX_SUMMARY_COLUMNS = 3

_ShortText = Annotated[StrictStr, Field(min_length=1, max_length=80)]


class LocalText(_Model):
    """A short text in German and/or English; at least one language is required."""

    de: _ShortText | None = None
    en: _ShortText | None = None

    @model_validator(mode="after")
    def _one_language(self) -> LocalText:
        if self.de is None and self.en is None:
            raise ValueError("needs a text in 'de' or 'en'")
        return self

    def text(self, locale: str) -> str:
        """The text in ``locale`` (``de``/``en``), else the other language."""
        first, second = (self.de, self.en) if locale.startswith("de") else (self.en, self.de)
        return first or second or ""


class LocalDescription(_Model):
    """A longer description in German and/or English."""

    de: Annotated[StrictStr, Field(min_length=1, max_length=500)] | None = None
    en: Annotated[StrictStr, Field(min_length=1, max_length=500)] | None = None


class AssistantExamples(_Model):
    """Example phrases a person might say to an assistant, per language."""

    de: tuple[_ShortText, ...] = Field(default=(), max_length=ASSISTANT_MAX_EXAMPLES)
    en: tuple[_ShortText, ...] = Field(default=(), max_length=ASSISTANT_MAX_EXAMPLES)


class AssistantInputType(StrEnum):
    """Type of a value the person types (flat, as the assistants' forms allow)."""

    STRING = "string"
    INTEGER = "integer"
    NUMBER = "number"
    BOOLEAN = "boolean"


class AssistantInput(_Model):
    """One value the person gives when asking (typed and bounded)."""

    name: SqlIdent
    type: AssistantInputType = AssistantInputType.STRING
    title: LocalText
    required: StrictBool = True
    #: Longest text for ``string`` inputs.
    max_length: Annotated[StrictInt, Field(ge=1, le=200)] = 80
    #: Allowed values (a choice); strings only.
    values: tuple[_ShortText, ...] = Field(default=(), max_length=50)
    minimum: StrictInt | float | None = None
    maximum: StrictInt | float | None = None

    @model_validator(mode="after")
    def _consistent(self) -> AssistantInput:
        if self.values and self.type is not AssistantInputType.STRING:
            raise ValueError("'values' is only allowed for string inputs")
        _unique(self.values, "value")
        numeric = {AssistantInputType.INTEGER, AssistantInputType.NUMBER}
        if (self.minimum is not None or self.maximum is not None) and self.type not in numeric:
            raise ValueError("'minimum' and 'maximum' are only allowed for number inputs")
        if self.minimum is not None and self.maximum is not None and self.minimum > self.maximum:
            raise ValueError("'minimum' must not be greater than 'maximum'")
        return self


class AssistantBinding(_Model):
    """Where a parameter value comes from: a claim of the person, an input or a fixed value.

    Claims are authoritative: the person cannot override them by what they type.
    """

    from_claim: ClaimName | None = None
    from_input: SqlIdent | None = None
    value: Scalar | None = None

    @model_validator(mode="after")
    def _exactly_one(self) -> AssistantBinding:
        chosen = [x for x in (self.from_claim, self.from_input, self.value) if x is not None]
        if len(chosen) != 1:
            raise ValueError("exactly one of 'from_claim', 'from_input' or 'value' is required")
        return self


class AssistantSource(_Model):
    """What a query reads: one data view or one store table of the app."""

    view: Name | None = None
    table: SqlIdent | None = None

    @model_validator(mode="after")
    def _exactly_one(self) -> AssistantSource:
        if (self.view is None) == (self.table is None):
            raise ValueError("exactly one of 'view' or 'table' is required")
        return self


class AssistantGroupSummary(_Model):
    """What a group room may see when not every member may see the answer (ADR-0072).

    The owner decided: in a group room an assistant shows only what every
    member may see. When one member lacks the right, the answer is abstracted
    to what the query declares safe here: the number of rows (``count``) and
    a few columns the author names as not sensitive, for example the place of
    a new report ("Neue Meldung in Halle 2"). The columns must be selected by
    the query and are checked against the data class at check time and again
    per call. Without a summary, such an answer is only a link to the app.
    """

    columns: tuple[SqlIdent, ...] = Field(default=(), max_length=ASSISTANT_MAX_SUMMARY_COLUMNS)
    count: StrictBool = True

    @field_validator("columns")
    @classmethod
    def _unique_columns(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        _unique(value, "summary column")
        return value


class AssistantQuery(_Model):
    """A read-only question an assistant may ask the app for a person (ADR-0072).

    It only *selects and narrows* what the app already reads: the source must
    be a view or table the app declares with a permission, the columns are a
    projection and the rows are capped. Title, description and examples are
    the author's text; assistants treat them as such.
    """

    name: Annotated[str, Field(pattern=ASSISTANT_QUERY_PATTERN)]
    title: LocalText
    description: LocalDescription | None = None
    examples: AssistantExamples = Field(default_factory=AssistantExamples)
    source: AssistantSource
    #: View parameters (views) or equality filters on columns (tables).
    params: dict[SqlIdent, AssistantBinding] = Field(default_factory=dict, max_length=16)
    inputs: tuple[AssistantInput, ...] = Field(default=(), max_length=ASSISTANT_MAX_INPUTS)
    columns: tuple[SqlIdent, ...] = Field(min_length=1, max_length=ASSISTANT_MAX_COLUMNS)
    max_rows: Annotated[StrictInt, Field(ge=1, le=ASSISTANT_MAX_ROWS)] = ASSISTANT_DEFAULT_ROWS
    #: Abstracted answer for group rooms in which not every member may see the rows.
    group_summary: AssistantGroupSummary | None = None

    @model_validator(mode="after")
    def _inputs_bound(self) -> AssistantQuery:
        _unique(self.columns, "column")
        if self.group_summary is not None:
            outside = sorted(set(self.group_summary.columns) - set(self.columns))
            if outside:
                raise ValueError("group_summary names unselected column(s): " + ", ".join(outside))
        _unique((i.name for i in self.inputs), "input")
        declared = {i.name for i in self.inputs}
        used = {b.from_input for b in self.params.values() if b.from_input is not None}
        unknown = sorted(used - declared)
        if unknown:
            raise ValueError("params use undeclared input(s): " + ", ".join(unknown))
        unused = sorted(declared - used)
        if unused:
            raise ValueError("input(s) not used by any parameter: " + ", ".join(unused))
        return self

    def input(self, name: str) -> AssistantInput | None:
        """The declared input ``name``."""
        return next((i for i in self.inputs if i.name == name), None)


class AssistantSpec(_Model):
    """What the app offers to assistants of the suite (opt-in, ADR-0072)."""

    queries: tuple[AssistantQuery, ...] = Field(default=(), max_length=ASSISTANT_MAX_QUERIES)

    @field_validator("queries")
    @classmethod
    def _unique_queries(cls, value: tuple[AssistantQuery, ...]) -> tuple[AssistantQuery, ...]:
        _unique((q.name for q in value), "assistant query")
        return value


class LlmSpec(_Model):
    """LLM configuration; system prompts are versioned and part of review."""

    system_prompts: tuple[RelPath, ...] = Field(default=(), max_length=32)

    @field_validator("system_prompts")
    @classmethod
    def _paths(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        for item in value:
            _check_relative_path(item)
        _unique(value, "system prompt")
        return value


class TestsSpec(_Model):
    """Expectation tables (e.g. calculator target values)."""

    __test__ = False  # not a pytest test class despite the name

    expectations: tuple[RelPath, ...] = Field(default=(), max_length=32)

    @field_validator("expectations")
    @classmethod
    def _paths(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        for item in value:
            _check_relative_path(item)
        return value


class Spec(_Model):
    """Technical specification of the app."""

    runtime: Literal["static"] = "static"
    entry: RelPath = "index.html"
    sdk: Annotated[str, Field(pattern=SDK_RANGE_PATTERN)] = "^1.0"
    visibility: Visibility = Field(default_factory=Visibility)
    permissions: tuple[Permission, ...] = Field(default=(), max_length=128)
    store: StoreSpec = Field(default_factory=StoreSpec)
    llm: LlmSpec = Field(default_factory=LlmSpec)
    tests: TestsSpec = Field(default_factory=TestsSpec)
    offline: OfflineSpec | None = None
    #: Read-only queries offered to assistants (ADR-0072); absent means none.
    assistant: AssistantSpec | None = None
    #: How the app looks on a home screen (ADR-0105); absent means its name and the defaults.
    home_screen: HomeScreenSpec | None = None

    @field_validator("entry")
    @classmethod
    def _entry_path(cls, value: str) -> str:
        return _check_relative_path(value)

    @model_validator(mode="after")
    def _store_permissions_reference_declared_tables(self) -> Spec:
        declared = {table.name for table in self.store.tables}
        for permission in self.permissions:
            if isinstance(permission, StorePermission):
                missing = [t for t in permission.tables if t not in declared]
                if missing:
                    raise ValueError(
                        "store permission references undeclared table(s): " + ", ".join(missing)
                    )
        flow = {
            target
            for permission in self.permissions
            if isinstance(permission, EgressPermission) and permission.channel is EgressChannel.FLOW
            for target in permission.targets
        }
        for table in self.store.tables:
            for handover in () if table.assignment is None else table.assignment.handover:
                # The hand-over is a start in Flow like any other: declared and reviewed.
                if handover.target not in flow:
                    raise ValueError(
                        f"hand-over of {table.name}.{handover.step} needs the flow "
                        f"target {handover.target!r} in an egress permission"
                    )
        # An answer that knows the company's entries must not leave the platform (ADR-0102).
        if any(isinstance(p, LlmPermission) and p.company_memory for p in self.permissions) and any(
            isinstance(p, EgressPermission) for p in self.permissions
        ):
            raise ValueError(
                "company_memory is not possible in an app with an egress permission: "
                "what the company keeps must not reach people outside"
            )
        if self.offline is not None:
            permitted = {
                table
                for permission in self.permissions
                if isinstance(permission, StorePermission)
                for table in permission.tables
            }
            undeclared = [t for t in self.offline.tables if t not in declared]
            if undeclared:
                raise ValueError("offline references undeclared table(s): " + ", ".join(undeclared))
            # An offline insert is a store insert: without the store permission
            # the gateway would refuse it later, so say so now.
            unpermitted = [t for t in self.offline.tables if t not in permitted]
            if unpermitted:
                raise ValueError(
                    "offline table(s) need a store permission: " + ", ".join(unpermitted)
                )
        if self.assistant is not None:
            for query in self.assistant.queries:
                self._check_assistant_query(query)
        return self

    def _check_assistant_query(self, query: AssistantQuery) -> None:
        """An assistant query only narrows what the app already declares (ADR-0072)."""
        where = f"assistant query {query.name!r}"
        if query.source.view is not None:
            bound: dict[str, ParamBinding] = {}
            found = False
            for permission in self.permissions:
                if isinstance(permission, ViewPermission) and permission.view == query.source.view:
                    found = True
                    bound.update(permission.params)
            if not found:
                raise ValueError(f"{where}: view {query.source.view!r} needs a view permission")
            # Bindings of the view permission stay authoritative for every caller.
            clash = sorted(set(query.params) & set(bound))
            if clash:
                raise ValueError(
                    f"{where}: parameter(s) already bound by the view permission: "
                    + ", ".join(clash)
                )
            return
        table = next((t for t in self.store.tables if t.name == query.source.table), None)
        permitted = any(
            isinstance(p, StorePermission) and query.source.table in p.tables
            for p in self.permissions
        )
        if table is None or not permitted:
            raise ValueError(
                f"{where}: table {query.source.table!r} needs a declaration and a store permission"
            )
        columns = {c.name: c for c in table.columns}
        unknown = sorted((set(query.columns) | set(query.params)) - set(columns))
        if unknown:
            raise ValueError(f"{where}: unknown column(s): " + ", ".join(unknown))
        files = sorted(
            n for n in query.columns if columns[n].type in {ColumnType.ATTACHMENT, ColumnType.JSON}
        )
        if files:
            raise ValueError(
                f"{where}: attachment and JSON columns cannot be read: " + ", ".join(files)
            )


class Manifest(_Model):
    """Root of ``papaia-studio.yaml``."""

    api_version: Literal["papaia-studio/v1"] = Field(alias="apiVersion")
    kind: Literal["App"]
    metadata: Metadata
    spec: Spec

    def permissions_of[P](self, kind: type[P]) -> tuple[P, ...]:
        """All permissions of one model type, in declaration order."""
        return tuple(p for p in self.spec.permissions if isinstance(p, kind))

    @property
    def store_class(self) -> DataClass:
        """Highest effective class over all store tables."""
        result = DataClass.PUBLIC
        for table in self.spec.store.tables:
            result = max(result, table.effective_class)
        return result

    @property
    def holds_personal_data(self) -> bool:
        """True when any store table holds personal data."""
        return any(t.holds_personal_data for t in self.spec.store.tables)

    @property
    def assistant_queries(self) -> tuple[AssistantQuery, ...]:
        """Queries offered to assistants (empty when the app offers none)."""
        return () if self.spec.assistant is None else self.spec.assistant.queries

    def assistant_query(self, name: str) -> AssistantQuery | None:
        """The assistant query ``name``."""
        return next((q for q in self.assistant_queries if q.name == name), None)

    def summary_column_class(self, query: AssistantQuery, column: str) -> DataClass | None:
        """Class of one column of a table query: the table floor and the column.

        ``None`` for view queries (their classes come from the catalog) and for
        unknown columns.
        """
        table = next((t for t in self.spec.store.tables if t.name == query.source.table), None)
        found = next((c for c in table.columns if c.name == column), None) if table else None
        if table is None or found is None:
            return None
        return max(table.class_, found.effective_class)

    def table_query_class(self, query: AssistantQuery) -> DataClass | None:
        """Class of what a table query returns: the table floor and the selected columns.

        ``None`` for view queries, whose class comes from the catalog.
        """
        table = next((t for t in self.spec.store.tables if t.name == query.source.table), None)
        if table is None:
            return None
        result = table.class_
        for column in table.columns:
            if column.name in query.columns:
                result = max(result, column.effective_class)
        return result


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ManifestIssue:
    """One validation problem, located by key path and (if known) source line."""

    loc: tuple[str | int, ...]
    message: str
    type: str
    line: int | None = None


class ManifestError(ValueError):
    """Raised when manifest text cannot be parsed or validated."""

    def __init__(self, issues: Iterable[ManifestIssue]) -> None:
        self.issues: tuple[ManifestIssue, ...] = tuple(issues)
        summary = "; ".join(
            f"{'.'.join(str(p) for p in i.loc) or '<root>'}: {i.message}" for i in self.issues
        )
        super().__init__(f"invalid manifest: {summary}")


def _line_for(loc: tuple[str | int, ...], index: Mapping[tuple[str | int, ...], int]) -> int | None:
    for end in range(len(loc), -1, -1):
        line = index.get(loc[:end])
        if line is not None:
            return line
    return None


_PERMISSION_TAGS = frozenset({"tool", "view", "llm", "store", "export", "egress", "media"})


def _issues_from_validation(
    error: ValidationError, lines: Mapping[tuple[str | int, ...], int]
) -> list[ManifestIssue]:
    issues: list[ManifestIssue] = []
    for item in error.errors(include_url=False, include_input=False):
        # Discriminated unions insert the tag ("tool", "view", ...) after the
        # list index of the permission; it is not a document key, so it is
        # dropped to keep locations aligned with the YAML source.
        raw = tuple(item["loc"])
        doc_loc: tuple[str | int, ...] = tuple(
            part
            for position, part in enumerate(raw)
            if not (
                position >= 2  # noqa: PLR2004 - needs "permissions" and an index before
                and isinstance(raw[position - 1], int)
                and raw[position - 2] == "permissions"
                and part in _PERMISSION_TAGS
            )
        )
        issues.append(
            ManifestIssue(
                loc=doc_loc,
                message=str(item["msg"]),
                type=str(item["type"]),
                line=_line_for(doc_loc, lines),
            )
        )
    return issues


def manifest_from_mapping(data: Any) -> Manifest:
    """Validate an already parsed manifest document."""
    return _validate(data, {})


def _validate(data: Any, lines: Mapping[tuple[str | int, ...], int]) -> Manifest:
    if not isinstance(data, dict):
        raise ManifestError(
            [ManifestIssue(loc=(), message="manifest must be a mapping", type="type", line=1)]
        )
    try:
        return Manifest.model_validate(data)
    except ValidationError as exc:
        raise ManifestError(_issues_from_validation(exc, lines)) from exc


def load_manifest(yaml_text: str) -> Manifest:
    """Parse and validate manifest YAML text.

    Raises :class:`ManifestError` with located issues on any problem. The
    function never executes YAML tags (safe loader) and rejects inputs larger
    than ``MAX_MANIFEST_BYTES``.
    """
    if len(yaml_text.encode("utf-8")) > MAX_MANIFEST_BYTES:
        raise ManifestError(
            [ManifestIssue(loc=(), message="manifest exceeds size limit", type="size", line=None)]
        )
    try:
        data, lines = load_yaml_document(yaml_text)
    except YamlDocumentError as exc:
        raise ManifestError(
            [ManifestIssue(loc=(), message=str(exc), type="yaml", line=exc.line)]
        ) from exc
    return _validate(data, lines)


# ---------------------------------------------------------------------------
# JSON Schema
# ---------------------------------------------------------------------------


def manifest_json_schema() -> dict[str, Any]:
    """JSON Schema (draft 2020-12) of the manifest, generated from the models.

    Cross-field rules implemented as validators (for example "store
    permissions must reference declared tables") cannot be expressed in the
    schema; the schema is a strict superset of what :func:`load_manifest`
    accepts, which is what editor tooling needs.
    """
    schema = Manifest.model_json_schema(by_alias=True, mode="validation")
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    schema["$id"] = MANIFEST_SCHEMA_ID
    schema["title"] = "papaia Studio app manifest (papaia-studio/v1)"
    return schema


def render_manifest_json_schema() -> str:
    """The schema as committed: sorted keys, two-space indent, trailing newline."""
    return json.dumps(manifest_json_schema(), indent=2, sort_keys=True, ensure_ascii=False) + "\n"
