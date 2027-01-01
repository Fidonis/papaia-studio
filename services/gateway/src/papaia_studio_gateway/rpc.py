"""``POST /gw/v1/rpc``: the SDK method dispatcher (spec section 9, PROTOCOL.md).

Every call follows the same path:

1. The envelope and the method parameters are validated strictly (unknown
   fields are errors, PROTOCOL.md section 5).
2. The release is resolved from the *session's* tenant plus ``app_slug`` and
   ``version`` through the control plane, which applies visibility. The
   ``app_id`` the shell sends is only compared and otherwise ignored; a
   mismatch is a security event. Tokens, logs and policy always use the
   resolved release.
3. The effective-rights decision is made by :func:`papaia_studio_core.policy.evaluate`
   for the scope the call needs, with the current kill-switch set (failing
   closed when it is stale), the tenant's policy bundle and preset. The rate
   limit is consumed only for calls the policy allows (rule 8 comes last).
4. Obligations are enforced: ``max_rows`` truncation, ``aggregate_min_k``
   suppression, LLM location routing, detailed logging.
5. Information flow control (ADR-0020): every result carries a label (data
   class plus reader clauses, after field masking against the user's
   clearance); the label of the calling *frame* rises with it and decides
   every sink: store rows are written with it and only shown to readers who
   satisfy theirs, LLM routing, exports and egress compare it with their
   rules.
6. Volume budgets and anomaly detection count the rows served (optional
   automatic freeze).
7. One access-log record (pseudonymous, without arguments) and one
   decision-log record with every reason code are written; denials carry the
   decision id back to the shell.

Release 0.2 adds, without changing that path: the token-endpoint allowlist
and outbound host policy before any connection (B-4EYES), the signed app
context header for connectors that see the person's own token (S1), the
``downstream_denied`` outcome when the source refuses the person (M2; the
decision stays "allow" because the gateway allowed it), per-document classes
of tool results (S4), the person's identity for ``user_context`` and
``user_token`` data sources (S5), photos and form PDFs (S6), kiosk session
restrictions (S9), outbound mail (S12) and idempotent offline inserts (C2).

An insert can hand its row over to a papaia Flow process in the same call, and
``flow.submit`` does it later (ADR-0104, :mod:`.submissions`). An effect after a
model answer waits for the shell's dialog, whichever method it is.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import functools
import hashlib
import json
import logging
import re
import time
import uuid
from collections import Counter
from collections.abc import Awaitable, Callable, Collection, Iterable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Final, Literal

import httpx
import jwt
from papaia_kit.correlation import correlation_headers, mcp_meta
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from papaia_studio_core.catalog import AuthMode, CatalogView
from papaia_studio_core.checks.manifest_lint import ASSISTANT_SUMMARY_MAX_CLASS
from papaia_studio_core.classes import DataClass, parse_data_class, strict_data_class
from papaia_studio_core.decision import Decision, ObligationKind, ReasonCode
from papaia_studio_core.manifest import (
    Access,
    AssistantQuery,
    ColumnType,
    EgressChannel,
    ExportFormat,
    LlmPermission,
    Manifest,
    MediaCapture,
    MediaPermission,
    Reach,
    RowScope,
    StoreTable,
    TableOperation,
    ViewPermission,
    may_assign,
    person_ref,
    table_access,
)
from papaia_studio_core.model_routes import PlatformRoutes
from papaia_studio_core.observability import REQUEST_ID_HEADER, current_request_id
from papaia_studio_core.platform_services import parse_origin, platform_auth_problem
from papaia_studio_core.policy import (
    CallRequest,
    KillLevel,
    KillSwitchSet,
    ReleaseContext,
    evaluate,
)
from papaia_studio_core.presets import Preset
from papaia_studio_core.principal import AccountType, Principal
from papaia_studio_core.scopes import Scope, ScopeError, ScopeKind, format_scope, parse_scope
from papaia_studio_core.write_actions import WriteAction
from papaia_studio_gateway.allowlist import (
    OutboundHostPolicy,
    OutboundRefusedError,
    TokenEndpointAllowlist,
)
from papaia_studio_gateway.attachments import (
    AttachmentError,
    AttachmentRecord,
    AttachmentStore,
    inspect_jpeg,
    new_attachment_id,
)
from papaia_studio_gateway.audit import AccessLog, AccessRecord, SecurityEvents
from papaia_studio_gateway.claims import subject_in_token
from papaia_studio_gateway.controlplane import (
    AppPeople,
    AppPerson,
    ControlPlaneClient,
    ControlPlaneError,
    DriftReport,
    EgressTargetConfig,
    FlowRunRecord,
    LlmBackendConfig,
    LlmModelConfig,
    PolicyBundle,
    ReleaseDocument,
    UserContextConfig,
    backend_entry,
)
from papaia_studio_gateway.correlation import current_correlation_id
from papaia_studio_gateway.crypto import SealedBox, new_token, token_digest
from papaia_studio_gateway.data_client import (
    DataMetricRequest,
    DataMetrics,
    answer_of,
    export_refused,
    read_answer,
    refusal_for_status,
    unavailable,
)
from papaia_studio_gateway.decisions import (
    DecisionLog,
    DecisionRecord,
    MemoryDecisionLog,
    new_decision_id,
)
from papaia_studio_gateway.dialog_text import (
    TITLE_LIMIT,
    DialogWords,
    Kind,
    entry_title,
    plain,
    readable,
)
from papaia_studio_gateway.docclass import apply_document_classes
from papaia_studio_gateway.documents import (
    MAX_DOCUMENT_BYTES,
    MAX_DOCUMENT_FIELDS,
    MAX_DOCUMENT_PAGES,
    MAX_DOCUMENT_TEXT,
    DocumentAnswerError,
    DocumentCheck,
    DocumentField,
    DocumentSettings,
    DocumentSlots,
    Page,
    answer_schema,
    document_messages,
    image_tokens,
    parse_answer,
    text_messages,
)
from papaia_studio_gateway.downloads import Download, DownloadStore, expiry
from papaia_studio_gateway.egress import (
    EgressDeliveryError,
    EgressGate,
    EgressNotAllowedError,
    EgressPayloadError,
    FlowRefusedError,
    egress_envelope,
)
from papaia_studio_gateway.errors import (
    MODEL_OUTPUT_EFFECT,
    MODEL_OUTPUT_MODULE_CODE,
    ErrorCode,
    RpcError,
    entry_changed_error,
    error_for_reason,
    flow_error,
    halt_error,
    ifc_error,
    model_effect_error,
    reason_error,
    store_grant_error,
    update_error,
)
from papaia_studio_gateway.exporter import (
    CsvOptions,
    ExportMeta,
    FormField,
    FormPhoto,
    FormSection,
    render,
    render_form,
    safe_filename,
)
from papaia_studio_gateway.file_safety import (
    CheckedFile,
    FileRefusedError,
    FileSettings,
    check_file,
    download_name,
)
from papaia_studio_gateway.flow_steps import (
    RUN_ID_PATTERN,
    TASK_ID_PATTERN,
    FlowProcess,
    FlowRun,
    FlowStepError,
    FlowSteps,
    FlowTask,
    origin_label,
)
from papaia_studio_gateway.foreign import scrub_addresses
from papaia_studio_gateway.frames import Frame, FrameStore, MemoryFrameStore, implicit_frame_key
from papaia_studio_gateway.halt import UPDATE_REASON, HaltGuard
from papaia_studio_gateway.halt import Effect as HaltEffect
from papaia_studio_gateway.ifc import (
    BOTTOM,
    MODEL_OUTPUT,
    ClearanceRule,
    IfcReason,
    Label,
    app_ceiling_label,
    clearance_of,
    mask_rows,
    mask_structured,
    result_bound,
    source_gate,
)
from papaia_studio_gateway.llm import (
    CLASS_EXCEEDED,
    INVALID_DATA_CLASS,
    BudgetExceededError,
    GatewayRefusalError,
    LlmBackendError,
    LlmProxy,
    choose_backend,
)
from papaia_studio_gateway.mail import (
    MAIL_FORBIDDEN_CLASSES,
    MAX_ATTACHMENTS_BYTES,
    EgressCounters,
    MailAttachment,
    MailDeliveryError,
    Mailer,
    MemoryEgressCounters,
    external_recipients,
)
from papaia_studio_gateway.mcp_client import (
    DownstreamDeniedError,
    McpConnectorClient,
    McpError,
    RowLimitError,
    SchemaDriftError,
)
from papaia_studio_gateway.model_routes import ModelRoutes
from papaia_studio_gateway.model_test import ModelTester
from papaia_studio_gateway.offline import MAX_QUEUE_AGE, MemoryOfflineReceipts, OfflineReceipts
from papaia_studio_gateway.platform_audit import (
    AuditRecorder,
    AuditTarget,
    Effect,
    MemoryAuditRecorder,
    Result,
    object_ref,
    operation_event,
    record_quietly,
    safe_catalog_id,
    safe_operation,
)
from papaia_studio_gateway.ratelimit import BucketSpec, RateLimiter
from papaia_studio_gateway.scanner import FileScanner, ScannerError, ScannerLimitError
from papaia_studio_gateway.secrets import SecretResolutionError, SecretResolver
from papaia_studio_gateway.sessions import Session, SessionStore
from papaia_studio_gateway.speech import (
    RecordingError,
    RecordingTooLongError,
    SpeechBusyError,
    SpeechLanguage,
    SpeechSettings,
    SpeechSlots,
    Transcript,
    inspect_recording,
    speech_language,
)
from papaia_studio_gateway.sql import UserContext
from papaia_studio_gateway.state import PolicyState
from papaia_studio_gateway.storage_budget import Reservation, StorageLedger, StorageMeter
from papaia_studio_gateway.store import (
    ASSIGNED,
    MAX_FIGURE_QUERIES,
    MAX_GROUPINGS,
    MAX_GROUPS,
    AppStore,
    AssignedTo,
    FigureQuery,
    Grouping,
    RowAccess,
    RowClaim,
    StoreBusyError,
    StoreConflictError,
    StoreFullError,
    StoreLimitError,
    StoreParamError,
    StoreWriteDownError,
    TrailStep,
    WriteResult,
    same_values,
)
from papaia_studio_gateway.sts import CONTEXT_HEADER, TokenService
from papaia_studio_gateway.submissions import (
    FlowMark,
    SubmissionInputError,
    entry_link,
    flow_input,
    step_key,
    submission_key,
)
from papaia_studio_gateway.token_exchange import (
    ExchangeNotAllowedError,
    IdentityRevokedError,
    SubjectTokenExpiredError,
    TokenEndpointRefusedError,
    TokenExchangeCache,
    TokenExchangeError,
    exchanger_for,
)
from papaia_studio_gateway.usage import UsageTracker
from papaia_studio_gateway.views import (
    ViewDeniedError,
    ViewError,
    ViewExecutor,
    ViewOutboundRefusedError,
    ViewParamError,
    ViewPerson,
    ViewQueryRejectedError,
    ViewRlsBypassError,
    validate_view_params,
)
from papaia_studio_gateway.volume import MemoryVolumeStore, VolumeGuard, VolumeSettings
from papaia_studio_gateway.write_confirm import (
    CONFIRM_TTL,
    TOKEN_PATTERN,
    UNDO_TTL,
    ConfirmationError,
    ConfirmBinding,
    WriteConfirmations,
    request_hash,
)

__all__ = ["GroupMember", "IfcSettings", "RpcEnvelope", "RpcService", "RpcSettings"]

_LOG = logging.getLogger("papaia_studio.gateway.rpc")
#: Methods that serve data to the app and therefore count against volume budgets.
_READ_METHODS = frozenset(
    {"data.call", "data.view", "data.metric", "store.query", "store.aggregate", "export.create"}
)
#: Kinds of attachments each reader takes (ADR-0117).
_PHOTOS: Final = frozenset({"photo"})
_FILES: Final = frozenset({"file"})
_ANY_ATTACHMENT: Final = frozenset({"photo", "file"})
#: A frame token: 43 URL-safe characters from :func:`papaia_studio_gateway.crypto.new_token`.
_FRAME = r"^[A-Za-z0-9_-]{20,128}$"

_ID = r"^[A-Za-z0-9_][A-Za-z0-9_.:-]{0,127}$"
Identifier = Annotated[str, Field(pattern=_ID)]
_SLUG = r"^[a-z0-9-]{3,40}$"
_DEFAULT_QUERY_LIMIT = 100
_DEFAULT_GROUP_LIMIT = 200
#: Seconds until figures that took too long are worth another try.
_FIGURES_RETRY: Final = 5


@dataclass(frozen=True, slots=True)
class GroupMember:
    """Another member of an assistant's group room (ADR-0072), as the directory knows them.

    ``sub`` is the subject Assist's signed participant list names (S-20).
    ``principal`` is ``None`` for a listed account the directory does not know
    (or knows only as deactivated or non-personal); such a member never counts
    as allowed.
    """

    sub: str
    principal: Principal | None = None
    may_open: bool = False

    @property
    def known(self) -> bool:
        """Whether the directory knows this member as an active person."""
        return self.principal is not None


#: Lifetime of the fresh frame of one assistant call (seconds).
_ASSISTANT_FRAME_TTL = 120


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class RpcEnvelope(_Strict):
    """Request body of ``POST /gw/v1/rpc`` (PROTOCOL.md section 5)."""

    v: Literal[1]
    id: Annotated[str, Field(min_length=1, max_length=64)]
    app_id: Annotated[str, Field(min_length=1, max_length=128)]
    app_slug: Annotated[str, Field(pattern=_SLUG)]
    version: Annotated[str, Field(min_length=1, max_length=128)]
    method: Annotated[str, Field(min_length=1, max_length=64)]
    params: dict[str, Any] = Field(default_factory=dict)
    #: Frame token from ``POST /gw/v1/frames`` (ADR-0020). Optional for older
    #: shells; without it the call uses the user's implicit frame.
    frame: Annotated[str, Field(pattern=_FRAME)] | None = None
    #: The shell's confirmation of a write (S-04 no. 3); shell state like
    #: ``frame``, never part of the app's ``params``.
    confirm: Annotated[str, Field(pattern=TOKEN_PATTERN)] | None = None


@dataclass(frozen=True, slots=True)
class RpcResult:
    """A call's result and, for a confirmed write, the receipt for the shell only."""

    result: Any
    receipt: dict[str, Any] | None = None


class _DataCall(_Strict):
    connector: Identifier
    tool: Identifier
    args: dict[str, Any]


class _DataView(_Strict):
    view: Identifier
    params: dict[str, Any]


class _ChatMessage(_Strict):
    role: Literal["system", "user", "assistant"]
    content: Annotated[str, Field(max_length=200_000)]


class _ChatOpts(_Strict):
    temperature: Annotated[float, Field(ge=0, le=2)] | None = None
    max_tokens: Annotated[int, Field(ge=1)] | None = None
    stop: Annotated[list[Annotated[str, Field(max_length=256)]], Field(max_length=8)] | None = None
    response_format: Literal["text", "json"] | None = None


class _LlmChat(_Strict):
    model: Identifier
    messages: Annotated[list[_ChatMessage], Field(min_length=1, max_length=256)]
    opts: _ChatOpts | None = None
    stream: bool | None = None


class _StoreQuery(_Strict):
    table: Identifier
    where: dict[str, Any] | None = None
    order_by: list[dict[str, Any]] | None = None
    limit: Annotated[int, Field(ge=1, le=1000)] = _DEFAULT_QUERY_LIMIT
    page_token: Annotated[str, Field(max_length=1024)] | None = None
    #: Order of entry, latest first; not together with ``order_by`` (ADR-0096).
    newest_first: Literal[True] | None = None


class _GroupBy(_Strict):
    column: Identifier
    period: Literal["day", "week", "month", "quarter", "year"] | None = None


class _AggregateQuery(_Strict):
    where: dict[str, Any] | None = None
    column: Identifier | None = None
    group_by: Annotated[list[_GroupBy], Field(max_length=MAX_GROUPINGS)] | None = None
    limit: Annotated[int, Field(ge=1, le=MAX_GROUPS)] = _DEFAULT_GROUP_LIMIT


class _StoreAggregate(_Strict):
    table: Identifier
    time_zone: Annotated[str, Field(min_length=1, max_length=64)] = "UTC"
    queries: Annotated[list[_AggregateQuery], Field(min_length=1, max_length=MAX_FIGURE_QUERIES)]


class _Offline(_Strict):
    """Marks an insert queued by the shell while offline (C2)."""

    entry_id: Annotated[
        str, Field(pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
    ]
    queued_at: Annotated[str, Field(min_length=10, max_length=40)]
    #: The shell's upper bound of the frame label when the entry was queued.
    #: The flush may run in a later frame, which knows nothing of what the
    #: queuing frame had read; joining this class keeps the row label from
    #: dropping below it. Optional for shells of release 0.2.0.
    label: Annotated[str, Field(min_length=1, max_length=40)] | None = None


class _EntryLink(_Strict):
    """Which entry of the process gets the address of the saved row, and the screen it opens."""

    field: Annotated[str, Field(min_length=1, max_length=64)]
    screen: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,40}$")]


class _Process(_Strict):
    """The process a row is handed over to: a declared target, names mapped to columns."""

    target: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9:_.-]{0,127}$")]
    fields: Annotated[
        dict[Annotated[str, Field(min_length=1, max_length=64)], Identifier], Field(max_length=50)
    ]
    link: _EntryLink | None = None


class _InsertProcess(_Process):
    #: Chosen by the form for one entry and kept until it knows the outcome: a
    #: second attempt finds the saved row instead of entering it again.
    key: Annotated[
        str, Field(pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
    ]


class _StoreInsert(_Strict):
    table: Identifier
    rows: Annotated[list[dict[str, Any]], Field(min_length=1, max_length=1000)]
    #: Hands the one row over to a process after it is stored (ADR-0104).
    process: _InsertProcess | None = None
    offline: _Offline | None = None
    #: Set by the shell (never by the app) for inserts into offline tables:
    #: the id the entry gets if the shell queues it after a lost answer, so
    #: the replay finds the first attempt's receipt (C2, ADR-0057 amendment).
    idempotency_key: (
        Annotated[
            str,
            Field(pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"),
        ]
        | None
    ) = None


class _StoreUpdate(_Strict):
    table: Identifier
    where: Annotated[dict[str, Any], Field(min_length=1)]
    set: Annotated[dict[str, Any], Field(min_length=1)]


class _StoreDelete(_Strict):
    table: Identifier
    where: Annotated[dict[str, Any], Field(min_length=1)]


class _ExportMeta(_Strict):
    title: Annotated[str, Field(max_length=200)] | None = None
    description: Annotated[str, Field(max_length=2000)] | None = None
    fields: (
        Annotated[
            dict[
                Annotated[str, Field(min_length=1, max_length=100)],
                Annotated[str, Field(max_length=2000)],
            ],
            Field(max_length=32),
        ]
        | None
    ) = None


class _FormField(_Strict):
    label: Annotated[str, Field(min_length=1, max_length=200)]
    value: Annotated[str, Field(max_length=5000)]


class _FormSection(_Strict):
    heading: Annotated[str, Field(min_length=1, max_length=200)]
    fields: Annotated[list[_FormField], Field(max_length=200)]


_UUID = r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
_UUID_RE = re.compile(_UUID)


class _CsvLayout(_Strict):
    """The layout of an import file for another system (ADR-0114)."""

    delimiter: Literal[",", ";", "\t", "|"] = ","
    decimal: Literal[",", "."] = "."
    date_format: Literal["yyyy-mm-dd", "dd.mm.yyyy", "dd/mm/yyyy", "mm/dd/yyyy", "yyyymmdd"] = (
        "yyyy-mm-dd"
    )
    encoding: Literal["utf-8", "utf-8-sig", "cp1252"] = "utf-8-sig"
    header: bool = True
    #: The names in the header row, one per column, in the order of ``columns``.
    headers: (
        Annotated[list[Annotated[str, Field(max_length=200)]], Field(max_length=1000)] | None
    ) = None
    types: Annotated[
        dict[Identifier, Literal["text", "number", "date", "datetime"]], Field(max_length=1000)
    ] = Field(default_factory=dict)
    #: What a person reads instead of a stored value, by column (``{"state": {"ok": "Fine"}}``).
    labels: Annotated[
        dict[
            Identifier,
            Annotated[
                dict[
                    Annotated[str, Field(max_length=200)],
                    Annotated[str, Field(max_length=200)],
                ],
                Field(max_length=500),
            ],
        ],
        Field(max_length=1000),
    ] = Field(default_factory=dict)


class _Export(_Strict):
    # Enums arrive as JSON strings; strict mode would demand enum instances.
    format: Annotated[ExportFormat, Field(strict=False)]
    #: ``form``: the S6 form report (PDF only) built from ``sections`` and photos.
    layout: Literal["table", "form"] = "table"
    title: Annotated[str, Field(max_length=200)] | None = None
    sections: Annotated[list[_FormSection], Field(max_length=100)] | None = None
    attachments: Annotated[list[Annotated[str, Field(pattern=_UUID)]], Field(max_length=50)] = (
        Field(default_factory=list)
    )
    rows: list[dict[str, Any]] | None = None
    table: Identifier | None = None
    where: dict[str, Any] | None = None
    columns: Annotated[list[Identifier], Field(max_length=1000)] | None = None
    filename: Annotated[str, Field(max_length=200, pattern=r"^[^/\\]*$")] | None = None
    meta: _ExportMeta | None = None
    #: CSV only: the layout another system expects of the file (ADR-0114).
    csv: _CsvLayout | None = None


def _app_text_in_export(params: _Export) -> bool:
    """Whether a table export carries text the app wrote rather than stored values."""
    meta = params.meta
    csv = params.csv
    return bool(
        params.title
        or params.filename
        or (meta is not None and (meta.title or meta.description or meta.fields))
        or (csv is not None and (csv.headers or csv.labels))
    )


class _Egress(_Strict):
    # Enums arrive as JSON strings; strict mode would demand enum instances.
    channel: Annotated[EgressChannel, Field(strict=False)]
    target: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9:_.-]{0,127}$")]
    payload: Any


class _MailPayload(_Strict):
    subject: Annotated[str, Field(min_length=1, max_length=200)]
    text: Annotated[str, Field(max_length=20_000)]
    #: Export download ids of this session or attachment ids of this app.
    attachments: Annotated[list[Annotated[str, Field(max_length=128)]], Field(max_length=20)] = (
        Field(default_factory=list)
    )


class _FlowRun(_Strict):
    target: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9:_.-]{0,127}$")]
    #: Flow's run ids are integers: no dot segments that would address another route.
    run_id: Annotated[str, Field(pattern=RUN_ID_PATTERN)]


class _FlowRuns(_Strict):
    target: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9:_.-]{0,127}$")]


class _FlowSubmit(_Process):
    """Hands a stored row of the calling person over to a process, again if need be."""

    table: Identifier
    id: Annotated[str, Field(pattern=_UUID)]


class _StepSubmit(_Strict):
    """Hands the confirmation of a step over once more (ADR-0113).

    Target and fields are those the release declares for the step; an app names
    neither.
    """

    table: Identifier
    id: Annotated[str, Field(pattern=_UUID)]
    step: Identifier


class _FlowEntries(_Strict):
    target: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9:_.-]{0,127}$")]
    table: Identifier
    ids: Annotated[list[Annotated[str, Field(pattern=_UUID)]], Field(min_length=1, max_length=50)]


class _StoreAssign(_Strict):
    table: Identifier
    id: Annotated[str, Field(pattern=_UUID)]
    #: Reference from ``store.assignees``; ``None`` takes the entry back.
    assignee: Annotated[str, Field(pattern=_UUID)] | None


#: Longest part of a name the directory searches for.
_SEARCH_LIMIT: Final = 100


class _StoreAssignees(_Strict):
    table: Identifier
    search: Annotated[str, Field(max_length=_SEARCH_LIMIT)] | None = None


class _StoreAssignments(_Strict):
    table: Identifier
    ids: Annotated[list[Annotated[str, Field(pattern=_UUID)]], Field(min_length=1, max_length=50)]


class _TaskContext(_Strict):
    #: The app may name its task; any other than the frame's is refused (STU-21-A2).
    task_id: Annotated[str, Field(pattern=TASK_ID_PATTERN)] | None = None


class _TaskComplete(_Strict):
    task_id: Annotated[str, Field(pattern=TASK_ID_PATTERN)] | None = None
    #: One of the task's outcomes; without it a form step goes on with its first one.
    decision: Annotated[str, Field(pattern=r"^[A-Za-z0-9_.:-]{1,64}$")] | None = None
    #: Form steps (and optional form data of an approval); Flow checks the schema.
    fields: dict[str, Any] | None = None


def _flow_task_target(azp: str, task_id: object) -> AuditTarget:
    """The audit target of ``task.complete``: a write on the Flow task."""
    return AuditTarget("egress.flow", "complete", "write", azp, object_ref("flow_task", task_id))


#: Class of the input data of a Flow step as seen by the app's frame (S-18):
#: what Flow shows an assignee is treated as personal data.
TASK_DATA_CLASS = DataClass.PERSONAL
#: Largest serialised ``fields`` object of one completion.
_MAX_TASK_FIELDS = 64 * 1024
#: What the shell's dialog calls the module a process runs in.
FLOW_NAME: Final = "papaia Flow"
#: Channel of a call a papaia Flow run makes as a person (ADR-0113), for the decision log.
RUN_CHANNEL: Final = "flow"
#: Release id the control plane answers with the release in force (ADR-0113).
CURRENT_RELEASE: Final = "current"
#: ``flow.runs``: runs answered at most, states read from Flow at the same time
#: and seconds for all of them; what is missing then has the status ``unknown``.
_MAX_RUNS: Final = 20
_RUN_READS: Final = 4
_RUN_READS_SECONDS: Final = 10.0
#: Seconds the start of a run waits for its entry in the person's list.
_RUN_RECORD_SECONDS: Final = 3.0
#: Entries one update hands over to the processes of their confirmations; the
#: others keep their mark and go with ``flow.submit`` (ADR-0113).
_MAX_STEP_HANDOVERS: Final = 10


class _MediaRead(_Strict):
    attachment_id: Annotated[str, Field(pattern=_UUID)]


class _FileRef(_Strict):
    attachment_id: Annotated[str, Field(pattern=_UUID)]


class _DocumentRead(_Strict):
    model: Identifier
    attachments: (
        Annotated[
            list[Annotated[str, Field(pattern=_UUID)]],
            Field(min_length=1, max_length=MAX_DOCUMENT_PAGES),
        ]
        | None
    ) = None
    text: Annotated[str, Field(min_length=1, max_length=MAX_DOCUMENT_TEXT)] | None = None
    fields: Annotated[list[DocumentField], Field(min_length=1, max_length=MAX_DOCUMENT_FIELDS)]
    checks: Annotated[list[DocumentCheck], Field(max_length=2)] = Field(default_factory=list)

    @model_validator(mode="after")
    def _one_source(self) -> _DocumentRead:
        if (self.attachments is None) == (self.text is None):
            raise ValueError("either pages or a text")
        if len(set(self.checks)) != len(self.checks):
            raise ValueError("a check appears twice")
        return self


class _Empty(_Strict):
    pass


@dataclass(frozen=True, slots=True)
class IfcSettings:
    """Information-flow settings (``PAPAIA_STUDIO_IFC_*``)."""

    #: Clearance of every member of the tenant (spec Q1: up to ``internal``).
    baseline_clearance: DataClass = DataClass.INTERNAL
    #: Refuse calls without a frame token (the console sends one per iframe).
    require_frames: bool = True
    #: Lifetime of implicit (user x release) frames after their last raise.
    implicit_frame_ttl: int = 7 * 24 * 3600


@dataclass(frozen=True, slots=True)
class RpcSettings:
    """Tunables of the dispatcher (from :class:`papaia_studio_gateway.config.Settings`)."""

    user_bucket: BucketSpec
    app_bucket: BucketSpec
    min_group_size: int
    connector_timeout: float
    export_max_rows: int
    export_ttl: int
    ifc: IfcSettings = field(default_factory=IfcSettings)
    #: Hosts of the installation: addresses on them (and their subdomains) stay
    #: in model answers; every other address is removed (PLT-60 (3)).
    own_hosts: tuple[str, ...] = ()
    #: Address of the console (``PAPAIA_STUDIO_PUBLIC_URL``) for links to an entry.
    public_url: str = ""
    #: Claim of the session's IdP token that names the person (``PAPAIA_STUDIO_CLAIM_SUBJECT``).
    subject_claim: str = "sub"
    #: Speech recognition (ADR-0090); the default has none.
    speech: SpeechSettings = field(default_factory=SpeechSettings)
    #: Reading documents (ADR-0103).
    documents: DocumentSettings = field(default_factory=DocumentSettings)
    #: Files picked in the shell (ADR-0117).
    files: FileSettings = field(default_factory=FileSettings)


@dataclass(slots=True)
class _Call:
    """Per-request state shared by the method handlers."""

    session: Session
    principal: Principal
    release: ReleaseDocument
    manifest: Manifest
    context: ReleaseContext
    bundle: PolicyBundle
    preset: Preset
    switches: KillSwitchSet
    now: datetime
    method: str
    pseudonym: str
    scope: Scope | None = None
    decision: Decision | None = None
    result_size: int = 0
    detail: bool = False
    arguments: Mapping[str, Any] = field(default_factory=dict)
    decision_id: str = ""
    frame: Frame | None = None
    #: Language of the browser (``Accept-Language``), used when the sign-in has none.
    language: str | None = None
    #: Current frame label (rises during the call).
    label: Label = BOTTOM
    clearance: DataClass = DataClass.PUBLIC
    #: Information-flow reasons recorded for an *allowed* call (masking, withheld rows).
    notes: list[str] = field(default_factory=list)
    details: dict[str, int] = field(default_factory=dict)
    rows: int = 0
    #: Sign-in channel of the call (decision log): ``shell`` or ``assistant``.
    channel: str = "shell"
    #: Envelope id of the call (the shell repeats it for a retry of the same call).
    call_id: str = ""
    #: The shell's confirmation token of a write (envelope ``confirm``).
    confirm: str | None = None
    #: Receipt of a confirmed write, for the shell (never for the app).
    receipt: dict[str, Any] | None = None
    #: Accepted ``X-Papaia-Correlation-Id`` of the request (kit rule).
    correlation_id: str = ""
    #: What the call writes, sends or deletes; ``None`` for calls without an audit row.
    audit: AuditTarget | None = None

    @property
    def release_key(self) -> str:
        return f"{self.release.app_id}@{self.release.release_id}"

    def table_access(
        self, table: StoreTable | None, operation: TableOperation, columns: Collection[str] = ()
    ) -> RowAccess:
        """Row visibility for ``operation`` on ``table`` per its grants (spec S-10).

        Refuses with ``forbidden_or_not_found`` when no grant of the table
        allows the operation to the caller; with ``rows: own`` the access is
        limited to the caller's rows, with ``rows: involved`` to those and the
        rows assigned to them. ``columns`` are the columns an update writes.
        """
        if table is None:  # pragma: no cover - undeclared tables are denied by policy
            raise error_for_reason(ReasonCode.UNDECLARED)
        principal = self.principal
        rows = _table_rows(
            table,
            self.release,
            principal,
            operation,
            audience=_is_person(principal, kiosk=self.session.is_kiosk),
        )
        if rows is None:
            raise store_grant_error()
        if rows is RowScope.ALL:
            return RowAccess(self.clearance, principal.groups)
        involved = rows is RowScope.INVOLVED
        if table.assignment is None or operation is TableOperation.READ:
            return RowAccess(self.clearance, principal.groups, principal.sub, assigned=involved)
        # Whoever works on an assigned entry confirms it; what it says stays as
        # it was assigned, also for the person who once wrote it (ADR-0104).
        confirms = (
            involved
            and operation is TableOperation.UPDATE
            and bool(columns)
            and set(columns) <= set(table.assignment.confirm)
        )
        return RowAccess(
            self.clearance,
            principal.groups,
            principal.sub,
            assigned=confirms,
            created="unassigned",
        )

    def require_assigner(self, table: StoreTable | None) -> RowAccess:
        """Access of a person who may assign entries of ``table`` (they see all rows)."""
        access = self.table_access(table, TableOperation.READ)
        principal = self.principal
        if table is None or not may_assign(
            table,
            is_owner=_is_owner(principal, self.release),
            groups=principal.groups,
            audience=_is_person(principal, kiosk=self.session.is_kiosk),
        ):
            raise store_grant_error()
        return access


def _is_person(principal: Principal, *, kiosk: bool) -> bool:
    """Whether the caller counts for a grant to everyone the app is shared with.

    Such a grant is made for people: not for a shared terminal and not for a
    shared, functional or service account.
    """
    return not kiosk and principal.account_type is AccountType.PERSONAL


def _table_rows(
    table: StoreTable,
    release: ReleaseDocument,
    principal: Principal,
    operation: TableOperation,
    *,
    audience: bool,
) -> RowScope | None:
    """The rows ``principal`` reaches with ``operation`` on ``table``; ``None``: not allowed."""
    return table_access(
        table,
        is_owner=_is_owner(principal, release),
        groups=principal.groups,
        audience=audience,
    ).get(operation)


def _is_owner(principal: Principal, release: ReleaseDocument) -> bool:
    return principal.sub in release.owners or principal.sub == release.author.sub


def _may_take(table: StoreTable, release: ReleaseDocument, person: AppPerson) -> bool:
    """Whether ``person`` would see and could confirm an entry of ``table``."""
    if not person.may_open:
        return False
    rights = table_access(
        table,
        is_owner=person.sub in release.owners or person.sub == release.author.sub,
        groups=frozenset(person.groups),
        audience=True,
    )
    return all(
        rights.get(operation) in {RowScope.INVOLVED, RowScope.ALL}
        for operation in (TableOperation.READ, TableOperation.UPDATE)
    )


def _person_ref(call: _Call, sub: str) -> str:
    return person_ref(call.principal.tenant, call.release.app_id, sub)


def _told_apart(call: _Call, people: Sequence[AppPerson]) -> dict[str, str]:
    """``{sub: name}``; people with one name get a part of their reference behind it.

    Whoever may assign gets the reference and the name of a person and nothing else
    (ADR-0104), so department or account are no way to tell two of them apart. The
    reference says nothing about them, but it is the same in the list and in the dialog.
    """
    names = {p.sub: plain(p.name) for p in people}
    shared = Counter(name.casefold() for name in names.values())
    return {
        sub: f"{plain(name, TITLE_LIMIT - 9)} ({_person_ref(call, sub)[:6]})"
        if name and shared[name.casefold()] > 1
        else name
        for sub, name in names.items()
    }


_LANGUAGE_TAG = re.compile(r"^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{1,8}){0,3}$")
_ACCEPT_LANGUAGE_MAX = 256


def browser_language(header: str | None) -> str | None:
    """The preferred language of an ``Accept-Language`` header, or ``None``.

    Only well-formed language tags are returned, so the value is safe to hand
    to an app; ``*`` and malformed entries are ignored.
    """
    if not header or len(header) > _ACCEPT_LANGUAGE_MAX:
        return None
    best: tuple[float, str] | None = None
    for part in header.split(","):
        tag, _, params = part.strip().partition(";")
        weight = 1.0
        if params.strip().startswith("q="):
            try:
                weight = float(params.strip()[2:])
            except ValueError:
                continue
        if weight <= 0 or not _LANGUAGE_TAG.match(tag):
            continue
        if best is None or weight > best[0]:
            best = (weight, tag)
    return best[1] if best else None


def _visible(manifest: Manifest, principal: Principal, release: ReleaseDocument) -> bool:
    """Gateway-side reach check (defence in depth; the control plane checks first)."""
    if principal.sub in release.owners or principal.sub == release.author.sub:
        return True
    visibility = manifest.spec.visibility
    if visibility.reach is Reach.PRIVATE:
        return False
    if visibility.reach is Reach.TESTGROUP:
        return principal.sub in visibility.users or not principal.groups.isdisjoint(
            visibility.groups
        )
    if visibility.reach in {Reach.TEAM, Reach.DEPARTMENT} and visibility.groups:
        # Same rule as the control plane: the app's own team always counts,
        # the listed groups widen the audience (they never narrow it).
        return not principal.groups.isdisjoint({manifest.metadata.team, *visibility.groups})
    return True


def _app_killed(switches: KillSwitchSet, release: ReleaseDocument) -> bool:
    """Kill switches that stop the whole app (tenant, app, release, owner)."""
    owners = set(release.owners)
    for switch in switches.switches:
        if switch.tenant != release.tenant:
            continue
        if (
            (switch.level is KillLevel.TENANT and switch.target == release.tenant)
            or (switch.level is KillLevel.APP and switch.target == release.app_id)
            or (switch.level is KillLevel.RELEASE and switch.target == release.release_id)
            or (switch.level is KillLevel.OWNER and switch.target in owners)
        ):
            return True
    return False


#: RPC methods that act (security spec 4.11): refused while the platform halt
#: is active. ``data.call`` is decided per tool (write and delete tools only);
#: reading, exporting for the person and ``task.context`` stay possible.
#: Methods that may answer ``confirmation_required``. The bridge of the shell has
#: the same list (``bridge.ts``): without it an app could never finish the call.
EFFECT_METHODS: Final = frozenset(
    {
        "data.call",
        "store.insert",
        "store.update",
        "store.delete",
        "store.assign",
        "egress.send",
        "flow.submit",
        "task.complete",
    }
)

_HALTED_METHODS: Final[Mapping[str, HaltEffect]] = {
    "store.insert": HaltEffect.WRITE,
    "store.update": HaltEffect.WRITE,
    "store.delete": HaltEffect.DELETE,
    "store.assign": HaltEffect.WRITE,
    "media.capture": HaltEffect.WRITE,
    "files.pick": HaltEffect.WRITE,
    "egress.send": HaltEffect.SEND,
    "flow.run": HaltEffect.FLOW_START,
    "flow.submit": HaltEffect.FLOW_START,
    "task.complete": HaltEffect.WRITE,
    "llm.chat": HaltEffect.MODEL,
    "document.read": HaltEffect.MODEL,
    "media.listen": HaltEffect.MODEL,
}

#: Recordings of one session: a sentence every two seconds, ten in a row.
_SPEECH_BUCKET: Final = BucketSpec(rate=0.5, burst=10)
#: Seconds until another recording is worth a try when too many are under way.
_SPEECH_RETRY: Final = 3
#: Scopes that read or write through a connection (connector tools, views).
_CONNECTION_SCOPES: Final = frozenset({ScopeKind.TOOL, ScopeKind.VIEW})
#: Module code of a call refused by a switch on its connection (spec S-06 no. 1).
CONNECTION_STOPPED: Final = "STUDIO-SOURCE-004"
#: Module code of a call to an app that was stopped (spec S-06 no. 2).
APP_STOPPED: Final = "STUDIO-HALT-001"


def _app_stopped() -> RpcError:
    error = error_for_reason(ReasonCode.KILLED)
    error.module_code = APP_STOPPED
    return error


class RpcService:
    """Validates, authorizes and executes SDK calls."""

    def __init__(  # noqa: PLR0913 - composition of collaborators
        self,
        *,
        settings: RpcSettings,
        state: PolicyState,
        control_plane: ControlPlaneClient,
        tokens: TokenService,
        sessions: SessionStore,
        sealed: SealedBox,
        access_log: AccessLog,
        security: SecurityEvents,
        rate_limiter: RateLimiter,
        mcp: McpConnectorClient,
        exchange_cache: TokenExchangeCache,
        http: httpx.AsyncClient,
        secrets: SecretResolver,
        views: ViewExecutor,
        llm: LlmProxy,
        store: AppStore | None,
        downloads: DownloadStore,
        usage: UsageTracker | None = None,
        frames: FrameStore | None = None,
        decisions: DecisionLog | None = None,
        volume: VolumeGuard | None = None,
        egress: EgressGate | None = None,
        token_endpoints: TokenEndpointAllowlist | None = None,
        outbound: OutboundHostPolicy | None = None,
        attachments: AttachmentStore | None = None,
        offline: OfflineReceipts | None = None,
        mailer: Mailer | None = None,
        egress_counters: EgressCounters | None = None,
        flow_steps: FlowSteps | None = None,
        data: DataMetrics | None | Callable[[], DataMetrics | None] = None,
        confirmations: WriteConfirmations | None = None,
        audit: AuditRecorder | None = None,
        audit_client: str,
        halt: HaltGuard | None = None,
        model_routes: ModelRoutes | None = None,
        scanner: FileScanner | None = None,
        storage_ledger: StorageLedger | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._settings = settings
        #: Malware scanner of picked files (ADR-0117); ``None`` without one.
        self._scanner = scanner
        self._state = state
        self._control_plane = control_plane
        self._tokens = tokens
        self._sessions = sessions
        self._sealed = sealed
        self._log = access_log
        self._security = security
        self._limiter = rate_limiter
        self._speech_slots = SpeechSlots(settings.speech)
        self._document_slots = DocumentSlots()
        self._mcp = mcp
        self._exchange_cache = exchange_cache
        self._http = http
        self._secrets = secrets
        self._views = views
        self._llm = llm
        self._store = store
        self._downloads = downloads
        self._usage = usage
        self._frames: FrameStore = frames if frames is not None else MemoryFrameStore()
        self._decisions: DecisionLog = decisions if decisions is not None else MemoryDecisionLog()
        self._volume = (
            volume if volume is not None else VolumeGuard(MemoryVolumeStore(), VolumeSettings())
        )
        self._egress = egress if egress is not None else EgressGate(enabled=False)
        #: ``None`` refuses every token exchange (no endpoint is trusted by default here;
        #: bootstrap passes the discovered IdP endpoint as the default entry).
        self._token_endpoints = token_endpoints
        self._outbound = outbound if outbound is not None else OutboundHostPolicy()
        self._attachments = attachments
        #: Shared across replicas with a database (ADR-0118), else in memory.
        self._storage = StorageMeter(
            rows=self._row_count, file_bytes=self._file_bytes, ledger=storage_ledger
        )
        self._offline = offline if offline is not None else MemoryOfflineReceipts()
        self._mailer = mailer
        self._egress_counters = (
            egress_counters if egress_counters is not None else MemoryEgressCounters()
        )
        self._flow_steps = flow_steps if flow_steps is not None else FlowSteps(http, None)
        #: Dashboard figures from papaia Data (S-16); ``None`` answers ``STUDIO-DATA-001``.
        self._data = data
        #: Platform halt (spec S-06 no. 3): checked before every effect.
        self._halt = halt if halt is not None else HaltGuard()
        #: Class of each model route in the platform catalog (STU-04-A3);
        #: stand-alone without a catalog.
        self._model_routes = model_routes if model_routes is not None else ModelRoutes(None)
        self._clock = clock
        self._confirmations = (
            confirmations if confirmations is not None else WriteConfirmations(sealed, clock=clock)
        )
        #: ``papaia.audit/1`` rows of the calling side (STU-05, GV-01).
        self.audit: AuditRecorder = audit if audit is not None else MemoryAuditRecorder()
        #: The gateway's own client at the identity provider: ``azp`` of its rows.
        self._audit_client = audit_client
        self._manifests: dict[str, Manifest] = {}
        self._handlers: dict[str, Callable[[_Call, dict[str, Any]], Any]] = {
            "data.call": self._data_call,
            "data.view": self._data_view,
            "data.metric": self._data_metric,
            "llm.chat": self._llm_chat,
            "store.query": self._store_query,
            "store.aggregate": self._store_aggregate,
            "store.insert": self._store_insert,
            "store.update": self._store_update,
            "store.delete": self._store_delete,
            "store.assign": self._store_assign,
            "store.assignees": self._store_assignees,
            "store.assignments": self._store_assignments,
            "export.create": self._export_create,
            "egress.send": self._egress_send,
            "flow.run": self._flow_run,
            "flow.runs": self._flow_runs,
            "flow.submit": self._flow_submit,
            "flow.entries": self._flow_entries,
            "task.context": self._task_context,
            "task.complete": self._task_complete,
            "user.me": self._user_me,
            "app.info": self._app_info,
            "media.read": self._media_read,
            "document.read": self._document_read,
            "files.info": self._files_info,
            "files.open": self._files_open,
        }

    @property
    def audit_client(self) -> str:
        """The gateway's own client at the identity provider (``azp`` of its rows)."""
        return self._audit_client

    @property
    def frames(self) -> FrameStore:
        """Frame storage (session end, housekeeping)."""
        return self._frames

    @property
    def decisions(self) -> DecisionLog:
        """Decision log (admin API)."""
        return self._decisions

    @property
    def volume(self) -> VolumeGuard:
        """Volume guard (admin API)."""
        return self._volume

    @property
    def settings(self) -> RpcSettings:
        """Dispatcher settings."""
        return self._settings

    @property
    def attachments(self) -> AttachmentStore | None:
        """Attachment storage (upload and download routes)."""
        return self._attachments

    @property
    def scanner(self) -> FileScanner | None:
        """Malware scanner of picked files, if one is configured."""
        return self._scanner

    @property
    def speech_available(self) -> bool:
        """Whether the operator named a model for speech recognition (ADR-0090)."""
        return self._settings.speech.model is not None

    @property
    def offline(self) -> OfflineReceipts | None:
        """Receipts of offline-queued inserts (purged by the maintenance job)."""
        return self._offline

    @property
    def outbound(self) -> OutboundHostPolicy:
        """Outbound host policy (``PAPAIA_STUDIO_OUTBOUND_ALLOW_HOSTS``)."""
        return self._outbound

    @property
    def flow_connected(self) -> bool:
        """Whether the platform's Flow has an address and an exchange right now."""
        return self._flow_steps.enabled

    @property
    def flow_console_url(self) -> str | None:
        """Flow's console as configured right now, or ``None``."""
        config = self._flow_steps.config
        return None if config is None else config.console_url

    @property
    def data(self) -> DataMetrics | None:
        """papaia Data as configured right now (a callable is asked on every use)."""
        return self._data() if callable(self._data) else self._data

    @data.setter
    def data(self, value: DataMetrics | None | Callable[[], DataMetrics | None]) -> None:
        self._data = value

    # ------------------------------------------------------------------ entry
    async def resolve(
        self, session: Session, *, slug: str, release_id: str, current: bool = False
    ) -> tuple[ReleaseDocument, Manifest, Principal]:
        """Resolve a visible release for the session's user (or raise ``not_found``).

        ``current``: ``release_id`` may be :data:`CURRENT_RELEASE`, the release in
        force. Only a call of a workflow run names no version (ADR-0113); the
        shell always sends the release it was started with, so that a promotion
        or rollback reaches it.
        """
        if release_id == CURRENT_RELEASE and not current:
            raise RpcError.gateway(ErrorCode.NOT_FOUND, "release not resolvable")
        identity = session.identity
        principal = identity.principal(session.created_at)
        assertion = self._tokens.mint_principal_assertion(
            principal,
            display_name=identity.display_name,
            qualification_claims=identity.qualification_claims(),
        )
        release = await self._state.release(
            tenant=principal.tenant,
            slug=slug,
            release_id=release_id,
            sub=principal.sub,
            assertion=assertion,
            groups=principal.groups,
        )
        manifest = self._manifest(release)
        if not _visible(manifest, principal, release):
            raise RpcError.gateway(ErrorCode.NOT_FOUND, "release not visible")
        return release, manifest, principal

    async def create_frame(
        self, session: Session, *, slug: str, release_id: str, task_id: str | None = None
    ) -> Frame:
        """Start a frame for a new iframe of one release; returns it with its token as key.

        The returned frame's ``key`` is the *token* (not its digest) so the
        caller can hand it to the shell; storage only ever sees the digest.
        With ``task_id`` the frame serves that Flow task (S-18): Flow must
        confirm that the person is an assignee and the task must name this
        app, at this release number or a later one.
        """
        release, _, _ = await self.resolve(session, slug=slug, release_id=release_id)
        if _app_killed(self._state.killswitches(), release):
            # The task is not touched: it stays open in Flow (STU-21-A6).
            raise _app_stopped()
        if task_id is not None:
            task = await self.open_task(session, task_id)
            if task.app is None or not task.app.names(app_id=release.app_id, slug=release.slug):
                raise reason_error("flow_task_app_mismatch", ErrorCode.USER_FORBIDDEN)
            low = task.app.min_release
            if low is not None and (release.number is None or release.number < low):
                raise reason_error("flow_task_release_too_old", ErrorCode.USER_FORBIDDEN)
        token = new_token()
        frame = Frame(
            key=token_digest(token),
            tenant=release.tenant,
            session_hash=session.id_hash,
            app_id=release.app_id,
            release_id=release.release_id,
            label=BOTTOM,
            explicit=True,
            expires_at=session.expires_at,
            task_id=task_id,
        )
        await self._frames.create(frame)
        return replace(frame, key=token.encode("ascii"))

    async def app_stopped(
        self, session: Session, *, app_id: str, slug: str, release_id: str
    ) -> bool | None:
        """Whether an emergency stop covers the whole app; ``None``: not known right now.

        Asked every few seconds by every open app, so it is answered from the
        set the gateway keeps in memory. Only an active switch on a person
        needs the release, which names the owners; it comes from the release
        cache. A hint for the screen: every call is still decided on its own.
        """
        tenant = session.identity.tenant
        try:
            switches = self._state.killswitches()
        except RpcError:
            return None
        named = {
            (KillLevel.TENANT, tenant),
            (KillLevel.APP, app_id),
            (KillLevel.RELEASE, release_id),
        }
        mine = [s for s in switches.switches if s.tenant == tenant]
        if any((s.level, s.target) in named for s in mine):
            return True
        if not any(s.level is KillLevel.OWNER for s in mine):
            return False
        try:
            release, _, _ = await self.resolve(session, slug=slug, release_id=release_id)
        except RpcError as exc:
            return True if exc.code is ErrorCode.KILLED else None
        return _app_killed(switches, release)

    async def open_task(self, session: Session, task_id: str) -> FlowTask:
        """The Flow task as the session's person sees it (Flow checks the assignment)."""
        config = self._flow_steps.config
        if config is None:
            # Not "not yours": Flow is missing, stopped or not connected right now.
            raise reason_error("flow_not_connected", ErrorCode.UNAVAILABLE)
        token = await self._session_flow_token(session, config.exchange)
        try:
            return await self._flow_steps.task(
                task_id, token=token, request_id=current_request_id()
            )
        except FlowStepError as exc:
            raise _flow_step_error(exc) from exc

    async def handle(
        self, session: Session, envelope: RpcEnvelope, *, language: str | None = None
    ) -> RpcResult:
        """Execute one call and return its ``result``; raises :class:`RpcError`.

        ``language`` is the browser's preferred language; ``user.me`` falls back
        to it when the identity provider sends no locale.
        """
        started = time.monotonic()
        handler = self._handlers.get(envelope.method)
        if handler is None:
            raise RpcError.gateway(ErrorCode.METHOD_NOT_ALLOWED, "unknown method")
        await self._take_session_rate(session)
        call = await self._new_call(
            session,
            slug=envelope.app_slug,
            version=envelope.version,
            app_id=envelope.app_id,
            method=envelope.method,
        )
        call.language = language
        call.call_id = envelope.id
        call.confirm = envelope.confirm
        call.audit = self._audit_target(call, envelope.method, envelope.params)
        result = await self._run(
            call, envelope.frame, lambda c: handler(c, envelope.params), started
        )
        return RpcResult(result, call.receipt)

    async def _take_session_rate(self, session: Session) -> None:
        """The bucket of one session, taken before its release is resolved.

        Resolving a release asks the control plane; a per-session bucket in
        front of it keeps random slugs or a killed app from turning into a
        flood of control-plane lookups (SR-09). Generous: four times the
        per-app user bucket, because one session may run several apps.
        """
        spec = self._settings.user_bucket
        taken = await self._limiter.take(
            f"s:{session.id_hash.hex()}", BucketSpec(rate=spec.rate * 4, burst=spec.burst * 4)
        )
        if not taken.allowed:
            raise RpcError.gateway(ErrorCode.RATE_LIMITED, retry_after=taken.retry_after)

    async def _new_call(
        self,
        session: Session,
        *,
        slug: str,
        version: str,
        app_id: str | None,
        method: str,
        current: bool = False,
    ) -> _Call:
        """Resolve the release and build the per-call state (``current`` as in :meth:`resolve`)."""
        release, manifest, principal = await self.resolve(
            session, slug=slug, release_id=version, current=current
        )
        pseudonym = self._log.pseudonym(principal.tenant, principal.sub)
        if app_id is not None and app_id != release.app_id:
            # The shell is trusted to send its own state; a mismatch means a
            # bug or a tampered shell. The resolved release is used regardless.
            self._security.emit(
                "app_id_mismatch", tenant=principal.tenant, user=pseudonym, app=release.app_id
            )
        switches = self._state.killswitches()
        bundle = await self._state.bundle(principal.tenant)
        call = _Call(
            session=session,
            principal=principal,
            release=release,
            manifest=manifest,
            context=ReleaseContext(
                tenant=release.tenant,
                app_id=release.app_id,
                release_id=release.release_id,
                manifest=manifest,
                approved_scopes=release.approved(),
                reviewed=release.reviewed,
                author=release.author.to_core(),
                owners=frozenset(release.owners),
            ),
            bundle=bundle,
            preset=bundle.parsed_preset(),
            switches=switches,
            now=self._clock(),
            method=method,
            pseudonym=pseudonym,
            decision_id=new_decision_id(),
            correlation_id=current_correlation_id(),
        )
        call.clearance = self.clearance(principal.groups, bundle)
        return call

    async def _run(
        self,
        call: _Call,
        frame_token: str | None,
        body: Callable[[_Call], Awaitable[Any]],
        started: float,
    ) -> Any:
        """Kill switch, kiosk, volume and frame checks around ``body``; always recorded."""
        error: RpcError | None = None
        try:
            if _app_killed(call.switches, call.release):
                raise _app_stopped()
            effect = _HALTED_METHODS.get(call.method)
            if effect is not None:
                self._require_no_halt(call, effect)
            if call.session.is_kiosk:
                self._check_kiosk(call)
            await self._check_volume(call)
            call.frame = (
                self._call_frame(call)
                if call.channel in {"assistant", RUN_CHANNEL}
                else await self._resolve_frame(call, frame_token)
            )
            call.label = call.frame.label
            result = await body(call)
            await self._account_volume(call)
            return result
        except RpcError as exc:
            exc.decision_id = call.decision_id
            error = exc
            raise
        except BaseException:
            # Answered as ``internal`` by the route; the audit row says so too.
            # ``BaseException``: a write cut off mid-flight (the client went
            # away, ``CancelledError``) has an unknown outcome, never ``allowed``.
            await self._audit_row(call, RpcError.gateway(ErrorCode.INTERNAL))
            call.audit = None
            raise
        finally:
            await self._audit_row(call, error)
            await self._record(call, error, started)

    def _require_no_halt(self, call: _Call, effect: HaltEffect) -> None:
        """Refuse ``effect`` during a platform halt or a platform update.

        The halt stops every effect (``STUDIO-HALT-002``), an update everything
        but model calls (``STUDIO-HALT-003``). The decision log records the
        refusal with its reason and the method; ``effect`` names what was
        stopped for the log line.
        """
        stopped = self._halt.stops(effect)
        if stopped is None:
            return
        _LOG.info(
            "effect refused by the platform", extra={"effect": effect.value, "reason": stopped}
        )
        raise update_error() if stopped == UPDATE_REASON else halt_error()

    @staticmethod
    def _call_frame(call: _Call) -> Frame:
        """A fresh frame for one call: an assistant's answer starts from nothing (ADR-0072)."""
        return Frame(
            key=token_digest(new_token()),
            tenant=call.principal.tenant,
            session_hash=None,
            app_id=call.release.app_id,
            release_id=call.release.release_id,
            label=BOTTOM,
            explicit=False,
            expires_at=call.now + timedelta(seconds=_ASSISTANT_FRAME_TTL),
        )

    async def assistant_query(  # noqa: PLR0913 - the parts of one assistant call
        self,
        session: Session,
        *,
        slug: str,
        release_id: str,
        query: str,
        inputs: Mapping[str, Any],
        ceiling: DataClass,
        public_only: bool,
        members: Sequence[GroupMember] | None = None,
    ) -> dict[str, Any]:
        """Run one offered query of a release for an assistant (ADR-0072).

        ``session`` is a transient session built from the verified assistant
        call (never stored). The query must be declared and approved on a
        reviewed release; the underlying view or table call then takes the
        same decision path as a browser call. The answer's label (after
        masking and row filtering) must stay within ``ceiling``; in a group
        room (``public_only``) it must also carry no reader clauses.

        ``members`` are the other members of a small group room (the caller
        left out). The answer is then evaluated for each of them with the same
        rules (reach, policy, clearance and reader clauses of the actual label,
        claim-bound parameters); only when every member may see it, it is
        returned in full. Otherwise it is abstracted to what the query's
        ``group_summary`` declares safe. The answer never says who lacks the
        right; the decision log records the member count and the outcome only.
        """
        started = time.monotonic()
        call = await self._new_call(
            session, slug=slug, version=release_id, app_id=None, method="assistant.query"
        )
        call.channel = "assistant"

        async def body(call: _Call) -> dict[str, Any]:
            spec = call.manifest.assistant_query(query)
            if spec is None or not call.release.reviewed:
                raise RpcError.gateway(ErrorCode.NOT_FOUND, "query not offered")
            scope = Scope.assistant(query)
            await self._decide(call, scope, consume_rate=False)
            call.arguments = dict(inputs)
            params = self._assistant_params(call, spec, inputs)
            limit = spec.max_rows
            if spec.source.view is not None:
                raw = await self._data_view(call, {"view": spec.source.view, "params": params})
                rows = [dict(r) for r in raw["rows"]]
                truncated = bool(raw.get("truncated")) or len(rows) > limit
            else:
                table = str(spec.source.table)
                raw = await self._store_query(
                    call, {"table": table, "where": params, "limit": limit + 1}
                )
                rows = [dict(r) for r in raw["rows"]]
                truncated = len(rows) > limit or raw.get("next_page_token") is not None
            source_scope = call.scope
            call.scope = scope
            label = call.label
            if label.data_class > ceiling or (public_only and label.readers):
                call.result_size = call.rows = 0
                raise ifc_error("assistant_room_class")
            columns = list(spec.columns)
            rows = [{c: r.get(c) for c in columns} for r in rows[:limit]]
            if members is not None:
                everyone = self._members_may_see(
                    call,
                    spec,
                    source_scope=source_scope,
                    params=params,
                    label=label,
                    members=members,
                )
                call.details["room_members"] = len({m.sub for m in members}) + 1
                call.details["room_abstracted"] = int(not everyone)
                if not everyone:
                    known = all(m.known for m in members)
                    summary = self._group_summary(call, spec, rows, ceiling, known=known)
                    call.result_size = call.rows = len(summary["rows"])
                    return {**summary, "truncated": truncated, "abstracted": True}
            call.result_size = call.rows = len(rows)
            return {
                "columns": columns,
                "rows": rows,
                "truncated": truncated,
                "data_class": label.data_class.value,
            }

        result: dict[str, Any] = await self._run(call, None, body, started)
        return result

    def _members_may_see(  # noqa: PLR0913 - the parts of one evaluation
        self,
        call: _Call,
        spec: AssistantQuery,
        *,
        source_scope: Scope | None,
        params: Mapping[str, Any],
        label: Label,
        members: Sequence[GroupMember],
    ) -> bool:
        """Whether every member of the room may see this answer (ADR-0072).

        Every member is evaluated (no early exit), so the work and the timing
        do not depend on who lacks the right. A listed subject unknown to the
        directory never counts as allowed. For a table source each member needs
        a read grant on the table reaching all rows; a read scope of
        ``rows: own`` (for the caller or a member) makes the answer
        person-bound (spec S-10).
        """
        catalog = call.bundle.catalog()
        claims = {b.from_claim for b in spec.params.values() if b.from_claim is not None}
        person_bound = False
        if spec.source.view is not None:
            for permission in call.manifest.permissions_of(ViewPermission):
                if permission.view == spec.source.view:
                    claims |= {
                        b.from_claim for b in permission.params.values() if b.from_claim is not None
                    }
            view = call.bundle.view(spec.source.view)
            source = call.bundle.data_source(view.source) if view is not None else None
            # Rows of a person-bound source depend on who asks: nobody else is known to see them.
            person_bound = source is None or source.identity != "service"
        table = None
        if spec.source.table is not None:
            table = next(
                (t for t in call.manifest.spec.store.tables if t.name == spec.source.table), None
            )
            # With ``rows: own`` the caller's rows are theirs alone (spec S-10).
            person_bound = (
                table is None
                or _table_rows(
                    table,
                    call.release,
                    call.principal,
                    TableOperation.READ,
                    audience=_is_person(call.principal, kiosk=call.session.is_kiosk),
                )
                is not RowScope.ALL
            )
        scopes: list[tuple[Scope, dict[str, Any]]] = [(Scope.assistant(spec.name), {})]
        if source_scope is not None:
            scopes.append((source_scope, dict(params)))
        verdicts: dict[str, bool] = {}
        for member in members:
            allowed = member.known and member.may_open and not person_bound
            principal = member.principal
            if principal is not None:
                allowed &= _visible(call.manifest, principal, call.release)
                if table is not None:
                    # The table's grants, as store.query would apply them to this member:
                    # no read grant, or only their own rows, means not the same answer.
                    rows = _table_rows(
                        table,
                        call.release,
                        principal,
                        TableOperation.READ,
                        audience=_is_person(principal, kiosk=False),
                    )
                    allowed &= rows is RowScope.ALL
                for scope, arguments in scopes:
                    decision = evaluate(
                        principal,
                        call.context,
                        catalog,
                        CallRequest(scope, arguments, None, False, False),
                        call.preset,
                        now=call.now,
                        kill_switches=call.switches,
                    )
                    allowed &= decision.allow
                clearance = self.clearance(principal.groups, call.bundle)
                allowed &= label.check_reader(clearance, principal.groups) is None
                for claim in claims:
                    mine = call.principal.attributes.get(claim)
                    allowed &= mine is not None and principal.attributes.get(claim) == mine
            verdicts[member.sub] = verdicts.get(member.sub, True) and allowed
        return all(verdicts.values())

    def _group_summary(
        self,
        call: _Call,
        spec: AssistantQuery,
        rows: Sequence[Mapping[str, Any]],
        ceiling: DataClass,
        *,
        known: bool,
    ) -> dict[str, Any]:
        """The abstracted answer: the declared count and harmless columns, nothing else.

        A summary column is kept only when its class (per call, from the
        catalog or the store declaration) is at most ``internal`` and within
        the room's ceiling, and only when every member is a known person of the
        tenant; otherwise the answer is the count alone (or nothing but the
        link the gateway adds).
        """
        summary = spec.group_summary
        columns: list[str] = []
        data_class = DataClass.PUBLIC
        if summary is not None and known:
            for column in summary.columns:
                found = self._summary_class(call, spec, column)
                if found <= ASSISTANT_SUMMARY_MAX_CLASS and found <= ceiling:
                    columns.append(column)
                    data_class = max(data_class, found)
        distinct: list[dict[str, Any]] = []
        for row in rows:
            item = {c: row.get(c) for c in columns}
            if columns and item not in distinct:
                distinct.append(item)
        return {
            "columns": columns,
            "rows": distinct,
            "count": len(rows) if summary is not None and summary.count else None,
            "data_class": data_class.value,
        }

    @staticmethod
    def _summary_class(call: _Call, spec: AssistantQuery, column: str) -> DataClass:
        """Class of one summary column now; unknown is the highest class."""
        if spec.source.view is not None:
            view = call.bundle.view(spec.source.view)
            if view is None:
                return DataClass.highest()
            raw = view.column_classes.get(column)
            return parse_data_class(raw if raw is not None else view.data_class)
        found = call.manifest.summary_column_class(spec, column)
        return found if found is not None else DataClass.highest()

    @staticmethod
    def _assistant_params(call: _Call, spec: Any, inputs: Mapping[str, Any]) -> dict[str, Any]:
        """Bound parameters of a query: claims of the person, checked inputs, fixed values."""
        params: dict[str, Any] = {}
        for name, binding in spec.params.items():
            if binding.from_claim is not None:
                value = call.principal.attributes.get(binding.from_claim)
                if value is None or value == "":
                    # A missing claim never widens the answer: refuse instead.
                    raise RpcError.gateway(ErrorCode.USER_FORBIDDEN, "claim missing")
                params[name] = value
            elif binding.from_input is not None:
                if binding.from_input in inputs:
                    params[name] = inputs[binding.from_input]
            else:
                params[name] = binding.value
        return params

    async def upload_attachment(
        self, session: Session, *, slug: str, version: str, frame: str | None, data: bytes
    ) -> AttachmentRecord:
        """Store a photo captured by the shell (S6, ``POST /gw/v1/attachments``).

        Decided like an SDK call (scope ``media:photo``, kill switches, frame),
        recorded in the decision log as method ``media.capture``.
        """
        call = await self._new_call(
            session, slug=slug, version=version, app_id=None, method="media.capture"
        )

        async def body(call: _Call) -> AttachmentRecord:
            return await self._store_attachment(call, data)

        found: AttachmentRecord = await self._run(call, frame, body, time.monotonic())
        return found

    async def _row_count(self, tenant: str, app_id: str) -> int | None:
        return None if self._store is None else await self._store.row_count(tenant, app_id)

    async def _file_bytes(self, tenant: str, app_id: str) -> int | None:
        if self._attachments is None:
            return None
        return await self._attachments.usage(tenant, app_id)

    @property
    def storage(self) -> StorageMeter:
        """Storage budgets per app (ADR-0118)."""
        return self._storage

    def _bytes_reserved(self, call: _Call, size: int) -> AbstractAsyncContextManager[Reservation]:
        """Bytes of one photo or file reserved under the app's file budget (ADR-0118)."""
        return self._storage.bytes_reserved(
            call.principal.tenant, call.release.app_id, call.bundle.budgets, size
        )

    async def _store_attachment(self, call: _Call, data: bytes) -> AttachmentRecord:
        if self._attachments is None:
            raise RpcError.gateway(ErrorCode.METHOD_NOT_ALLOWED, "attachments not configured")
        call.detail = True
        await self._decide(call, Scope.media("photo"))
        media_class = self._media_class(call, MediaCapture.PHOTO)
        try:
            clean, width, height = inspect_jpeg(data)
        except AttachmentError as exc:
            raise reason_error("attachment_invalid", ErrorCode.INVALID_PARAMS, str(exc)) from exc
        # Attachments follow the app's retention (metadata.retention_days),
        # like the store rows that reference them.
        async with self._bytes_reserved(call, len(clean)):
            return await self._put_photo(
                call, self._attachments, clean, (width, height), media_class
            )

    @staticmethod
    async def _put_photo(
        call: _Call,
        attachments: AttachmentStore,
        clean: bytes,
        size: tuple[int, int],
        media_class: DataClass,
    ) -> AttachmentRecord:
        width, height = size
        retention = call.manifest.metadata.retention_days
        expires = call.now + timedelta(days=retention) if retention is not None else None
        record = AttachmentRecord(
            id=new_attachment_id(),
            tenant=call.principal.tenant,
            app_id=call.release.app_id,
            release_id=call.release.release_id,
            owner_sub=call.principal.sub,
            mime="image/jpeg",
            size_bytes=len(clean),
            width=width,
            height=height,
            # The photo carries the frame's label as well as the media class
            # (S6): what the frame already read stays attached to what it stores.
            label=call.label.join(Label(media_class)),
            data=clean,
            created_at=call.now,
            expires_at=expires,
        )
        await attachments.put(record)
        call.result_size = len(clean)
        return record

    @staticmethod
    def _media_class(call: _Call, capture: MediaCapture) -> DataClass:
        """The declared class of what is captured (the highest of several entries).

        Photos and speech are separate entries, because both can differ in class.
        """
        classes = [
            p.class_ for p in call.manifest.permissions_of(MediaPermission) if capture in p.capture
        ]
        known = [c for c in classes if c is not None]
        if not known or len(known) != len(classes):
            # The manifest lint refuses an entry without a class.
            raise error_for_reason(ReasonCode.UNDECLARED)  # pragma: no cover
        return max(known)

    async def upload_file(  # noqa: PLR0913 - the parts of one upload
        self,
        session: Session,
        *,
        slug: str,
        version: str,
        frame: str | None,
        data: bytes,
        name: str,
    ) -> AttachmentRecord:
        """Store a file picked in the shell (ADR-0117, ``POST /gw/v1/files``).

        Decided like an SDK call (scope ``media:file``, kill switches, halt,
        frame), recorded in the decision log as method ``files.pick``.
        """
        call = await self._new_call(
            session, slug=slug, version=version, app_id=None, method="files.pick"
        )

        async def body(call: _Call) -> AttachmentRecord:
            return await self._store_file(call, data, name)

        found: AttachmentRecord = await self._run(call, frame, body, time.monotonic())
        return found

    async def _store_file(self, call: _Call, data: bytes, name: str) -> AttachmentRecord:
        if self._attachments is None:
            raise RpcError.gateway(ErrorCode.METHOD_NOT_ALLOWED, "attachments not configured")
        call.detail = True
        await self._decide(call, Scope.media(MediaCapture.FILE.value))
        file_class = self._media_class(call, MediaCapture.FILE)
        files = self._settings.files
        if files.require_scanner and self._scanner is None:
            # The security profile asks for a scanner and there is none: no file
            # is taken rather than one unscanned (ADR-0117).
            raise reason_error("file_scanner_required", ErrorCode.UNAVAILABLE)
        try:
            checked = await asyncio.to_thread(check_file, data, max_bytes=files.max_bytes)
        except FileRefusedError as exc:
            code = (
                ErrorCode.PAYLOAD_TOO_LARGE
                if exc.reason == "file_too_large"
                else ErrorCode.INVALID_PARAMS
            )
            raise reason_error(exc.reason, code, exc.detail) from exc
        async with self._bytes_reserved(call, len(checked.data)):
            return await self._put_file(call, self._attachments, checked, name, file_class)

    async def _put_file(  # noqa: PLR0913 - the parts of one stored file
        self,
        call: _Call,
        attachments: AttachmentStore,
        checked: CheckedFile,
        name: str,
        file_class: DataClass,
    ) -> AttachmentRecord:
        retention = call.manifest.metadata.retention_days
        expires = call.now + timedelta(days=retention) if retention is not None else None
        tenant, app_id = call.principal.tenant, call.release.app_id
        record = AttachmentRecord(
            id=new_attachment_id(),
            tenant=tenant,
            app_id=app_id,
            release_id=call.release.release_id,
            owner_sub=call.principal.sub,
            mime=checked.mime,
            size_bytes=len(checked.data),
            width=checked.width,
            height=checked.height,
            # Like a photo: what the frame has read stays attached to the file.
            label=call.label.join(Label(file_class)),
            data=checked.data,
            created_at=call.now,
            expires_at=expires,
            kind="file",
            name=download_name(name, checked.extension),
            status="clean" if self._scanner is None else "pending",
        )
        await attachments.put(record)
        if self._scanner is not None:
            try:
                result = await self._scanner.scan(checked.data)
            except ScannerLimitError as exc:
                # Above the scanner's stream limit: refused as too large, like a file
                # above the gateway's own limit, and never taken unscanned.
                await attachments.delete_ids(tenant, app_id, [record.id], "file")
                raise reason_error("file_too_large", ErrorCode.PAYLOAD_TOO_LARGE, str(exc)) from exc
            except ScannerError as exc:
                await attachments.delete_ids(tenant, app_id, [record.id], "file")
                raise reason_error(
                    "file_scanner_unavailable", ErrorCode.UNAVAILABLE, str(exc)
                ) from exc
            if result.verdict == "infected":
                await attachments.delete_ids(tenant, app_id, [record.id], "file")
                self._security.emit(
                    "file_infected",
                    tenant=tenant,
                    user=call.pseudonym,
                    app=app_id,
                    release=call.release.release_id,
                    signature=(result.signature or "")[:200],
                    mime=checked.mime,
                    bytes=len(checked.data),
                )
                raise reason_error("file_infected", ErrorCode.INVALID_PARAMS)
            await attachments.mark_clean(tenant, record.id, self._scanner.name)
            record = replace(record, status="clean", scanned_by=self._scanner.name)
        call.result_size = record.size_bytes
        return record

    async def read_file(
        self, session: Session, *, slug: str, version: str, frame: str | None, attachment_id: str
    ) -> AttachmentRecord:
        """``GET /gw/v1/files/{id}``: frame-bound read of a file that raises the frame label."""
        call = await self._new_call(
            session, slug=slug, version=version, app_id=None, method="files.read"
        )

        async def body(call: _Call) -> AttachmentRecord:
            call.detail = True
            await self._decide(call, Scope.media(MediaCapture.FILE.value))
            (record,) = await self._load_attachments(call, [attachment_id], kinds=_FILES)
            await self._raise(call, record.label)
            call.result_size = record.size_bytes
            return record

        found: AttachmentRecord = await self._run(call, frame, body, time.monotonic())
        return found

    async def transcribe(  # noqa: PLR0913 - the parts of one recording
        self,
        session: Session,
        *,
        slug: str,
        version: str,
        frame: str | None,
        read: Callable[[], Awaitable[bytes]],
        content_type: str,
        language: SpeechLanguage | None = None,
        browser: str | None = None,
    ) -> Transcript:
        """Turn a recording of the shell into text (ADR-0090, ``POST /gw/v1/speech``).

        Decided like an SDK call (scope ``media:speech``, kill switches, halt,
        kiosk, rate limits, budgets, frame) and recorded in the decision log as
        method ``media.listen``. Neither the recording nor the text is stored,
        logged or part of any record. ``read`` fetches the recording; it is
        called once the call is allowed and there is room for it, because the
        bytes stay in memory until the model has answered.
        """
        await self._take_session_rate(session)
        holder = session.id_hash.hex()
        taken = await self._limiter.take(f"speech:{holder}", _SPEECH_BUCKET)
        if not taken.allowed:
            raise RpcError.gateway(ErrorCode.RATE_LIMITED, retry_after=taken.retry_after)
        try:
            with self._speech_slots.take(holder):
                call = await self._new_call(
                    session, slug=slug, version=version, app_id=None, method="media.listen"
                )
                call.language = browser

                async def body(call: _Call) -> Transcript:
                    return await self._transcribe(call, read, content_type, language)

                found: Transcript = await self._run(call, frame, body, time.monotonic())
                return found
        except SpeechBusyError:
            raise RpcError.gateway(
                ErrorCode.RATE_LIMITED, "recordings in flight", retry_after=_SPEECH_RETRY
            ) from None

    async def _transcribe(
        self,
        call: _Call,
        read: Callable[[], Awaitable[bytes]],
        content_type: str,
        language: SpeechLanguage | None,
    ) -> Transcript:
        call.detail = True
        await self._decide(call, Scope.media(MediaCapture.SPEECH.value))
        label = Label(self._media_class(call, MediaCapture.SPEECH))
        speech = self._settings.speech
        model = call.bundle.llm_model(speech.model) if speech.model is not None else None
        if model is None:
            raise reason_error("speech_not_set_up", ErrorCode.METHOD_NOT_ALLOWED)
        self._require_model_right(call, model)
        try:
            recording = inspect_recording(await read(), content_type)
        except RecordingTooLongError as exc:
            raise reason_error("speech_too_long", ErrorCode.PAYLOAD_TOO_LARGE, str(exc)) from exc
        except RecordingError as exc:
            raise reason_error("speech_invalid", ErrorCode.INVALID_PARAMS, str(exc)) from exc
        # What the frame has seen may be spoken about, so the recording is at
        # least as sensitive as the frame's label and as the declared class.
        data_class = call.label.join(label).data_class
        routes = self._model_routes.current()
        backend = choose_backend(model, data_class, call.preset, routes)
        if backend is None:
            if routes is not None:
                await self._audit_route_refusal(
                    call, model, routes, data_class, operation="transcribe"
                )
            error = error_for_reason(ReasonCode.CLASS_POLICY)
            error.extra_reasons = (IfcReason.LLM_LABEL.value,)
            raise error
        spoken = language or speech_language(call.session.identity.locale, call.language)
        try:
            text = await self._ask_model(
                call,
                backend,
                alias=model.alias,
                data_class=data_class,
                operation="transcribe",
                send=lambda: self._llm.transcribe(
                    backend,
                    data_class=data_class,
                    recording=recording,
                    language=spoken,
                    max_seconds=speech.timeout,
                ),
            )
        except RpcError as exc:
            if exc.code is ErrorCode.UNAVAILABLE:
                exc.message_key = "gateway.speech_failed"
            raise
        # The person's own words are input, not model output: they do not set
        # the mark ``model`` (ADR-0090). Their class reaches the frame first.
        await self._raise(call, label)
        return Transcript(text, spoken)

    def _require_model_right(self, call: _Call, model: LlmModelConfig) -> None:
        """The catalog's limits of a model the app does not name itself.

        ``llm.chat`` gets them from its ``llm:`` scope. Speech has the scope
        ``media:speech``, so the groups of the model and the switches on its
        scopes are checked here.
        """
        for with_data in (False, True):
            if call.switches.match(
                tenant=call.release.tenant,
                app_id=call.release.app_id,
                release_id=call.release.release_id,
                owners=call.release.owners,
                scope=Scope.llm(model.alias, with_data=with_data),
            ):
                raise error_for_reason(ReasonCode.KILLED)
        needed = frozenset(model.required_groups)
        if needed and needed.isdisjoint(call.principal.groups):
            raise error_for_reason(ReasonCode.USER_FORBIDDEN)
        if needed and not call.context.reviewed and needed.isdisjoint(call.context.author.groups):
            raise error_for_reason(ReasonCode.AUTHOR_CEILING)

    async def read_attachment(
        self, session: Session, *, slug: str, version: str, frame: str | None, attachment_id: str
    ) -> AttachmentRecord:
        """``GET /gw/v1/attachments/{id}``: frame-bound read that raises the frame label."""
        call = await self._new_call(
            session, slug=slug, version=version, app_id=None, method="media.read"
        )

        async def body(call: _Call) -> AttachmentRecord:
            call.detail = True
            await self._decide(call, Scope.media("photo"))
            (record,) = await self._load_attachments(call, [attachment_id])
            await self._raise(call, record.label)
            call.result_size = record.size_bytes
            return record

        found: AttachmentRecord = await self._run(call, frame, body, time.monotonic())
        return found

    def _check_kiosk(self, call: _Call) -> None:
        """Restrictions of a shared terminal (S9) beyond the core's scope rules.

        The core refuses egress and offline scopes in kiosk sessions; the
        device configuration further limits the apps and whether exports are
        allowed. Refusals carry ``kiosk_not_allowed``.
        """
        kiosk = call.session.kiosk
        if kiosk is None:
            raise error_for_reason(ReasonCode.KIOSK_NOT_ALLOWED)
        if kiosk.allowed_app_ids and call.release.app_id not in kiosk.allowed_app_ids:
            raise error_for_reason(ReasonCode.KIOSK_NOT_ALLOWED)
        if call.method in {"export.create", "files.open"} and not kiosk.allow_export:
            # A file saved on a shared device stays there for the next person.
            raise error_for_reason(ReasonCode.KIOSK_NOT_ALLOWED)
        if call.method in {
            "egress.send",
            "flow.run",
            "flow.runs",
            "flow.submit",
            "flow.entries",
            "store.assign",
            "store.assignees",
            "store.assignments",
            "task.context",
            "task.complete",
        }:
            # Shared terminals neither send to Flow nor show a person's runs, tasks or orders.
            raise error_for_reason(ReasonCode.KIOSK_NOT_ALLOWED)

    def model_tester(self) -> ModelTester:
        """The administrators' test of a model, with this service's rules (ADR-0110)."""
        return ModelTester(
            self._llm,
            self._outbound,
            documents=self._settings.documents,
            speech=self._settings.speech,
        )

    def platform_routes(self) -> PlatformRoutes | None:
        """The route classes of the platform catalog in force now; ``None`` stand-alone."""
        return self._model_routes.current()

    async def simulate(  # noqa: PLR0913 - the simulator's inputs
        self,
        session: Session,
        *,
        slug: str,
        release_id: str,
        subject: Principal,
        scope: str,
        label_class: DataClass | None = None,
    ) -> dict[str, Any]:
        """Explain what would happen if ``subject`` made one call (admin simulator).

        Runs the same rules as a real call (core policy, clearance, reader
        groups, egress allowlist) without touching any data source, rate
        limit, frame or log. ``label_class`` stands in for the frame label of
        sinks (LLM, export, egress).
        """
        release, manifest, _ = await self.resolve(session, slug=slug, release_id=release_id)
        bundle = await self._state.bundle(release.tenant)
        try:
            parsed = parse_scope(scope)
        except ScopeError as exc:
            raise RpcError.gateway(ErrorCode.INVALID_PARAMS, "scope") from exc
        context = ReleaseContext(
            tenant=release.tenant,
            app_id=release.app_id,
            release_id=release.release_id,
            manifest=manifest,
            approved_scopes=release.approved(),
            reviewed=release.reviewed,
            author=release.author.to_core(),
            owners=frozenset(release.owners),
        )
        routes = self._model_routes.current()
        catalog = bundle.catalog(routes=routes)
        if parsed.kind is ScopeKind.LLM and label_class is not None:
            model = bundle.llm_model(parsed.resource)
            backend = (
                choose_backend(model, label_class, bundle.parsed_preset(), routes)
                if model is not None
                else None
            )
            if model is not None and backend is not None:
                catalog = bundle.catalog({model.alias: backend}, routes)
        decision = evaluate(
            subject,
            context,
            catalog,
            CallRequest(parsed, {}, label_class, False, False),
            bundle.parsed_preset(),
            now=self._clock(),
            kill_switches=self._state.killswitches(),
        )
        reasons = [decision.reason_code.value]
        notes: list[str] = []
        clearance = self.clearance(subject.groups, bundle)
        source = bundle.source_classes().get(
            f"tool:{parsed.resource}"
            if parsed.kind is ScopeKind.TOOL
            else f"view:{parsed.resource}"
        )
        if source is not None:
            # The same gate as the real handler: with per-field classes the
            # call is allowed and fields are masked instead (RT-8).
            fields = self._field_classes(bundle, parsed)
            ifc = source_gate(source[0], fields, source[1]).check_reader(clearance, subject.groups)
            if ifc is not None:
                reasons.append(ifc.value)
            elif any(cls > clearance for cls in (*fields.values(), source[0])) and fields:
                notes.append(IfcReason.FIELDS_MASKED.value)
            if label_class is not None and not Label(label_class).flows_to(
                Label.of_source(*source)
            ):
                # Real calls refuse this when the app sends arguments (or for
                # write tools always); the simulator cannot know the arguments.
                notes.append(IfcReason.TOOL_ARGUMENT_LABEL.value)
        if parsed.kind is ScopeKind.STORE:
            # Rows are filtered per reader at query time; the simulator cannot
            # know which rows exist, only that some may be withheld.
            notes.append(IfcReason.ROWS_WITHHELD.value)
        if parsed.kind is ScopeKind.EGRESS and decision.allow:
            try:
                self._egress.target(bundle, parsed)
            except EgressNotAllowedError as exc:
                reasons.append(exc.reason.value)
        frozen = await self._volume.store.frozen(release.tenant, release.app_id)
        if frozen is not None:
            reasons.append(IfcReason.VOLUME_FROZEN.value)
        allow = decision.allow and len(reasons) == 1
        return {
            "allow": allow,
            "reason_codes": reasons,
            "notes": notes,
            "obligations": [str(o) for o in decision.obligations],
            "clearance": clearance.value,
            "source_class": None if source is None else source[0].value,
            "app_ceiling": app_ceiling_label(
                manifest, bundle.source_classes(), store_class=manifest.store_class
            ).to_json(),
            "app_id": release.app_id,
            "release_id": release.release_id,
        }

    @staticmethod
    def _field_classes(bundle: PolicyBundle, scope: Scope) -> dict[str, DataClass]:
        """Per-field classes of the tool or view behind ``scope`` (empty if none)."""
        if scope.kind is ScopeKind.TOOL:
            connector_id, _, tool_name = scope.resource.partition("/")
            connector = bundle.connector(connector_id)
            tool = (
                next((t for t in connector.tools if t.name == tool_name), None)
                if connector is not None
                else None
            )
            raw = tool.field_classes if tool is not None else {}
        elif scope.kind is ScopeKind.VIEW:
            view = bundle.view(scope.resource)
            raw = view.column_classes if view is not None else {}
        else:
            raw = {}
        return {k: parse_data_class(v) for k, v in raw.items()}

    def _manifest(self, release: ReleaseDocument) -> Manifest:
        key = f"{release.tenant}/{release.app_id}@{release.release_id}"
        manifest = self._manifests.get(key)
        if manifest is None:
            manifest = release.parsed_manifest()
            if len(self._manifests) > 10_000:  # noqa: PLR2004 - memory bound
                self._manifests.clear()
            self._manifests[key] = manifest
        return manifest

    # ------------------------------------------------------------- clearance
    def clearance(self, groups: frozenset[str], bundle: PolicyBundle) -> DataClass:
        """Clearance of a person with ``groups`` in this tenant (ADR-0020)."""
        rules = (
            None
            if bundle.clearances is None
            else [
                ClearanceRule(frozenset(c.groups), parse_data_class(c.max_class))
                for c in bundle.clearances
            ]
        )
        return clearance_of(
            groups,
            baseline=self._settings.ifc.baseline_clearance,
            rules=rules,
            sources=bundle.source_classes().values(),
        )

    # ---------------------------------------------------------------- frames
    def _frame_denied(self, call: _Call, reason: IfcReason, event: str) -> RpcError:
        self._security.emit(
            event,
            tenant=call.principal.tenant,
            user=call.pseudonym,
            app=call.release.app_id,
            release=call.release.release_id,
        )
        return ifc_error(reason.value, ErrorCode.NOT_FOUND)

    async def _resolve_frame(self, call: _Call, token: str | None) -> Frame:
        """The frame of this call, bound to session and release."""
        if token is None:
            if self._settings.ifc.require_frames:
                raise self._frame_denied(call, IfcReason.FRAME_REQUIRED, "ifc_frame_missing")
            # Implicit frame: one per user x release, shared by every tab and
            # every sign-in of that user, so neither re-login nor a second
            # tab starts from a clean label. Sandboxed app documents have an
            # opaque origin and no storage, so data cannot outlive them except
            # through the (labelled) store. The label is kept while the user
            # keeps using the release; each call slides the expiry forward.
            key = implicit_frame_key(
                call.principal.tenant, call.pseudonym, call.release.app_id, call.release.release_id
            )
            ttl = timedelta(seconds=self._settings.ifc.implicit_frame_ttl)
            stored = await self._frames.get(key)
            frame = Frame(
                key=key,
                tenant=call.principal.tenant,
                session_hash=None,
                app_id=call.release.app_id,
                release_id=call.release.release_id,
                label=BOTTOM if stored is None else stored.label,
                explicit=False,
                expires_at=call.now + ttl,
            )
            if stored is not None and stored.expires_at - call.now < ttl / 2:
                await self._frames.raise_label(frame, BOTTOM, frame.expires_at)
            return frame
        explicit = await self._frames.get(token_digest(token))
        if explicit is None or not explicit.explicit or explicit.expires_at <= call.now:
            raise self._frame_denied(call, IfcReason.FRAME_UNKNOWN, "ifc_frame_unknown")
        return self._bind_frame(call, explicit)

    def _bind_frame(self, call: _Call, frame: Frame) -> Frame:
        """An explicit frame is only valid for its own session and release."""
        if frame.session_hash != call.session.id_hash:
            raise self._frame_denied(call, IfcReason.FRAME_FOREIGN_SESSION, "ifc_frame_replay")
        if (frame.tenant, frame.app_id, frame.release_id) != (
            call.release.tenant,
            call.release.app_id,
            call.release.release_id,
        ):
            raise self._frame_denied(call, IfcReason.FRAME_FOREIGN_RELEASE, "ifc_frame_cross_app")
        return frame

    async def _raise(self, call: _Call, label: Label) -> None:
        """Join ``label`` into the frame (labels only rise)."""
        frame = call.frame
        if frame is None:  # pragma: no cover - every handler runs with a frame
            raise RpcError.gateway(ErrorCode.INTERNAL, "call without frame")
        if label.readers - frame.label.readers and call.manifest.spec.offline is not None:
            # An entry queued offline keeps only the class of its frame; a later
            # flush cannot restore reader clauses (ADR-0057: a queued row never
            # carries a lower label than the frame that produced it). An app that
            # queues entries therefore never reads group-restricted data.
            raise error_for_reason(ReasonCode.OFFLINE_NOT_ALLOWED)
        expires = (
            frame.expires_at
            if frame.explicit
            else call.now + timedelta(seconds=self._settings.ifc.implicit_frame_ttl)
        )
        call.label = await self._frames.raise_label(frame, label, expires)
        call.frame = replace(frame, label=call.label)

    # ---------------------------------------------------------------- volume
    async def _check_volume(self, call: _Call) -> None:
        verdict = await self._volume.check(
            tenant=call.principal.tenant,
            app_id=call.release.app_id,
            user=call.pseudonym,
            now=call.now,
        )
        if verdict.frozen is not None:
            raise ifc_error(IfcReason.VOLUME_FROZEN.value, ErrorCode.KILLED)
        if verdict.budget_exhausted and call.method in _READ_METHODS:
            raise ifc_error(IfcReason.VOLUME_BUDGET.value, ErrorCode.QUOTA_EXCEEDED)

    async def _account_volume(self, call: _Call) -> None:
        if call.rows <= 0:
            return
        try:
            anomalies = await self._volume.account(
                tenant=call.principal.tenant,
                app_id=call.release.app_id,
                user=call.pseudonym,
                rows=call.rows,
                now=call.now,
            )
            for anomaly in anomalies:
                self._security.emit(
                    "volume_anomaly",
                    tenant=call.principal.tenant,
                    app=call.release.app_id,
                    user=anomaly.subject,
                    rows_today=anomaly.rows_today,
                    baseline=round(anomaly.baseline, 1),
                )
                if await self._volume.freeze(
                    tenant=call.principal.tenant,
                    app_id=call.release.app_id,
                    anomaly=anomaly,
                    now=call.now,
                ):
                    self._security.emit(
                        "app_auto_frozen",
                        tenant=call.principal.tenant,
                        app=call.release.app_id,
                        reason="volume_anomaly",
                    )
        except Exception:  # pragma: no cover - accounting must not fail a served call
            _LOG.exception("volume accounting failed")

    # ---------------------------------------------------------------- record
    async def _record(self, call: _Call, error: RpcError | None, started: float) -> None:
        if self._usage is not None:
            # Every call against a resolved, visible release counts as use of
            # the app (inactivity lifecycle, aggregated usage report).
            self._usage.record(
                tenant=call.principal.tenant, app_id=call.release.app_id, pseudonym=call.pseudonym
            )
        decision = "allow" if error is None else "deny"
        reason = ReasonCode.OK.value
        reasons: tuple[str, ...] = (ReasonCode.OK.value,)
        if error is not None and error.code is ErrorCode.DOWNSTREAM_DENIED:
            # The gateway allowed the call; the source refused the person (M2).
            # Recording "allow" plus the downstream outcome shows who refused.
            decision = "allow"
            reasons = (ReasonCode.OK.value, ErrorCode.DOWNSTREAM_DENIED.value)
            call.details["downstream_denied"] = 1
            error = None
        if error is not None:
            reasons = error.reason_codes
            reason = reasons[0]
            self._security.observe_deny(
                tenant=call.principal.tenant,
                user=call.pseudonym,
                app=call.release.app_id,
                reason=reason,
            )
            if any(r.startswith("ifc_") or r.startswith("volume_") for r in reasons):
                self._security.emit(
                    "ifc_denied",
                    tenant=call.principal.tenant,
                    user=call.pseudonym,
                    app=call.release.app_id,
                    method=call.method,
                    reasons=list(reasons),
                    decision_id=call.decision_id,
                )
        reasons = reasons + tuple(n for n in call.notes if n not in reasons)
        obligations = tuple(str(o) for o in call.decision.obligations) if call.decision else ()
        detail = call.detail or any(
            o.kind is ObligationKind.LOG_DETAIL
            for o in (call.decision.obligations if call.decision else ())
        )
        scope = None if call.scope is None else format_scope(call.scope)
        self._log.record(
            AccessRecord(
                tenant=call.principal.tenant,
                user=call.pseudonym,
                app=call.release.app_id,
                release=call.release.release_id,
                method=call.method,
                scope=scope,
                decision=decision,
                reason_code=reason,
                result_size=call.result_size,
                latency_ms=int((time.monotonic() - started) * 1000),
                arg_hash=self._log.argument_hash(call.arguments) if call.arguments else None,
                detail=detail,
                obligations=obligations,
            )
        )
        details = dict(call.details)
        if call.rows:
            details["rows"] = call.rows
        try:
            await self._decisions.append(
                DecisionRecord(
                    id=call.decision_id,
                    at=call.now,
                    tenant=call.principal.tenant,
                    user=call.pseudonym,
                    app_id=call.release.app_id,
                    release_id=call.release.release_id,
                    method=call.method,
                    scope=scope,
                    decision=decision,
                    reason_codes=reasons,
                    label=call.label.describe(),
                    channel=call.channel,
                    request_id=current_request_id() or None,
                    obligations=obligations,
                    details=details,
                )
            )
        except Exception:
            # The decision log is forensics; the access log above already has
            # the decision. A database hiccup must not turn into a 500.
            _LOG.warning("decision log write failed")

    # ----------------------------------------------------------------- audit
    def _audit_target(
        self, call: _Call, method: str, params: Mapping[str, Any]
    ) -> AuditTarget | None:
        """What ``method`` writes, sends or deletes, read from the envelope before it runs.

        Pure lookups: the handler still validates everything. A call that names
        nothing known gets no target (and is refused by the handler).
        """
        if method == "data.call":
            return self._connection_target(call, params)
        if method in {"egress.send", "flow.submit"}:
            channel = "flow" if method == "flow.submit" else params.get("channel")
            catalog = safe_catalog_id(f"egress.{channel}") if isinstance(channel, str) else None
            if catalog is None:
                return None
            target = object_ref("egress_target", params.get("target"))
            return AuditTarget(catalog, "send", "send", self._audit_client, target)
        if method == "task.complete":
            # Deciding a Flow step or sending its form is a write as the person
            # in Flow (security review 2026-12-30, L3). The task id is added
            # once the frame's task is known (``_task_complete``).
            return _flow_task_target(self._audit_client, params.get("task_id"))
        effect = _STORE_EFFECTS.get(method)
        if effect is None:
            return None
        table = object_ref("app_table", params.get("table"))
        operation = method.removeprefix("store.")
        return AuditTarget("studio.store", operation, effect, self._audit_client, table)

    def _connection_target(self, call: _Call, params: Mapping[str, Any]) -> AuditTarget | None:
        name, tool_name = params.get("connector"), params.get("tool")
        if not isinstance(name, str) or not isinstance(tool_name, str):
            return None
        connector = call.bundle.connector(name)
        if connector is None:
            return None
        tool = next((t for t in connector.tools if t.name == tool_name), None)
        if tool is None:
            return None
        action = connector.write_actions.get(tool_name)
        effect: Effect = action.effect if action is not None else tool.max_access.value
        origin = parse_origin(connector.origin)
        catalog = (
            (safe_catalog_id(origin[1]) if origin is not None else None)
            or safe_catalog_id(connector.id.lower())
            or "studio.connector"
        )
        exchange = connector.token_exchange
        azp = (
            exchange.client_id
            if connector.auth_mode is AuthMode.TOKEN_EXCHANGE and exchange is not None
            else self._audit_client
        )
        data_class = tool.data_class if tool.data_class in _DATA_CLASSES else None
        return AuditTarget(catalog, safe_operation(tool_name), effect, azp, None, data_class)

    async def _audit_route_refusal(
        self,
        call: _Call,
        model: LlmModelConfig,
        routes: PlatformRoutes,
        data_class: DataClass,
        *,
        operation: str = "chat",
    ) -> None:
        """The ``papaia.audit/1`` row of a model call refused for its data class.

        ``object_ref`` names the alias, ``data_class`` is the request class, and
        ``error_code`` is ``class_policy.<catalog class>.<backend class>`` of the
        backend that came closest (``none``: the catalog gives its route no
        usable class). The schema's ``detail`` takes only its fixed keys, so the
        two classes travel in the code. Never content.
        """
        catalog_class, backend_class = _route_classes(model, routes)
        await record_quietly(
            self.audit,
            operation_event(
                target=AuditTarget(
                    "studio.llm",
                    operation,
                    "send",
                    self._audit_client,
                    {"type": "model_alias", "id": model.alias},
                    data_class.value,
                ),
                correlation_id=call.correlation_id,
                sub=call.principal.sub,
                app_id=call.release.app_id,
                result="denied",
                error_code=f"{ReasonCode.CLASS_POLICY.value}.{catalog_class}.{backend_class}",
                now=self._clock(),
            ),
        )

    async def _audit_gateway_refusal(
        self, call: _Call, alias: str, data_class: DataClass, code: str, *, operation: str
    ) -> None:
        """The ``papaia.audit/1`` row of a model call the platform's model gateway refused.

        Same row as a refusal by Studio's own check (``studio.llm``, ``chat``,
        ``read_document`` or ``transcribe``, ``send``, the alias, the request
        class), with the gateway's code as ``error_code``. Never content.
        """
        await record_quietly(
            self.audit,
            operation_event(
                target=AuditTarget(
                    "studio.llm",
                    operation,
                    "send",
                    self._audit_client,
                    {"type": "model_alias", "id": alias},
                    data_class.value,
                ),
                correlation_id=call.correlation_id,
                sub=call.principal.sub,
                app_id=call.release.app_id,
                result="denied",
                error_code=code,
                now=self._clock(),
            ),
        )

    async def _audit_row(self, call: _Call, error: RpcError | None) -> None:
        """One ``papaia.audit/1`` row per write, send, delete and refused connection call."""
        target = call.audit
        if target is None:
            return
        if error is None:
            if target.effect == "read":
                return  # allowed reads are not audited per call (works-council rule)
            result: Result = "allowed"
        elif error.code is ErrorCode.CONFIRMATION_REQUIRED and call.confirm is None:
            return  # the dialog round: nothing was attempted yet
        else:
            result = "error" if error.code in _AUDIT_ERROR_CODES else "denied"
        await record_quietly(
            self.audit,
            operation_event(
                target=target,
                correlation_id=call.correlation_id,
                sub=call.principal.sub,
                app_id=call.release.app_id,
                result=result,
                error_code=None if error is None else (error.module_code or error.code.value),
                now=self._clock(),
            ),
        )

    # ------------------------------------------------------------ decisions
    def _parse(self, model: type[BaseModel], params: dict[str, Any]) -> Any:
        try:
            return model.model_validate(params)
        except ValidationError as exc:
            raise RpcError.gateway(ErrorCode.INVALID_PARAMS, "parameters rejected") from exc

    async def _decide(
        self,
        call: _Call,
        scope: Scope,
        *,
        arguments: Mapping[str, Any] | None = None,
        data_class: DataClass | None = None,
        schema_drift: bool = False,
        catalog: CatalogView | None = None,
        consume_rate: bool = True,
        ifc_reason: IfcReason | None = None,
        offline: bool = False,
    ) -> Decision:
        """Evaluate the core policy and the rate limit; raise on denial.

        ``ifc_reason`` names the information-flow rule behind ``data_class``:
        when the core refuses the call for its data class, the denial carries
        that reason as well, so administrators see *why* the class was what it was.
        """
        call.scope = scope
        catalog = catalog if catalog is not None else call.bundle.catalog()
        request = CallRequest(
            scope, dict(arguments or {}), data_class, False, schema_drift, offline=offline
        )

        def run(rate_limited: bool) -> Decision:
            return evaluate(
                call.principal,
                call.context,
                catalog,
                replace(request, rate_limited=rate_limited),
                call.preset,
                now=call.now,
                kill_switches=call.switches,
                session_kind=call.session.kind,
            )

        decision = run(False)
        retry_after: int | None = None
        if decision.allow and consume_rate:
            user_key = f"u:{call.principal.tenant}:{call.pseudonym}:{call.release.app_id}"
            app_key = f"a:{call.principal.tenant}:{call.release.app_id}"
            for key, spec in (
                (user_key, self._settings.user_bucket),
                (app_key, self._settings.app_bucket),
            ):
                taken = await self._limiter.take(key, spec)
                if not taken.allowed:
                    retry_after = taken.retry_after
                    decision = run(True)
                    break
        call.decision = decision
        if not decision.allow:
            error = error_for_reason(decision.reason_code, retry_after=retry_after)
            if decision.reason_code is ReasonCode.KILLED and scope.kind in _CONNECTION_SCOPES:
                # App-wide switches were refused before; this one stops the
                # connection only, other connections and app tables keep working.
                error.module_code = CONNECTION_STOPPED
            if ifc_reason is not None and decision.reason_code in {
                ReasonCode.CLASS_POLICY,
                ReasonCode.LLM_ROUTE_UNAVAILABLE,
            }:
                error.extra_reasons = (ifc_reason.value,)
            raise error
        return decision

    async def _require_person_after_model(  # noqa: PLR0913 - the parts of one dialog
        self,
        call: _Call,
        kind: str,
        operation: str,
        target: str | Mapping[str, Any],
        *,
        request: Mapping[str, Any],
        connection: str | Sequence[str],
        content: Mapping[str, Any] | None = None,
        stored: bool = False,
        words: DialogWords | None = None,
        title: str | None = None,
        changed: bool = False,
    ) -> None:
        """Model output is data, never an instruction (PLT-60 (1), L-10).

        Once the frame holds an answer of a language model, the app cannot
        write, send or delete on its own: arguments and targets may come from
        that answer. The effect waits for the person in the shell's dialog
        (ADR-0104): the refusal carries what it would do, taken from the call,
        and a token bound to exactly this ``request``. ``stored`` says that the
        effect sends stored rows, which may hold an answer from another frame.
        ``target`` is a name or the conditions of a filter, ``connection`` a
        name or the recipients; what does not fit is counted, never dropped silently.
        ``words`` are the labels of the content and ``title`` what the stored entry
        calls itself. The token covers the title: another entry behind the same
        id needs another "yes". ``changed``: the stored entry is no longer what this
        person typed, which needs a look without any model too.
        """
        if call.method not in EFFECT_METHODS:  # pragma: no cover - a mistake in this file
            raise RuntimeError(f"{call.method} has no dialog in the shell")
        by_model = call.label.model or stored
        if not by_model and not changed:
            return
        shown = dict(request) if title is None else {**request, "dialog_title": title}
        binding = self._confirm_binding(call, "papaia-studio", operation, shown)
        if call.confirm is not None:
            await self._redeem_confirmation(call, binding)
            call.receipt = {"executed_at": call.now.isoformat(), "id": call.decision_id}
            return
        text, text_more = (_cut(target, 200), 0) if isinstance(target, str) else _conditions(target)
        whom, whom_more = (
            (_cut(connection, 128), 0) if isinstance(connection, str) else _listed(connection, 128)
        )
        if call.channel != "shell":
            raise model_effect_error(kind, operation, text) if by_model else entry_changed_error()
        details, more = _shown_content(content or {}, words or DialogWords())
        dialog = {
            "connection": readable(whom) or operation,
            "connection_more": whom_more,
            "function": operation[:120],
            "object": readable(text) or None,
            "object_more": text_more,
            "object_title": title,
            "class": "final" if kind == "delete" else "affects_others",
            "affects": [],
            "details": details,
            "details_more": more,
            "token": self._confirmations.issue(binding),
            "expires_in": CONFIRM_TTL,
        }
        if by_model:
            raise model_effect_error(kind, operation, text, dialog)
        raise entry_changed_error(
            {"kind": kind, "operation": operation, "target": text[:256], **dialog}
        )

    async def _entry_title(self, call: _Call, table: StoreTable | None, row_id: str) -> str | None:
        """What a stored entry calls itself, read as this person (never from the call).

        Only the shell shows it, the app never gets it, so the frame's label
        stays. Whoever may not read the entry, or none of its text columns,
        sees the id alone.
        """
        if not call.label.model or self._store is None or table is None:
            return None
        try:
            access = call.table_access(table, TableOperation.READ)
        except RpcError:
            return None
        store, table = await self._store_ready(call, table)
        try:
            found = await store.query(
                tenant=call.principal.tenant,
                app_id=call.release.app_id,
                table=table,
                where={"id": row_id},
                order_by=None,
                limit=1,
                page_token=None,
                access=access,
            )
        except StoreParamError:
            return None
        return entry_title(table, found.rows[0], call.clearance) if found.rows else None

    @staticmethod
    def _words(
        call: _Call,
        table: StoreTable | None,
        columns: Mapping[str, str] | None = None,
        kinds: Mapping[str, Kind] | None = None,
    ) -> DialogWords:
        """The labels of ``columns``: name in the dialog -> column."""
        return DialogWords(columns or {}, kinds or {}, table, call.release.labels)

    @staticmethod
    def _table_label(call: _Call, name: str) -> str:
        return plain(call.release.labels.table(name)) or name

    @staticmethod
    def _new_entry_title(call: _Call, name: str) -> str | None:
        """What stands for an entry that is not stored yet: its table, with the name beside it."""
        label = plain(call.release.labels.table(name), TITLE_LIMIT - len(name) - 3)
        return f"{label} ({name})" if label else None

    async def _entries(
        self, call: _Call, table: StoreTable | None, where: Mapping[str, Any]
    ) -> tuple[str | Mapping[str, Any], str | None]:
        """What an update or a delete reaches: one entry with its title, or the conditions."""
        if set(where) == {"id"} and isinstance(where["id"], str):
            return where["id"], await self._entry_title(call, table, where["id"])
        # By the names of the columns: a label could imitate another condition.
        return where, None

    async def _redeem_confirmation(self, call: _Call, binding: ConfirmBinding) -> str:
        """Accept the shell's token once for exactly this call; returns its kind."""
        try:
            return (await self._confirmations.redeem(call.confirm or "", binding)).kind
        except ConfirmationError as exc:
            self._security.emit(
                "write_confirmation_refused",
                tenant=call.principal.tenant,
                user=call.pseudonym,
                app=call.release.app_id,
                reason=str(exc),
            )
            raise reason_error(
                "confirmation_invalid", ErrorCode.CONFIRMATION_REQUIRED, str(exc)
            ) from exc

    def _require_argument_flow(self, call: _Call, destination: Label, *, sends_data: bool) -> None:
        """Refuse when the frame's data would reach a less protected source (RT-4, SR-01).

        The destination label is the source's class plus its required groups:
        everyone who can read the source could see what the app sends there.
        """
        if sends_data and not call.label.flows_to(destination):
            raise ifc_error(IfcReason.TOOL_ARGUMENT_LABEL.value)

    def _require_clearance(self, call: _Call, label: Label) -> None:
        """Refuse before fetching when the whole source is above the user's clearance."""
        reason = label.check_reader(call.clearance, call.principal.groups)
        if reason is not None:
            raise ifc_error(reason.value, ErrorCode.USER_FORBIDDEN)

    @staticmethod
    def _require_readable_write(call: _Call, label: Label) -> None:
        """Refuse a write whose row its own writer could not read back (ADR-0104).

        A row takes the label of the writing frame. A frame can rise above the
        person's clearance (a model or a voice route, a photo), and such a row
        would be saved and then withheld from the very person who just saw
        "saved". Nothing is stored and the label is neither leaked nor lowered:
        the refusal names no class, only that the person's clearance is too low.
        """
        if label.check_reader(call.clearance, call.principal.groups) is not None:
            raise ifc_error(IfcReason.STORE_ABOVE_CLEARANCE.value)

    # ------------------------------------------------------------ data.call
    def _check_platform_connection(self, call: _Call, connector: Any) -> None:
        """A connection from the platform catalog reads only with the exchanged token (STU-02).

        The core's servers decide on the person's token from the core realm,
        one audience each. A minted gateway token or the passed-through
        session token would let the source see someone other than the person
        or a token meant for Studio, so such a connector is refused here as
        well as in the control plane.
        """
        exchange = connector.token_exchange
        problem = platform_auth_problem(
            connector.origin,
            connector.auth_mode.value,
            exchange.kind if exchange is not None else None,
        )
        if problem is None:
            return
        self._security.emit(
            "platform_connection_auth_refused",
            tenant=call.principal.tenant,
            app=call.release.app_id,
            connector=connector.id,
        )
        raise RpcError.gateway(
            ErrorCode.UNAVAILABLE, "platform connection needs the token exchange of the core realm"
        )

    def _person_token(self, session: Session, principal: Principal, *, app: str | None) -> str:
        """The session's IdP access token, only when it names the acting person.

        Every person-bound read starts from this token. A session whose token
        names someone else (or no one readable) never reaches a source or the
        token endpoint: no side path to another person's rights (STU-04).
        """
        token = session.tokens(self._sealed).access_token
        if subject_in_token(token, self._settings.subject_claim) == principal.sub:
            return token
        self._exchange_cache.forget_session(session.id_hash)
        self._security.emit("person_token_mismatch", tenant=principal.tenant, app=app)
        raise RpcError(
            ErrorCode.SESSION_EXPIRED,
            f"gateway.{ErrorCode.SESSION_EXPIRED.value}",
            detail="person_token_mismatch",
            extra_reasons=("person_token_mismatch",),
        )

    async def _connector_headers(
        self, call: _Call, scope: Scope, auth_mode: AuthMode, connector: Any
    ) -> dict[str, str]:
        self._check_platform_connection(call, connector)
        if auth_mode is AuthMode.GATEWAY_STS:
            token = self._tokens.mint_downstream(
                call.principal,
                audience=connector.token_audience,
                app_id=call.release.app_id,
                release_id=call.release.release_id,
                scopes=[scope],
            )
            return {
                "Authorization": f"Bearer {token}",
                REQUEST_ID_HEADER: current_request_id(),
                **correlation_headers(call.correlation_id),
            }
        if auth_mode is AuthMode.TOKEN_EXCHANGE:
            if connector.token_exchange is None:
                raise RpcError.gateway(ErrorCode.UNAVAILABLE, "token exchange not configured")
            token = await self._exchange(
                call,
                f"connector:{connector.id}",
                connector.token_exchange,
                self._person_token(call.session, call.principal, app=call.release.app_id),
            )
        elif auth_mode is AuthMode.LEGACY_PASSTHROUGH:
            # Allowed only below class ``personal`` (enforced by the core policy).
            token = self._person_token(call.session, call.principal, app=call.release.app_id)
        else:
            raise RpcError.gateway(
                ErrorCode.UNAVAILABLE, "connector auth mode not usable for tools"
            )
        headers = {
            "Authorization": f"Bearer {token}",
            REQUEST_ID_HEADER: current_request_id(),
            **correlation_headers(call.correlation_id),
        }
        if connector.context_assertion == "send":
            headers[CONTEXT_HEADER] = self._context_assertion(
                call, scope, token, fallback_audience=connector.token_audience
            )
        return headers

    def _check_assertion_audience(self, call: _Call, audience: str) -> None:
        """Refuse a context assertion whose audience a gateway-STS connector accepts (RT-05).

        The assertion is signed with the gateway's STS key and names the person
        as ``sub``; its ``aud`` is copied from the bearer token, which the
        gateway does not verify. A connector that accepts gateway STS tokens
        for the same audience and does not check ``typ`` would take the header
        as a 60-second bearer token. Refusing the call keeps that collision
        from ever producing such a header; the operator fixes the audiences.
        """
        sts_audiences = {
            c.token_audience
            for c in call.bundle.connectors
            if c.auth_mode is AuthMode.GATEWAY_STS and c.state == "active"
        }
        if audience in sts_audiences:
            self._security.emit(
                "context_assertion_audience_refused",
                tenant=call.principal.tenant,
                app=call.release.app_id,
            )
            raise RpcError.gateway(
                ErrorCode.UNAVAILABLE, "context assertion audience collides with a connector"
            )

    async def _exchange(self, call: _Call, cache_key: str, config: Any, subject_token: str) -> str:
        """The person's token exchanged for ``config``'s audience (allowlist first)."""
        return await self._exchange_token(
            call.session.id_hash,
            cache_key,
            config,
            subject_token,
            person=call.principal.sub,
            tenant=call.principal.tenant,
            app=call.release.app_id,
        )

    def person_token(self, session: Session) -> str:
        """The session's IdP token, only when it names the session's person (STU-04)."""
        principal = session.identity.principal(session.created_at)
        return self._person_token(session, principal, app=None)

    async def exchange_for_session(self, session: Session, cache_key: str, config: Any) -> str:
        """Exchange the session's IdP token outside an app call (knowledge hints, KM-5)."""
        if config is None:
            raise RpcError.gateway(ErrorCode.UNAVAILABLE, "token exchange not configured")
        principal = session.identity.principal(session.created_at)
        return await self._exchange_token(
            session.id_hash,
            cache_key,
            config,
            self._person_token(session, principal, app=None),
            person=principal.sub,
            tenant=principal.tenant,
            app=None,
        )

    async def _exchange_token(  # noqa: PLR0913 - cache key parts and event fields
        self,
        session_hash: bytes,
        cache_key: str,
        config: Any,
        subject_token: str,
        *,
        person: str,
        tenant: str,
        app: str | None,
    ) -> str:
        exchanger = exchanger_for(
            self._http,
            config,
            self._secrets,
            allowlist=self._token_endpoints,
            clients=self._exchange_cache.clients,
        )
        try:
            return await self._exchange_cache.get(
                session_hash, cache_key, subject_token, exchanger, person=person
            )
        except (IdentityRevokedError, SubjectTokenExpiredError) as exc:
            # The issuer no longer accepts the session (PLT-17-A2, PLT-29): the
            # shell asks the person to sign in again; nothing reaches the source.
            self._exchange_cache.forget_session(session_hash)
            revoked = isinstance(exc, IdentityRevokedError)
            reason = "identity_revoked" if revoked else "session_expired"
            self._security.emit(reason, tenant=tenant, app=app)
            # The shell's catalogue has the session message; the reason code tells why.
            raise RpcError(
                ErrorCode.SESSION_EXPIRED,
                f"gateway.{ErrorCode.SESSION_EXPIRED.value}",
                detail=reason,
                extra_reasons=(reason,),
            ) from None
        except TokenEndpointRefusedError as exc:
            self._security.emit(
                "token_endpoint_refused",
                tenant=tenant,
                app=app,
                endpoint=_origin(config.token_endpoint),
            )
            raise RpcError.gateway(ErrorCode.UNAVAILABLE, str(exc), retry_after=30) from exc

    def _context_assertion(
        self, call: _Call, scope: Scope, bearer: str, *, fallback_audience: str
    ) -> str:
        """The signed app context for one tool call (S1, ADR-0034).

        ``sub`` and ``aud`` are those of the bearer token as the source will
        read them; the gateway never verifies a token it did not issue, it
        only reads the claims so that the verifier's subject comparison holds.
        Opaque tokens fall back to the person's subject and the connector's audience.
        """
        subject, audience = call.principal.sub, fallback_audience
        try:
            claims = jwt.decode(bearer, options={"verify_signature": False})
        except jwt.InvalidTokenError:
            claims = {}
        if isinstance(claims.get("sub"), str) and claims["sub"]:
            subject = claims["sub"]
        aud = claims.get("aud")
        if isinstance(aud, str) and aud:
            audience = aud
        elif isinstance(aud, list) and len(aud) == 1 and isinstance(aud[0], str):
            audience = aud[0]
        self._check_assertion_audience(call, audience)
        return self._tokens.mint_context_assertion(
            subject=subject,
            audience=audience,
            tenant=call.principal.tenant,
            app_id=call.release.app_id,
            release_id=call.release.release_id,
            scope=scope,
            bearer_token=bearer,
        )

    def _check_outbound(self, call: _Call, url: str) -> None:
        """``PAPAIA_STUDIO_OUTBOUND_ALLOW_HOSTS`` before any connection (B-4EYES)."""
        try:
            self._outbound.check_url(url)
        except OutboundRefusedError as exc:
            self._refused_outbound(call, url)
            raise RpcError.gateway(ErrorCode.UNAVAILABLE, str(exc), retry_after=30) from exc

    def _refused_outbound(self, call: _Call, url: str | None) -> None:
        self._security.emit(
            "outbound_host_refused",
            tenant=call.principal.tenant,
            app=call.release.app_id,
            host=_origin(url) if url else None,
        )

    async def _data_call(self, call: _Call, raw: dict[str, Any]) -> Any:  # noqa: PLR0912, PLR0915
        params: _DataCall = self._parse(_DataCall, raw)
        call.arguments = params.args
        connector = call.bundle.connector(params.connector)
        catalog = call.bundle.catalog()
        access = Access.READ
        tool = None
        if connector is not None:
            tool = next((t for t in connector.tools if t.name == params.tool), None)
            if tool is not None:
                access = tool.max_access
        try:
            scope = Scope.tool(params.connector, params.tool, access)
        except ScopeError as exc:
            raise error_for_reason(ReasonCode.UNDECLARED) from exc
        pin = call.release.tool_pins.get(f"{params.connector}/{params.tool}")
        decision = await self._decide(
            call, scope, arguments=params.args, schema_drift=pin is None, catalog=catalog
        )
        if connector is None or tool is None:  # pragma: no cover - policy denies unknown tools
            raise error_for_reason(ReasonCode.USER_FORBIDDEN)
        tool_class = parse_data_class(tool.data_class)
        # Arguments are a sink (RT-4): they carry whatever the frame has seen
        # to the connector. Write and delete tools are checked always (calling
        # them at all is a signal), read tools whenever the app sends arguments.
        self._require_argument_flow(
            call,
            Label.of_source(tool_class, tool.required_groups),
            sends_data=bool(params.args) or access is not Access.READ,
        )
        action = connector.write_actions.get(params.tool)
        writes = access.is_mutating or action is not None
        if action is not None and _ACCESS_ORDER.index(action.access) > _ACCESS_ORDER.index(access):
            # The catalog says the function writes (or deletes), but the
            # administration pinned it for less: not released for apps (STU-03-A5).
            raise reason_error("write_not_enabled", ErrorCode.USER_FORBIDDEN)
        field_classes = {k: parse_data_class(v) for k, v in tool.field_classes.items()}
        self._require_clearance(call, source_gate(tool_class, field_classes, tool.required_groups))
        undo_call = False
        halt_effect = HaltEffect.DELETE if access is Access.DELETE else HaltEffect.WRITE
        if writes:
            # No confirmation dialog for a write the platform halt would refuse anyway.
            self._require_no_halt(call, halt_effect)
        if writes or decision.obligation(ObligationKind.CONFIRM_DESTRUCTIVE) is not None:
            # Nothing is sent before the shell's own dialog was confirmed (S-04 no. 3).
            undo_call = await self._confirmed_write(call, connector.id, params, action, access)
        # From here on the connector's answer, including whether it fails,
        # depends on the source's data: the frame takes the label first (RT-9).
        await self._raise(
            call,
            Label.of_source(
                result_bound(tool_class, field_classes, call.clearance), tool.required_groups
            ),
        )
        max_rows_ob = decision.obligation(ObligationKind.MAX_ROWS)
        self._check_outbound(call, connector.url)
        if writes:
            # Last look before the effect starts: a write or delete tool is
            # refused as soon as the halt file is there (OPS-20-A3, 10 s).
            self._require_no_halt(call, halt_effect)
        try:
            headers = await self._connector_headers(call, scope, connector.auth_mode, connector)
            result = await self._mcp.call(
                url=connector.url,
                headers=headers,
                timeout_seconds=connector.timeout_seconds or self._settings.connector_timeout,
                tool=params.tool,
                arguments=params.args,
                pinned_hash=pin,
                max_rows=int(max_rows_ob.value) if max_rows_ob and max_rows_ob.value else None,
                meta=mcp_meta(call.correlation_id),
                origin=connector.origin,
            )
        except SchemaDriftError as exc:
            self._security.emit(
                "schema_drift",
                tenant=call.principal.tenant,
                app=call.release.app_id,
                connector=params.connector,
                tool=params.tool,
            )
            await self._control_plane.report_drift(
                DriftReport(
                    tenant=call.principal.tenant,
                    connector=params.connector,
                    tool=params.tool,
                    pinned_hash=pin or "",
                    observed_hash=exc.observed_hash,
                    observed_definition=exc.observed_definition,
                )
            )
            await self._decide(
                call,
                scope,
                arguments=params.args,
                schema_drift=True,
                catalog=catalog,
                consume_rate=False,
            )
            raise AssertionError("schema drift must deny") from exc  # pragma: no cover
        except RowLimitError as exc:
            raise error_for_reason(ReasonCode.CONSTRAINT) from exc
        except DownstreamDeniedError as exc:
            if writes:
                # The source refused the person: "Dafür fehlt Ihnen das Recht in
                # <Anbindung>" (STU-03-A2), with the source's own refusal.
                error = reason_error("write_no_right", ErrorCode.DOWNSTREAM_DENIED, str(exc))
                error.module_code = "STUDIO-RIGHT-001"
                raise error from exc
            raise RpcError.gateway(ErrorCode.DOWNSTREAM_DENIED, str(exc)) from exc
        except (McpError, TokenExchangeError, SecretResolutionError) as exc:
            raise RpcError.gateway(ErrorCode.UNAVAILABLE, str(exc), retry_after=5) from exc
        if writes:
            call.receipt = self._write_receipt(call, connector, params, action, undo_call=undo_call)
        payload = result.payload
        rules = connector.document_classification
        if rules is not None and rules.applies_to(params.tool):
            payload = await self._classify_documents(call, rules, payload, tool_class, tool)
        masked = mask_structured(
            payload,
            field_classes=field_classes,
            default=tool_class,
            clearance=call.clearance,
        )
        if masked.masked:
            call.notes.append(IfcReason.FIELDS_MASKED.value)
            call.details["masked"] = masked.masked
        await self._raise(call, Label.of_source(masked.label_class, tool.required_groups))
        call.result_size = result.size
        call.rows = _count_rows(masked.value)
        return masked.value

    def _confirm_binding(
        self, call: _Call, connector: str, tool: str, args: Mapping[str, Any]
    ) -> ConfirmBinding:
        return ConfirmBinding(
            session_hash=call.session.id_hash.hex(),
            frame="" if call.frame is None else call.frame.key.hex(),
            app_id=call.release.app_id,
            release_id=call.release.release_id,
            request=request_hash(connector, tool, args),
        )

    async def _confirmed_write(
        self,
        call: _Call,
        connector: str,
        params: _DataCall,
        action: WriteAction | None,
        access: Access,
    ) -> bool:
        """Redeem the shell's token, or ask the shell for its dialog; ``True`` for an undo.

        Without a token the call ends with ``confirmation_required`` and the
        dialog's content; nothing reaches the source. Only the shell channel
        has a dialog: other channels never write into connections.
        """
        binding = self._confirm_binding(call, connector, params.tool, params.args)
        if call.confirm is not None:
            return await self._redeem_confirmation(call, binding) == "undo"
        error = RpcError.gateway(ErrorCode.CONFIRMATION_REQUIRED, "write needs confirmation")
        if call.label.model:
            # The frame holds a model answer (PLT-60 (1), ADR-0082): the
            # arguments may come from it. The dialog shows the call's real
            # target; the reason says why the write waits.
            error.extra_reasons = (MODEL_OUTPUT_EFFECT,)
            error.module_code = MODEL_OUTPUT_MODULE_CODE
        if call.channel != "shell":
            raise error
        language = call.language or call.session.identity.locale
        resource = action.resource if action is not None else None
        target = params.args.get(resource) if resource is not None else None
        # Every argument, not only the object: an amount or an account may stand in any.
        details, more = _shown_content(params.args, DialogWords())
        error.confirmation = {
            "connection": connector,
            "function": action.display_title(language, params.tool)
            if action is not None
            else params.tool,
            "object": None if target is None else _cut(readable(_value_text(target)), 200),
            "class": (action.write_class.value if action is not None else _default_class(access)),
            "affects": list(action.affects) if action is not None else [],
            "details": details,
            "details_more": more,
            "token": self._confirmations.issue(binding),
            "expires_in": CONFIRM_TTL,
        }
        raise error

    def _write_receipt(
        self,
        call: _Call,
        connector: Any,
        params: _DataCall,
        action: WriteAction | None,
        *,
        undo_call: bool,
    ) -> dict[str, Any]:
        """ "Ausgeführt am <Zeit>. Kennung: <id>" and, when reversible, an undo token."""
        receipt: dict[str, Any] = {
            "executed_at": call.now.isoformat(),
            "id": call.decision_id,
        }
        undo = action.undo if action is not None and not undo_call else None
        undo_tool = next((t for t in connector.tools if t.name == undo), None)
        if undo is not None and undo_tool is not None and undo_tool.max_access.is_mutating:
            binding = self._confirm_binding(call, connector.id, undo, params.args)
            receipt["undo"] = {
                "tool": undo,
                "token": self._confirmations.issue(binding, kind="undo"),
                "expires_in": UNDO_TTL,
            }
        return receipt

    async def _classify_documents(
        self, call: _Call, rules: Any, payload: Any, tool_class: DataClass, tool: Any
    ) -> Any:
        """Per-document classes (S4): raise the frame for every item, withhold above clearance."""
        outcome = apply_document_classes(
            rules, payload, tool_class=tool_class, clearance=call.clearance, tool=tool.name
        )
        # The frame takes the class of everything the source returned, also
        # of withheld items: otherwise the withholding itself would tell.
        await self._raise(call, Label.of_source(outcome.label_class, tool.required_groups))
        if outcome.unreadable:
            call.notes.append("doc_class_unreadable")
            if rules.when_unreadable == "refuse":
                raise reason_error(
                    "doc_class_unreadable", ErrorCode.DATA_CLASS, "document classes unreadable"
                )
        else:
            call.notes.append("doc_class_applied")
        if outcome.withheld:
            self._note_withheld(call, outcome.withheld)
        return outcome.payload

    async def _view_person(self, call: _Call, source: Any) -> ViewPerson:
        """What a person-bound data source receives (S5); nothing for ``service``."""
        if source.identity == "user_context":
            # No block means the documented defaults (sub, groups; RT-11).
            config = source.user_context or UserContextConfig()
            claim = config.user_claim
            identity = call.session.identity
            user = {
                "preferred_username": identity.username,
                "sub": call.principal.sub,
                "email": identity.email,
            }.get(claim)
            if not user:
                raise RpcError.gateway(
                    ErrorCode.UNAVAILABLE, f"the sign-in carries no {claim} for this source"
                )
            groups = tuple(sorted(call.principal.groups)) if config.groups else None
            return ViewPerson(user_context=UserContext(user=user, groups=groups))
        if source.identity == "user_token":
            if source.token_exchange is None:
                raise RpcError.gateway(ErrorCode.UNAVAILABLE, "token exchange not configured")
            token = await self._exchange(
                call,
                f"source:{source.id}",
                source.token_exchange,
                self._person_token(call.session, call.principal, app=call.release.app_id),
            )
            return ViewPerson(token=token)
        return ViewPerson()

    # ------------------------------------------------------------ data.view
    async def _data_view(  # noqa: PLR0912, PLR0915 - one branch per source failure class
        self, call: _Call, raw: dict[str, Any]
    ) -> Any:
        params: _DataView = self._parse(_DataView, raw)
        call.arguments = params.params
        try:
            scope = Scope.view(params.view)
        except ScopeError as exc:
            raise error_for_reason(ReasonCode.UNDECLARED) from exc
        decision = await self._decide(call, scope, arguments=params.params)
        view = call.bundle.view(params.view)
        source = call.bundle.data_source(view.source) if view is not None else None
        if view is None or source is None:
            raise RpcError.gateway(ErrorCode.UNAVAILABLE, "view or source not configured")
        view_class = parse_data_class(view.data_class)
        column_classes = {k: parse_data_class(v) for k, v in view.column_classes.items()}
        self._require_clearance(call, source_gate(view_class, column_classes, view.required_groups))
        # Parameters the app chooses reach the data source (for REST sources
        # as a query string to another system): a sink like tool arguments.
        self._require_argument_flow(
            call,
            Label.of_source(view_class, view.required_groups),
            sends_data=bool(params.params),
        )
        await self._raise(
            call,
            Label.of_source(
                result_bound(view_class, column_classes, call.clearance), view.required_groups
            ),
        )
        bound: dict[str, Any] = {}
        for permission in call.manifest.permissions_of(ViewPermission):
            if permission.view != params.view:
                continue
            for name, binding in permission.params.items():
                bound[name] = (
                    call.principal.attributes.get(binding.from_claim)
                    if binding.from_claim is not None
                    else binding.value
                )
        k_obligation = decision.obligation(ObligationKind.AGGREGATE_MIN_K)
        k_min: int | None = int(k_obligation.value) if k_obligation and k_obligation.value else None
        if view.aggregating:
            k_min = max(
                k_min or 0, view.k_min or 0, call.preset.k_min, self._settings.min_group_size
            )
        try:
            values = validate_view_params(view, params.params, bound)
        except ViewParamError as exc:
            raise RpcError.gateway(ErrorCode.INVALID_PARAMS, str(exc)) from exc
        person = await self._view_person(call, source)
        try:
            result = await self._views.execute(view, source, values, k_min=k_min, person=person)
        except ViewQueryRejectedError as exc:
            self._security.emit(
                "view_query_rejected",
                tenant=call.principal.tenant,
                view=view.name,
                construct=exc.construct,
            )
            raise reason_error(
                "view_query_rejected", ErrorCode.UNAVAILABLE, "view query rejected"
            ) from exc
        except ViewRlsBypassError as exc:
            self._security.emit(
                "view_source_bypasses_rls", tenant=call.principal.tenant, source=source.id
            )
            raise RpcError.gateway(ErrorCode.UNAVAILABLE, str(exc), retry_after=30) from exc
        except ViewDeniedError as exc:
            raise RpcError.gateway(ErrorCode.DOWNSTREAM_DENIED, str(exc)) from exc
        except ViewOutboundRefusedError as exc:
            self._refused_outbound(call, source.base_url)
            raise RpcError.gateway(ErrorCode.UNAVAILABLE, str(exc), retry_after=30) from exc
        except (ViewError, SecretResolutionError) as exc:
            raise RpcError.gateway(ErrorCode.UNAVAILABLE, str(exc), retry_after=5) from exc
        columns, rows, masked, label_class = mask_rows(
            result.columns,
            result.rows,
            field_classes=column_classes,
            default=view_class,
            clearance=call.clearance,
        )
        await self._raise(call, Label.of_source(label_class, view.required_groups))
        payload: dict[str, Any] = {"columns": columns, "rows": rows, "truncated": result.truncated}
        meta: dict[str, Any] = {}
        if result.as_of is not None:
            # Freshness of file-backed views (C3): the app shows "data as of".
            meta["as_of"] = result.as_of.isoformat()
            if view.stale_after_hours is not None:
                meta["stale_after_hours"] = view.stale_after_hours
        if k_min is not None:
            # Said for every such view, whether or not a group was left out:
            # the answer must not tell that a small group exists.
            meta["small_groups_hidden"] = True
        if meta:
            payload["meta"] = meta
        if masked:
            call.notes.append(IfcReason.FIELDS_MASKED.value)
            call.details["masked"] = masked
            payload["masked_columns"] = masked
        call.result_size = len(rows)
        call.rows = len(rows)
        return payload

    # ------------------------------------------------------------- llm.chat
    # ------------------------------------------------------------ data.metric
    async def _take_rate(self, call: _Call) -> None:
        """The per-user and per-app buckets of the release (no policy scope involved)."""
        user_key = f"u:{call.principal.tenant}:{call.pseudonym}:{call.release.app_id}"
        app_key = f"a:{call.principal.tenant}:{call.release.app_id}"
        for key, spec in (
            (user_key, self._settings.user_bucket),
            (app_key, self._settings.app_bucket),
        ):
            taken = await self._limiter.take(key, spec)
            if not taken.allowed:
                raise RpcError.gateway(ErrorCode.RATE_LIMITED, retry_after=taken.retry_after)

    async def _data_metric(self, call: _Call, raw: dict[str, Any]) -> Any:
        """One Data metric version as the viewing person (S-16, STU-17, STU-18).

        Only a selection the release's screens bind is read; Data decides the
        rows with the viewer's exchanged token. The answer is not kept; the
        frame takes its data class, so export and egress follow it.
        """
        request: DataMetricRequest = self._parse(DataMetricRequest, raw)
        call.arguments = {"metric": request.metric.id, "version": request.metric.version}
        if request.key() not in {b.key() for b in call.release.data_metrics}:
            raise reason_error("data_metric_unbound", ErrorCode.UNDECLARED)
        # Before the token exchange: a range without two values is no query at all.
        query = request.body()
        data = self.data
        if data is None:
            raise unavailable()
        await self._take_rate(call)
        try:
            bearer = await self._exchange(
                call,
                "data:metric",
                data.exchange,
                call.session.tokens(self._sealed).access_token,
            )
        except RpcError as exc:
            if exc.code is ErrorCode.SESSION_EXPIRED:
                raise
            raise unavailable() from exc
        except TokenExchangeError as exc:
            _LOG.info("token exchange for a data metric failed: %s", type(exc).__name__)
            raise unavailable() from exc
        try:
            response = await self._http.post(
                data.query_url(request),
                json=query,
                headers=data.headers(bearer),
                timeout=self._settings.connector_timeout,
                follow_redirects=False,
            )
        except httpx.HTTPError as exc:
            _LOG.info("data not reachable for a metric: %s", type(exc).__name__)
            raise unavailable() from exc
        if response.status_code != 200:  # noqa: PLR2004
            if response.status_code >= 500 or response.status_code == 401:  # noqa: PLR2004
                _LOG.info("data answered a metric query with %s", response.status_code)
            raise refusal_for_status(response.status_code)
        owner = (
            call.principal.sub in call.release.owners
            or call.principal.sub == call.release.author.sub
        )
        read = read_answer(answer_of(response), request, owner=owner, exportable=data.exportable)
        if read is None:
            _LOG.info("data answered a metric query outside the contract")
            raise unavailable()
        result, data_class = read
        await self._raise(call, Label(data_class))
        call.rows = len(result["rows"])
        call.result_size = len(response.content)
        return result

    async def _llm_chat(self, call: _Call, raw: dict[str, Any]) -> Any:
        params: _LlmChat = self._parse(_LlmChat, raw)
        data_class, backend = await self._model_backend(call, params.model)
        # The class sent to the model gateway is the frame label computed
        # above, never a value of the app (the parameters have no such field).
        result = await self._ask_model(
            call,
            backend,
            alias=params.model,
            data_class=data_class,
            operation="chat",
            send=lambda: self._llm.chat(
                backend,
                alias=params.model,
                data_class=data_class,
                system_prompts=call.release.system_prompts,
                messages=[m.model_dump() for m in params.messages],
                opts=params.opts.model_dump(exclude_none=True) if params.opts else {},
                # Decided in the reviewed manifest, never by the call of the app.
                company_memory=any(
                    params.model in p.models and p.company_memory
                    for p in call.manifest.permissions_of(LlmPermission)
                ),
            ),
        )
        # Model output is data (PLT-60): the frame remembers that it holds an
        # answer, so no write, send or delete follows from it without the
        # person; and no address outside the installation reaches the app.
        await self._raise(call, MODEL_OUTPUT)
        result["message"]["content"] = self._scrub(call, result["message"]["content"])
        return result

    def _scrub(self, call: _Call, text: str) -> str:
        """Model output without addresses outside the installation (PLT-60 (3))."""
        content, removed = scrub_addresses(
            text,
            self._settings.own_hosts,
            language=call.session.identity.locale or call.language,
        )
        if removed:
            if MODEL_ADDRESSES_REMOVED not in call.notes:
                call.notes.append(MODEL_ADDRESSES_REMOVED)
            call.details["addresses_removed"] = call.details.get("addresses_removed", 0) + removed
        return content

    async def _model_backend(
        self, call: _Call, alias: str, *, images: bool = False, operation: str = "chat"
    ) -> tuple[DataClass, LlmBackendConfig]:
        """Decide the ``llm:`` scope of ``alias`` for the frame label and choose its backend."""
        with_data = any(
            alias in p.models and p.with_data for p in call.manifest.permissions_of(LlmPermission)
        )
        try:
            scope = Scope.llm(alias, with_data=with_data)
        except ScopeError as exc:
            raise error_for_reason(ReasonCode.UNDECLARED) from exc
        # The frame label is what the app may have put into the prompt. It
        # cannot be lowered by the app (labels only rise), so a model approved
        # for "internal" never receives a prompt from a frame that saw
        # personal data, however the app transformed it.
        data_class = call.label.data_class
        model = call.bundle.llm_model(alias)
        # Each backend is bounded by the class the platform catalog gives its
        # route (fail closed); the core then decides on the bounded backend.
        routes = self._model_routes.current()
        backend = (
            choose_backend(model, data_class, call.preset, routes, images=images)
            if model is not None
            else None
        )
        catalog = call.bundle.catalog({alias: backend} if backend is not None else None, routes)
        try:
            decision = await self._decide(
                call, scope, data_class=data_class, catalog=catalog, ifc_reason=IfcReason.LLM_LABEL
            )
        except RpcError:
            if (
                model is not None
                and routes is not None
                and call.decision is not None
                and call.decision.reason_code is ReasonCode.CLASS_POLICY
            ):
                await self._audit_route_refusal(
                    call, model, routes, data_class, operation=operation
                )
            raise
        if model is None or backend is None:
            raise error_for_reason(ReasonCode.LLM_ROUTE_UNAVAILABLE)  # pragma: no cover
        if (
            decision.obligation(ObligationKind.ROUTE_LLM_LOCAL_ONLY) is not None
            and backend.location.value != "local"
        ):  # pragma: no cover - the core validated this very backend
            raise error_for_reason(ReasonCode.LLM_ROUTE_UNAVAILABLE)
        return data_class, backend

    async def _document_read(self, call: _Call, raw: dict[str, Any]) -> Any:
        """Read a document or a dictated text into declared fields (ADR-0103).

        The pages are photos of this app and this person. Their labels raise the
        frame before the backend is chosen, so the class of the document decides
        which model may see it. A text has no label of its own: it takes the
        highest class of the app's tables, because it is meant for one of them,
        and any model the app declares may read it. The answer is model output like that of
        ``llm.chat``: checked, scrubbed, and the frame carries the mark.
        """
        params: _DocumentRead = self._parse(_DocumentRead, raw)
        names = [f.name for f in params.fields]
        attachments = params.attachments or []
        if len(set(names)) != len(names) or len(set(attachments)) != len(attachments):
            raise RpcError.gateway(ErrorCode.INVALID_PARAMS, "a field or a page appears twice")
        call.detail = True
        call.arguments = {"model": params.model, "pages": len(attachments)}
        if params.text is None:
            await self._decide(call, Scope.media("photo"), consume_rate=False)
            self._require_image_model(call, params.model)
        elif not params.text.strip():
            raise RpcError.gateway(ErrorCode.INVALID_PARAMS, "the text is empty")
        try:
            with self._document_slots.take(call.session.id_hash.hex()):
                return await self._read_pages(call, params)
        except SpeechBusyError:
            raise RpcError.gateway(
                ErrorCode.RATE_LIMITED, "documents in flight", retry_after=_SPEECH_RETRY
            ) from None

    async def _read_pages(self, call: _Call, params: _DocumentRead) -> dict[str, Any]:
        pages: list[Page] = []
        size = 0
        for attachment_id in params.attachments or []:
            (record,) = await self._load_attachments(call, [attachment_id])
            if record.owner_sub != call.principal.sub:
                # The same answer as for an id that does not exist.
                raise reason_error("attachment_unknown", ErrorCode.NOT_FOUND)
            size += record.size_bytes
            if size > MAX_DOCUMENT_BYTES:
                raise reason_error("document_too_large", ErrorCode.PAYLOAD_TOO_LARGE)
            await self._raise(call, record.label)
            pages.append(Page(record.data, record.width, record.height))
        text = params.text
        if text is not None:
            classes = [t.class_ for t in call.manifest.spec.store.tables]
            if classes:
                await self._raise(call, Label(max(classes)))
        data_class, backend = await self._model_backend(
            call, params.model, images=text is None, operation="read_document"
        )
        messages = (
            document_messages(pages, params.fields, params.checks)
            if text is None
            else text_messages(text, params.fields, params.checks)
        )
        settings = self._settings.documents
        try:
            answer = await self._ask_model(
                call,
                backend,
                alias=params.model,
                data_class=data_class,
                operation="read_document",
                send=lambda: self._llm.read_document(
                    backend,
                    data_class=data_class,
                    messages=messages,
                    schema=answer_schema(
                        params.fields,
                        params.checks,
                        page_count=len(pages) if text is None else None,
                    ),
                    image_tokens=image_tokens(pages) if text is None else len(text) // 4,
                    max_tokens=settings.max_tokens,
                    max_seconds=settings.timeout,
                ),
            )
        except RpcError as exc:
            if exc.code is ErrorCode.UNAVAILABLE and isinstance(exc.__cause__, LlmBackendError):
                exc.message_key = "gateway.document_failed"
                _LOG.info("document not read: %s", exc.detail)
            raise
        if answer is None:
            raise reason_error("document_too_long", ErrorCode.PAYLOAD_TOO_LARGE)
        try:
            reading = parse_answer(
                answer,
                params.fields,
                page_count=max(1, len(pages)),
                checks=params.checks,
                text=text,
            )
        except DocumentAnswerError as exc:
            # Names what is wrong with the form of the answer, never a part of it.
            _LOG.info("document not read: the answer has another form: %s", exc)
            raise reason_error("document_failed", ErrorCode.UNAVAILABLE, str(exc)) from None
        await self._raise(call, MODEL_OUTPUT)
        fields = {
            name: {**found.to_json(), "value": self._scrub(call, found.value)}
            if isinstance(found.value, str)
            else found.to_json()
            for name, found in reading.fields.items()
        }
        return {
            "pages": [self._scrub(call, page) for page in reading.pages],
            "complete": reading.complete,
            "fields": fields,
            "opinions": dict(reading.opinions),
            "model": params.model,
        }

    def _require_image_model(self, call: _Call, alias: str) -> None:
        """Say plainly that no backend of ``alias`` reads images, before a page is loaded."""
        declared = {m for p in call.manifest.permissions_of(LlmPermission) for m in p.models}
        if alias not in declared:
            raise error_for_reason(ReasonCode.UNDECLARED)
        if not self._reads_images(call, alias):
            raise reason_error("document_no_image_model", ErrorCode.METHOD_NOT_ALLOWED)

    @staticmethod
    def _reads_images(call: _Call, alias: str) -> bool:
        model = call.bundle.llm_model(alias)
        return model is not None and any(b.images for b in model.backends)

    async def _ask_model[T](  # noqa: PLR0913 - the parts of one model request
        self,
        call: _Call,
        backend: LlmBackendConfig,
        *,
        alias: str,
        data_class: DataClass,
        operation: str,
        send: Callable[[], Awaitable[tuple[T, int]]],
    ) -> T:
        """Outbound check, budget, request, refusals and usage of one model request.

        The one way to a backend for ``llm.chat``, documents and speech recognition.
        """
        self._check_outbound(call, str(backend.base_url))
        team = call.manifest.metadata.team
        try:
            await self._llm.check_budget(
                tenant=call.principal.tenant,
                app_id=call.release.app_id,
                team=team,
                budgets=call.bundle.budgets,
            )
            result, tokens = await send()
        except BudgetExceededError as exc:
            raise RpcError.gateway(ErrorCode.QUOTA_EXCEEDED, str(exc)) from exc
        except GatewayRefusalError as exc:
            await self._audit_gateway_refusal(
                call, alias, data_class, exc.code, operation=operation
            )
            raise _gateway_refusal(exc.code) from exc
        except (LlmBackendError, SecretResolutionError) as exc:
            raise RpcError.gateway(ErrorCode.UNAVAILABLE, str(exc), retry_after=5) from exc
        await self._llm.record_usage(
            tenant=call.principal.tenant, app_id=call.release.app_id, team=team, tokens=tokens
        )
        call.result_size = tokens
        return result

    # ---------------------------------------------------------------- store
    def _store_table(self, call: _Call, name: str) -> tuple[Scope, StoreTable | None]:
        try:
            scope = Scope.store(name)
        except ScopeError as exc:
            raise error_for_reason(ReasonCode.UNDECLARED) from exc
        table = next((t for t in call.manifest.spec.store.tables if t.name == name), None)
        return scope, table

    async def _store_ready(
        self, call: _Call, table: StoreTable | None
    ) -> tuple[AppStore, StoreTable]:
        if self._store is None:
            raise RpcError.gateway(ErrorCode.UNAVAILABLE, "app storage is not configured")
        if table is None:  # pragma: no cover - undeclared tables are denied by policy
            raise error_for_reason(ReasonCode.UNDECLARED)
        try:
            await self._store.ensure_release(
                tenant=call.principal.tenant,
                app_id=call.release.app_id,
                release_id=call.release.release_id,
                manifest=call.manifest,
            )
        except StoreConflictError as exc:
            raise RpcError.gateway(ErrorCode.CONFLICT, str(exc)) from exc
        return self._store, table

    def _note_withheld(self, call: _Call, withheld: int) -> None:
        if withheld:
            call.notes.append(IfcReason.ROWS_WITHHELD.value)
            call.details["withheld"] = withheld

    async def _store_assign(self, call: _Call, raw: dict[str, Any]) -> Any:
        """Give an entry to a person, or take it back (ADR-0104)."""
        params: _StoreAssign = self._parse(_StoreAssign, raw)
        return await self._assign(call, params, raw)

    async def run_assign(  # noqa: PLR0913 - the parts of one call of a workflow run
        self,
        session: Session,
        *,
        slug: str,
        table: str,
        entry: str,
        person: str | None,
        data_class: DataClass,
    ) -> dict[str, Any]:
        """``store.assign`` for a step of a papaia Flow run acting as a person (ADR-0113).

        ``session`` is a transient session of the verified run token (never
        stored). The release is the one in force for that person; the call takes
        the decision, the grant ``assign``, the row scope, the rule against
        writing down, the trail and the task of the driver exactly as the
        console does. ``person`` is the subject Flow names people by, never a
        reference of the app; ``data_class`` is the class of the run, which the
        frame of the call starts from.
        """
        started = time.monotonic()
        call = await self._new_call(
            session,
            slug=slug,
            version=CURRENT_RELEASE,
            app_id=None,
            method="store.assign",
            current=True,
        )
        call.channel = RUN_CHANNEL
        raw: dict[str, Any] = {"table": table, "id": entry, "assignee": None}
        call.audit = self._audit_target(call, "store.assign", raw)

        async def body(call: _Call) -> dict[str, Any]:
            await self._raise(call, Label(data_class))
            params: _StoreAssign = self._parse(_StoreAssign, raw)
            result: dict[str, Any] = await self._assign(call, params, raw, subject=person)
            return result

        answer: dict[str, Any] = await self._run(call, None, body, started)
        return answer

    async def _assign(
        self,
        call: _Call,
        params: _StoreAssign,
        raw: dict[str, Any],
        *,
        subject: str | None = None,
    ) -> dict[str, Any]:
        """The one way an entry is given to a person or taken back, from every channel.

        ``subject`` names the person by their subject instead of ``params.assignee``
        (a workflow run, which knows no references of the app).
        """
        scope, table = self._store_table(call, params.table)
        call.detail = True
        await self._decide(call, scope)
        access = call.require_assigner(table)
        if table is None:  # pragma: no cover - refused above
            raise error_for_reason(ReasonCode.UNDECLARED)
        person: AppPerson | None = None
        wanted = params.assignee if subject is None else _person_ref(call, subject)
        if wanted is not None:
            # The reference names nobody by itself: the person must be in the
            # directory now and still be able to do the work.
            for candidate in (await self._people(call, ref=wanted)).people:
                if _person_ref(call, candidate.sub) == wanted:
                    person = candidate
            if person is None or not _may_take(table, call.release, person):
                raise reason_error("assignee_unknown", ErrorCode.INVALID_PARAMS)
        await self._require_person_after_model(
            call,
            "write",
            f"store.assign/{params.table}",
            params.id,
            request=raw,
            connection=self._table_label(call, params.table),
            content={
                "assignee": "" if person is None else await self._assignee_name(call, table, person)
            },
            words=self._words(
                call, table, kinds={"assignee": "unassigned" if person is None else "assignee"}
            ),
            title=await self._entry_title(call, table, params.id),
        )
        store, table = await self._store_ready(call, table)
        try:
            found = await store.assign(
                tenant=call.principal.tenant,
                app_id=call.release.app_id,
                table=table,
                row_id=params.id,
                access=access,
                assignee=None if person is None else person.sub,
                label=call.label,
                by=call.principal.sub,
                now=call.now,
            )
        except StoreParamError as exc:
            raise RpcError.gateway(ErrorCode.INVALID_PARAMS, str(exc)) from exc
        except StoreLimitError as exc:
            raise reason_error("assignment_limit", ErrorCode.CONFLICT) from exc
        except StoreWriteDownError as exc:
            await self._raise(call, exc.label)
            raise ifc_error(IfcReason.STORE_WRITE_DOWN.value) from exc
        call.result_size = int(found)
        return {"count": int(found)}

    async def _assignee_name(self, call: _Call, table: StoreTable, person: AppPerson) -> str:
        """The name for the dialog, told apart from others who could take the entry."""
        if not call.label.model or call.confirm is not None:
            return person.name  # nobody is asked, or has been already
        found = (await self._people(call, search=person.name[:_SEARCH_LIMIT])).people
        others = [p for p in found if p.sub != person.sub and _may_take(table, call.release, p)]
        return _told_apart(call, [person, *others])[person.sub]

    async def _store_assignees(self, call: _Call, raw: dict[str, Any]) -> Any:
        """The people an entry can be assigned to, for whoever may assign."""
        params: _StoreAssignees = self._parse(_StoreAssignees, raw)
        scope, table = self._store_table(call, params.table)
        await self._decide(call, scope)
        call.require_assigner(table)
        if table is None:  # pragma: no cover - refused above
            raise error_for_reason(ReasonCode.UNDECLARED)
        found = await self._people(call, search=params.search)
        await self._raise(call, Label(DataClass.INTERNAL))
        able = [person for person in found.people if _may_take(table, call.release, person)]
        people = [
            {"ref": _person_ref(call, sub), "name": name}
            for sub, name in _told_apart(call, able).items()
        ]
        call.rows = call.result_size = len(people)
        return {"people": people, "more": found.more}

    async def _store_assignments(self, call: _Call, raw: dict[str, Any]) -> Any:
        """Whom the named entries are assigned to, and who did what when.

        Whoever may assign sees the names. Everybody else sees the steps with
        their times and which of them were their own, but nobody's name.
        """
        params: _StoreAssignments = self._parse(_StoreAssignments, raw)
        scope, table = self._store_table(call, params.table)
        await self._decide(call, scope)
        access = call.table_access(table, TableOperation.READ)
        try:
            call.require_assigner(table)
            named = True
        except RpcError:
            named = False
        store, table = await self._store_ready(call, table)
        if table.assignment is None:
            raise RpcError.gateway(ErrorCode.INVALID_PARAMS, "entries are not assigned")
        found, label = await store.assignments(
            tenant=call.principal.tenant,
            app_id=call.release.app_id,
            table=table,
            ids=params.ids,
            access=access,
        )
        await self._raise(call, label)
        runs, unread = await self._step_runs(
            call, (mark for entry in found.values() for mark in entry.handovers.values())
        )
        names: dict[str, str] = {}
        if named:
            subs = {
                sub
                for entry in found.values()
                for sub in (
                    entry.assignee_sub,
                    entry.owner_sub,
                    *(x for step in entry.trail for x in (step.by, step.to)),
                )
                if sub is not None
            }
            if subs:
                await self._raise(call, Label(DataClass.INTERNAL))
                names = _told_apart(call, (await self._people(call, subs=sorted(subs))).people)
        me = call.principal.sub

        def person(sub: str | None) -> dict[str, Any] | None:
            if sub is None:
                return None
            if not named:
                return {"me": sub == me}
            return {"me": sub == me, "ref": _person_ref(call, sub), "name": names.get(sub, "")}

        items = [
            {
                "id": row_id,
                "assignee": person(entry.assignee_sub),
                "created_by": person(entry.owner_sub),
                "steps": [
                    {
                        "kind": step.kind,
                        "at": step.at.isoformat(),
                        "by": person(step.by),
                        **({} if step.to is None else {"to": person(step.to)}),
                        **({"columns": list(step.columns)} if step.columns else {}),
                    }
                    for step in entry.trail
                ],
                **(
                    {}
                    if not entry.handovers
                    else {
                        "handovers": [
                            _step_state(column, mark, me, call.now, runs, unread=unread)
                            for column, mark in sorted(entry.handovers.items())
                        ]
                    }
                ),
            }
            for row_id in dict.fromkeys(params.ids)
            if (entry := found.get(row_id)) is not None
        ]
        call.rows = call.result_size = len(items)
        return {"items": items}

    async def _step_runs(
        self, call: _Call, marks: Iterable[FlowMark]
    ) -> tuple[dict[tuple[str, str], FlowRun], frozenset[str]]:
        """What Flow says now about the runs of the person's own confirmations (ADR-0113).

        Read as the person, per start target, as for the runs of a form
        (``flow.entries``). Runs of other people are never read: Flow decides
        who may see a run, and Studio keeps no copy of its state. Without Flow
        the list still shows; the state of the run is then unknown. The second
        part names the targets whose runs are above the person's clearance and
        were not read.
        """
        me = call.principal.sub
        own: dict[str, list[FlowRunRecord]] = {}
        for mark in marks:
            if mark.by == me and mark.state == "started" and mark.run_id is not None:
                own.setdefault(mark.target, []).append(
                    FlowRunRecord(run_id=mark.run_id, started_at=mark.at)
                )
        runs: dict[tuple[str, str], FlowRun] = {}
        unread: set[str] = set()
        preset = call.bundle.parsed_preset().egress_max_class

        def readable(label: Label) -> bool:
            return label.check_reader(call.clearance, call.principal.groups) is None

        for name, records in sorted(own.items()):
            try:
                target = await self._start_target(call, name)
                # Loading the list must not lift the frame above the driver's own
                # clearance: their next confirmation would be a row they could not
                # read back. A state or notes above it are not read.
                if not readable(_run_label(target, preset=preset)):
                    call.notes.append("flow_states_above_clearance")
                    unread.add(name)
                    continue
                states = await self._run_states(call, target, records[:_MAX_RUNS])
            except RpcError as exc:
                if exc.code is ErrorCode.SESSION_EXPIRED:
                    raise
                call.notes.append("flow_states_unavailable")
                continue
            if not readable(_run_label(target, noted=True, preset=preset)):
                states = {run_id: replace(run, notes=()) for run_id, run in states.items()}
            if states:
                noted = any(run.notes for run in states.values())
                await self._raise(call, _run_label(target, noted=noted, preset=preset))
            runs.update({(name, run_id): run for run_id, run in states.items()})
        return runs, frozenset(unread)

    async def _people(
        self,
        call: _Call,
        *,
        search: str | None = None,
        ref: str | None = None,
        subs: Sequence[str] | None = None,
    ) -> AppPeople:
        try:
            return await self._control_plane.app_people(
                tenant=call.principal.tenant,
                assertion=self._assertion(call),
                app_id=call.release.app_id,
                search=search,
                ref=ref,
                subs=subs,
            )
        except ControlPlaneError as exc:
            raise RpcError.gateway(ErrorCode.UNAVAILABLE, "directory unavailable") from exc

    @staticmethod
    def _filter(call: _Call, where: dict[str, Any] | None) -> dict[str, Any] | None:
        """The filter with ``me`` of the assignment replaced by the calling person."""
        if where is None or where.get(ASSIGNED) != "me":
            return where
        return {**where, ASSIGNED: AssignedTo(call.principal.sub)}

    async def _store_query(self, call: _Call, raw: dict[str, Any]) -> Any:
        params: _StoreQuery = self._parse(_StoreQuery, raw)
        if params.newest_first and params.order_by is not None:
            raise RpcError.gateway(ErrorCode.INVALID_PARAMS, "newest_first excludes order_by")
        scope, table = self._store_table(call, params.table)
        await self._decide(call, scope)
        access = call.table_access(table, TableOperation.READ)
        if call.manifest.permissions_of(LlmPermission):
            # Rows of an app with model access may hold model answers it stored
            # earlier; reading them back counts as receiving model output.
            await self._raise(call, MODEL_OUTPUT)
        store, table = await self._store_ready(call, table)
        try:
            if params.newest_first:
                result = await store.newest(
                    tenant=call.principal.tenant,
                    app_id=call.release.app_id,
                    table=table,
                    where=self._filter(call, params.where),
                    limit=params.limit,
                    page_token=params.page_token,
                    access=access,
                )
            else:
                result = await store.query(
                    tenant=call.principal.tenant,
                    app_id=call.release.app_id,
                    table=table,
                    where=self._filter(call, params.where),
                    order_by=params.order_by,
                    limit=params.limit,
                    page_token=params.page_token,
                    access=access,
                )
        except StoreParamError as exc:
            raise RpcError.gateway(ErrorCode.INVALID_PARAMS, str(exc)) from exc
        # ``result.label`` covers every visible row of the table, not only the
        # returned page: an empty answer is information too (RT-2).
        self._note_withheld(call, result.withheld)
        await self._raise(call, result.label)
        call.result_size = len(result.rows)
        call.rows = len(result.rows)
        return {"rows": result.rows, "next_page_token": result.next_token}

    async def _store_aggregate(self, call: _Call, raw: dict[str, Any]) -> Any:
        """Figures over the rows ``store.query`` would return, under its rules (ADR-0096)."""
        params: _StoreAggregate = self._parse(_StoreAggregate, raw)
        scope, table = self._store_table(call, params.table)
        await self._decide(call, scope)
        access = call.table_access(table, TableOperation.READ)
        if call.manifest.permissions_of(LlmPermission):
            # A group key or a sum may come from a stored model answer (as in _store_query).
            await self._raise(call, MODEL_OUTPUT)
        store, table = await self._store_ready(call, table)
        queries = [
            FigureQuery(
                where=self._filter(call, q.where),
                column=q.column,
                group_by=tuple(Grouping(g.column, g.period) for g in q.group_by or ()),
                limit=q.limit,
            )
            for q in params.queries
        ]
        try:
            figures = await store.aggregate(
                tenant=call.principal.tenant,
                app_id=call.release.app_id,
                table=table,
                queries=queries,
                time_zone=params.time_zone,
                access=access,
                person=f"{call.principal.tenant}/{call.principal.sub}",
            )
        except StoreParamError as exc:
            raise RpcError.gateway(ErrorCode.INVALID_PARAMS, str(exc)) from exc
        except StoreBusyError as exc:
            raise RpcError.gateway(
                ErrorCode.UNAVAILABLE, str(exc), retry_after=_FIGURES_RETRY
            ) from exc
        self._note_withheld(call, figures.withheld)
        await self._raise(call, figures.label)
        call.result_size = call.rows = figures.groups
        return {"results": figures.results}

    async def _observe_write(self, call: _Call, store: AppStore, table: StoreTable) -> None:
        await store.observe_class(
            tenant=call.principal.tenant,
            app_id=call.release.app_id,
            table=table.name,
            data_class=call.label.data_class,
        )

    async def _store_insert(self, call: _Call, raw: dict[str, Any]) -> Any:  # noqa: PLR0912, PLR0915
        params: _StoreInsert = self._parse(_StoreInsert, raw)
        scope, table = self._store_table(call, params.table)
        call.detail = True
        entry: uuid.UUID | None = None
        if params.offline is not None:
            entry = self._offline_entry(call, params.offline)
        process = params.process
        if process is not None and len(params.rows) != 1:
            raise RpcError.gateway(ErrorCode.INVALID_PARAMS, "a process takes one row")
        await self._decide(call, scope, offline=entry is not None)
        call.table_access(table, TableOperation.INSERT)
        # Before anybody is asked: what the frame holds already decides.
        self._require_readable_write(call, call.label)
        key = self._insert_key(params, entry)
        # No entry above the app's storage budget (ADR-0118); without a key this
        # is refused before anybody confirms anything. A keyed insert over the
        # budget may still be the resend of a stored entry: it gets that entry's
        # ids, and a new one is refused at the write, after a confirmation.
        full = await self._rows_over_budget(call, len(params.rows), keyed=key is not None)
        if process is not None:
            # Asked before anything is stored: whoever declines has neither an
            # entry nor a start. The dialog shows what the process will get, by
            # its own names, so that a misleading mapping is visible.
            await self._require_person_after_model(
                call,
                "send",
                "flow.submit",
                process.target,
                request={"table": params.table, "rows": params.rows, "process": raw["process"]},
                connection=FLOW_NAME,
                content=self._insert_preview(call, table, params.rows[0], process),
                words=self._flow_words(call, table, process.fields, process.link),
                # Not stored yet, so it has no title: the dialog says where it will be.
                title=self._new_entry_title(call, params.table),
            )
        store, table = await self._store_ready(call, table)
        label = await self._attachment_label(call, table, params.rows)
        if table.assignment is not None:
            # Two people write such an entry. Its label starts at the class of
            # the table, so that a confirmation with a photo of that class is
            # no write below it.
            label = label.join(Label(table.effective_class))
        if entry is not None and params.offline is not None and params.offline.label is not None:
            label = label.join(Label(self._offline_label(call, params.offline.label)))
        self._require_readable_write(call, label)
        tenant, app_id = call.principal.tenant, call.release.app_id
        async with contextlib.AsyncExitStack() as stack:
            # The rows are reserved on the count every replica shares, right before
            # the write; a write that stores nothing gives them back (ADR-0118).
            reservation: Reservation | None = None
            if full is None:
                try:
                    reservation = await stack.enter_async_context(
                        self._storage.rows_reserved(
                            tenant, app_id, call.bundle.budgets, len(params.rows)
                        )
                    )
                except RpcError as exc:
                    if key is None:
                        raise
                    full = exc
            try:
                if key is None:
                    duplicate = False
                    ids = await store.insert(
                        tenant=tenant,
                        app_id=app_id,
                        table=table,
                        rows=params.rows,
                        created_by=call.pseudonym,
                        label=label,
                        owner_sub=call.principal.sub,
                    )
                else:
                    # The receipt and the rows commit together (C2): a resend
                    # after a lost answer gets the first attempt's ids, no
                    # second row.
                    ids, duplicate = await store.insert_once(
                        tenant=tenant,
                        app_id=app_id,
                        table=table,
                        rows=params.rows,
                        created_by=call.pseudonym,
                        label=label,
                        owner_sub=call.principal.sub,
                        key=key,
                        now=call.now,
                        only_existing=full is not None,
                    )
            except StoreParamError as exc:
                raise RpcError.gateway(ErrorCode.INVALID_PARAMS, str(exc)) from exc
            except StoreFullError as exc:
                refusal = full or reason_error("storage_quota_exceeded", ErrorCode.QUOTA_EXCEEDED)
                raise refusal from exc
            if duplicate and reservation is not None:
                await self._storage.unused(tenant, app_id, reservation)
        if duplicate:
            call.notes.append("insert_duplicate")
            call.result_size = len(ids)
            answer: dict[str, Any] = {"ids": ids, "duplicate": True}
            if process is not None and ids:
                answer["process"] = await self._hand_over(
                    call, params, process, ids[0], fresh=False
                )
            return answer
        await self._observe_write(call, store, table)
        await self._mark_attached(call, table, params.rows)
        call.result_size = len(ids)
        if process is None:
            return {"ids": ids}
        return {
            "ids": ids,
            "process": await self._hand_over(call, params, process, ids[0], fresh=True),
        }

    def _flow_words(
        self,
        call: _Call,
        table: StoreTable | None,
        fields: Mapping[str, str],
        link: _EntryLink | None,
    ) -> DialogWords:
        """The labels of what a process gets, by the names of the process."""
        kinds: dict[str, Kind] = {} if link is None else {link.field: "link"}
        return self._words(call, table, fields, kinds)

    def _insert_preview(
        self, call: _Call, table: StoreTable | None, row: dict[str, Any], process: _InsertProcess
    ) -> Mapping[str, Any]:
        """The input of the process for a row that is not stored yet."""
        if not call.label.model or call.confirm is not None:
            return {}  # nobody is asked, or has been already
        if table is None:  # pragma: no cover - undeclared tables are denied by policy
            raise error_for_reason(ReasonCode.UNDECLARED)
        link = process.link
        entry = (
            None
            if link is None
            else (
                link.field,
                entry_link(self._settings.public_url, call.release.slug, link.screen, "…"),
            )
        )
        try:
            return flow_input(table, row, process.fields, link=entry)
        except SubmissionInputError as exc:
            raise RpcError.gateway(ErrorCode.INVALID_PARAMS, str(exc)) from exc

    @staticmethod
    def _insert_key(params: _StoreInsert, entry: uuid.UUID | None) -> uuid.UUID | None:
        """The idempotency key of an insert: the queue entry id, online or replayed,
        and for an entry with a process the key its form chose."""
        keys = {
            uuid.UUID(value)
            for value in (
                params.idempotency_key,
                None if params.process is None else params.process.key,
            )
            if value is not None
        }
        if entry is not None:
            keys.add(entry)
        if len(keys) > 1:
            raise RpcError.gateway(
                ErrorCode.INVALID_PARAMS, "idempotency_key and offline.entry_id differ"
            )
        return next(iter(keys), None)

    def _offline_entry(self, call: _Call, offline: _Offline) -> uuid.UUID:
        """The entry id of an offline-queued insert; refuses entries older than 72 hours."""
        try:
            queued = datetime.fromisoformat(offline.queued_at)
        except ValueError as exc:
            raise RpcError.gateway(ErrorCode.INVALID_PARAMS, "queued_at is not a time") from exc
        if queued.tzinfo is None:
            raise RpcError.gateway(ErrorCode.INVALID_PARAMS, "queued_at needs a time zone")
        if call.now - queued > MAX_QUEUE_AGE:
            raise reason_error("offline_entry_expired", ErrorCode.INVALID_PARAMS)
        return uuid.UUID(offline.entry_id)

    @staticmethod
    def _offline_label(call: _Call, value: str) -> DataClass:
        """The queued entry's label class; never above the preset's offline ceiling (C2)."""
        # An unknown class name parses as the highest class and is refused.
        data_class = parse_data_class(value)
        if data_class > call.preset.offline_max_class:
            raise error_for_reason(ReasonCode.OFFLINE_NOT_ALLOWED)
        return data_class

    async def _attachment_label(
        self, call: _Call, table: StoreTable, rows: list[dict[str, Any]]
    ) -> Label:
        """The row label: the frame label joined with every referenced attachment (S6)."""
        columns = [c.name for c in table.columns if c.type.value == "attachment"]
        ids = sorted(
            {str(row[c]) for row in rows for c in columns if c in row and row[c] is not None}
        )
        if not ids:
            return call.label
        if self._attachments is None:
            raise reason_error("attachment_unknown", ErrorCode.INVALID_PARAMS)
        labels = await self._attachments.labels(call.principal.tenant, call.release.app_id, ids)
        if len(labels) != len(ids) or not await self._may_use_photos(call, ids):
            raise reason_error("attachment_unknown", ErrorCode.INVALID_PARAMS)
        label = call.label
        for item in labels.values():
            label = label.join(item)
        return label

    async def _may_use_photos(self, call: _Call, ids: Sequence[str]) -> bool:
        """Whether the person took each photo or may read an entry that holds it (ADR-0104)."""
        if self._attachments is None:  # pragma: no cover - callers checked
            return False
        owners = await self._attachments.owners(
            call.principal.tenant, call.release.app_id, list(ids)
        )
        foreign = [i for i in ids if owners.get(i) != call.principal.sub]
        for photo in foreign:
            if photo not in owners or not await self._photo_in_readable_entry(call, photo):
                return False
        return True

    async def _photo_in_readable_entry(self, call: _Call, photo: str) -> bool:
        for table in call.manifest.spec.store.tables:
            if not any(c.type is ColumnType.ATTACHMENT for c in table.columns):
                continue
            try:
                access = call.table_access(table, TableOperation.READ)
                store, _ = await self._store_ready(call, table)
            except RpcError:
                continue
            if await store.references(
                tenant=call.principal.tenant,
                app_id=call.release.app_id,
                table=table,
                attachment_id=photo,
                access=access,
            ):
                return True
        return False

    async def _store_write(self, call: _Call, operation: Any) -> WriteResult:
        """Run an update or delete; the count is data, so the frame takes its label first.

        A refusal for write-down (:class:`StoreWriteDownError`) depends on the
        matched rows as well, so the frame is raised before it is reported.
        """
        try:
            written: WriteResult = await operation
        except StoreParamError as exc:
            raise RpcError.gateway(ErrorCode.INVALID_PARAMS, str(exc)) from exc
        except StoreConflictError as exc:
            raise RpcError.gateway(ErrorCode.CONFLICT, str(exc)) from exc
        except StoreWriteDownError as exc:
            await self._raise(call, exc.label)
            raise ifc_error(IfcReason.STORE_WRITE_DOWN.value) from exc
        await self._raise(call, written.label)
        return written

    async def _store_update(self, call: _Call, raw: dict[str, Any]) -> Any:
        params: _StoreUpdate = self._parse(_StoreUpdate, raw)
        scope, table = self._store_table(call, params.table)
        call.detail = True
        await self._decide(call, scope)
        access = call.table_access(table, TableOperation.UPDATE, params.set)
        reached, title = await self._entries(call, table, params.where)
        self._require_readable_write(call, call.label)
        await self._require_person_after_model(
            call,
            "write",
            f"store.update/{params.table}",
            reached,
            request=raw,
            connection=self._table_label(call, params.table),
            content=params.set,
            words=self._words(call, table, {name: name for name in params.set}),
            title=title,
        )
        store, table = await self._store_ready(call, table)
        label = await self._attachment_label(call, table, [params.set])
        # An update joins this label into the rows it changes.
        self._require_readable_write(call, label)
        step = self._update_step(call, table, params.set)
        written = await self._store_write(
            call,
            store.update(
                tenant=call.principal.tenant,
                app_id=call.release.app_id,
                table=table,
                where=self._filter(call, params.where),
                values=params.set,
                access=access,
                label=label,
                step=step,
                due=self._due_handovers(call, table, params.set, step),
            ),
        )
        await self._observe_write(call, store, table)
        if written.count:
            await self._mark_attached(call, table, [params.set])
        call.result_size = written.count
        if not written.due:
            return {"count": written.count}
        return {
            "count": written.count,
            "handovers": await self._hand_over_steps(call, table, written.due),
        }

    @staticmethod
    def _due_handovers(
        call: _Call, table: StoreTable, values: Mapping[str, Any], step: TrailStep | None
    ) -> list[tuple[str, FlowMark]]:
        """Marks of the confirmations this update gives that go on to a process (ADR-0113).

        The store writes them only into rows assigned to the calling person whose
        column was empty: whoever else fills the column starts nothing.
        """
        if table.assignment is None or step is None or step.kind != "confirmed":
            return []
        due: list[tuple[str, FlowMark]] = []
        for column, value in values.items():
            handover = table.assignment.handover_of(column)
            if handover is not None and value is not None:
                mark = FlowMark(
                    "open", handover.target, call.now, by=call.principal.sub, since=call.now
                )
                due.append((column, mark))
        return due

    async def _hand_over_steps(
        self, call: _Call, table: StoreTable, due: Mapping[str, tuple[str, ...]]
    ) -> list[dict[str, Any]]:
        """Start the processes of the confirmations just given; the update stands anyway.

        A confirmation that is not handed over here keeps its ``open`` mark in the
        row, and ``flow.submit`` with its step hands it over later.
        """
        answers: list[dict[str, Any]] = []
        for row_id, columns in list(due.items())[:_MAX_STEP_HANDOVERS]:
            for column in columns:
                params = _StepSubmit(table=table.name, id=row_id, step=column)
                try:
                    answer: dict[str, Any] = await self._nested(
                        call,
                        "flow.submit",
                        {"target": self._step_target(table, column)},
                        # Nobody saw what goes to the process: in an app with a model,
                        # the dialog of ``flow.submit`` asks, and the mark stays open.
                        functools.partial(self._submit_step, params=params, confirmed=False),
                    )
                except RpcError as exc:
                    answer = {
                        "status": "open",
                        "code": exc.code.value,
                        "message_key": exc.message_key,
                    }
                except Exception:
                    _LOG.exception("hand-over of a confirmation failed")
                    answer = {"status": "unclear", "repeatable": True}
                answers.append({"id": row_id, "step": column, **answer})
        return answers

    @staticmethod
    def _step_target(table: StoreTable, column: str) -> str:
        handover = None if table.assignment is None else table.assignment.handover_of(column)
        return "" if handover is None else handover.target

    @staticmethod
    def _update_step(call: _Call, table: StoreTable, values: Mapping[str, Any]) -> TrailStep | None:
        """What the trail of an assignable entry says about this update."""
        if table.assignment is None:
            return None
        confirms = set(values) <= set(table.assignment.confirm)
        return TrailStep(
            "confirmed" if confirms else "changed",
            call.now,
            call.principal.sub,
            columns=tuple(sorted(values)),
        )

    async def _store_delete(self, call: _Call, raw: dict[str, Any]) -> Any:
        params: _StoreDelete = self._parse(_StoreDelete, raw)
        scope, table = self._store_table(call, params.table)
        call.detail = True
        await self._decide(call, scope)
        access = call.table_access(table, TableOperation.DELETE)
        reached, title = await self._entries(call, table, params.where)
        await self._require_person_after_model(
            call,
            "delete",
            f"store.delete/{params.table}",
            reached,
            request=raw,
            connection=self._table_label(call, params.table),
            title=title,
        )
        store, table = await self._store_ready(call, table)
        written = await self._store_write(
            call,
            store.delete(
                tenant=call.principal.tenant,
                app_id=call.release.app_id,
                table=table,
                where=self._filter(call, params.where),
                access=access,
                label=call.label,
            ),
        )
        call.result_size = written.count
        await self._drop_files(call, written.attachments)
        await self._storage.forget(call.principal.tenant, call.release.app_id)
        return {"count": written.count}

    async def _admit_rows(self, call: _Call, added: int) -> None:
        await self._storage.admit_rows(
            call.principal.tenant, call.release.app_id, call.bundle.budgets, added
        )

    async def _rows_over_budget(self, call: _Call, added: int, *, keyed: bool) -> RpcError | None:
        """The refusal a keyed insert gets unless it is a resend; others raise it at once."""
        try:
            await self._admit_rows(call, added)
        except RpcError as exc:
            if not keyed:
                raise
            return exc
        return None

    async def _drop_files(self, call: _Call, ids: Sequence[str]) -> None:
        """Delete the files deleted entries held, unless another entry holds them (ADR-0117).

        Photos keep their own retention as before; only picked files go with
        their entry, so a deleted entry leaves no document behind.
        """
        if not ids or self._attachments is None:
            return
        tenant, app_id = call.principal.tenant, call.release.app_id
        still: set[str] = set()
        for table in call.manifest.spec.store.tables:
            if not any(c.type is ColumnType.ATTACHMENT for c in table.columns):
                continue
            try:
                store, ready = await self._store_ready(call, table)
            except RpcError:
                # Not provisioned: it holds nothing.
                continue
            still |= await store.held_attachments(
                tenant=tenant, app_id=app_id, table=ready, ids=ids
            )
        gone = [i for i in ids if i not in still]
        if gone:
            await self._attachments.delete_ids(tenant, app_id, gone, "file")

    async def _mark_attached(
        self, call: _Call, table: StoreTable, rows: Sequence[Mapping[str, Any]]
    ) -> None:
        """Entries hold these attachments now, so the purge of unsaved files spares them."""
        if self._attachments is None:
            return
        columns = [c.name for c in table.columns if c.type is ColumnType.ATTACHMENT]
        ids = sorted({str(r[c]) for r in rows for c in columns if r.get(c) is not None})
        if ids:
            await self._attachments.attach(
                call.principal.tenant, call.release.app_id, ids, call.now
            )

    # --------------------------------------------------------------- export
    async def _export_create(self, call: _Call, raw: dict[str, Any]) -> Any:  # noqa: PLR0915
        params: _Export = self._parse(_Export, raw)
        if params.layout == "form":
            return await self._export_form(call, params)
        if (params.rows is None) == (params.table is None) or (
            params.where is not None and params.table is None
        ):
            raise RpcError.gateway(ErrorCode.INVALID_PARAMS, "exactly one of rows or table")
        export_scope = Scope.export(params.format)
        truncated = False
        declared: dict[str, str] = {}
        if params.table is not None:
            store_scope, table = self._store_table(call, params.table)
            await self._decide(call, store_scope, consume_rate=False)
            access = call.table_access(table, TableOperation.READ)
            if call.manifest.permissions_of(LlmPermission):
                # The same rows store.query reads: in an app with model access
                # they may hold stored model answers (as in _store_query).
                await self._raise(call, MODEL_OUTPUT)
            store, table = await self._store_ready(call, table)
            columns = params.columns or [c.name for c in table.columns]
            if any(c not in {col.name for col in table.columns} for c in columns):
                raise RpcError.gateway(ErrorCode.INVALID_PARAMS, "unknown export column")
            # The store hands decimals over as text; the file writes them as numbers.
            declared = {
                c.name: "number"
                for c in table.columns
                if c.type in {ColumnType.INTEGER, ColumnType.DECIMAL}
            }
            try:
                selected = await store.select_all(
                    tenant=call.principal.tenant,
                    app_id=call.release.app_id,
                    table=table,
                    where=self._filter(call, params.where),
                    max_rows=self._settings.export_max_rows,
                    access=access,
                )
            except StoreParamError as exc:
                raise RpcError.gateway(ErrorCode.INVALID_PARAMS, str(exc)) from exc
            self._note_withheld(call, selected.withheld)
            # What the frame had seen before this export: the bound of every text the
            # app itself writes into the file (title, description, header names,
            # value labels, file name).
            frame = call.label
            rows, truncated = selected.rows, selected.truncated
            # The file's size, its row count and whether the class rule below
            # refuses it all depend on every visible row the filter was
            # evaluated on: the frame takes that label before anything is
            # answered (RT-3). The file itself contains exactly the selected
            # rows, so the class rule applies to their label.
            await self._raise(call, selected.probe_label)
            label = selected.label
            if _app_text_in_export(params):
                # App-written text may carry anything the frame has seen (ADR-0114:
                # a file takes the class of the frame); only stored rows alone keep
                # the label of the rows.
                label = label.join(frame)
        else:
            rows = params.rows or []
            if len(rows) > self._settings.export_max_rows:
                raise RpcError.gateway(ErrorCode.PAYLOAD_TOO_LARGE, "too many rows")
            # App-supplied rows may contain anything the frame has seen.
            label = call.label
            columns = params.columns or (list(rows[0]) if rows else [])
        csv_options = self._csv_options(params, columns)
        if csv_options is not None and declared:
            # A number column of the table stays a number, also when the layout leaves it out.
            known = {c: kind for c, kind in declared.items() if c in columns}
            csv_options = replace(csv_options, types={**known, **csv_options.types})
        call.detail = True
        self._check_data_export(call, label)
        decision = await self._decide(
            call, export_scope, data_class=label.data_class, ifc_reason=IfcReason.EXPORT_LABEL
        )
        if decision.obligation(ObligationKind.AGGREGATE_MIN_K) is not None:
            # The exporter cannot prove that arbitrary rows are aggregates of
            # at least k people; classes with "aggregate only" exports are
            # therefore exported through aggregating views in the app, not here.
            error = error_for_reason(ReasonCode.CLASS_POLICY)
            error.extra_reasons = (IfcReason.EXPORT_LABEL.value,)
            raise error
        meta = params.meta or _ExportMeta()
        watermark = f"{call.pseudonym} {call.now.isoformat(timespec='seconds')} {call.decision_id}"
        filename = safe_filename(
            params.filename, default=call.release.slug, fmt=params.format.value
        )
        if params.format is ExportFormat.CSV:
            # CSV has no metadata block; the decision id in the file name keeps
            # the file traceable through the decision log.
            stem, _, suffix = filename.rpartition(".")
            filename = f"{stem}-{call.decision_id[:12]}.{suffix}"
        document = render(
            params.format.value,
            columns=columns,
            rows=rows,
            meta=ExportMeta(
                app_name=call.release.name,
                release=call.release.release_id,
                data_class=label.data_class.value,
                exported_at=call.now,
                title=meta.title,
                description=meta.description,
                fields=meta.fields or {},
                watermark=watermark,
            ),
            filename=filename,
            truncated=truncated,
            csv_options=csv_options,
            types=declared,
        )
        download_id = new_token()
        await self._downloads.put(
            download_id,
            Download(
                tenant=call.principal.tenant,
                session_hash=call.session.id_hash,
                filename=document.filename,
                media_type=document.media_type,
                content=document.content,
                expires_at=expiry(call.now, self._settings.export_ttl),
                app_id=call.release.app_id,
                label=call.label.join(label),
                frame_key=call.frame.key if call.frame is not None else None,
            ),
        )
        call.result_size = len(document.content)
        call.rows = len(rows)
        return {
            "filename": document.filename,
            "format": params.format.value,
            "size": len(document.content),
            "download_url": f"/gw/v1/exports/{download_id}",
            "export_id": download_id,
            **({"replaced": document.replaced} if document.replaced else {}),
        }

    @staticmethod
    def _csv_options(params: _Export, columns: list[str]) -> CsvOptions | None:
        """The layout of an import file; its names and types have to fit the columns."""
        layout = params.csv
        if layout is None:
            return None
        if params.format is not ExportFormat.CSV:
            raise RpcError.gateway(ErrorCode.INVALID_PARAMS, "csv layout needs the csv format")
        if layout.headers is not None and len(layout.headers) != len(columns):
            raise RpcError.gateway(ErrorCode.INVALID_PARAMS, "one header per column")
        if any(name not in columns for name in layout.types):
            raise RpcError.gateway(ErrorCode.INVALID_PARAMS, "type of an unknown column")
        if any(name not in columns for name in layout.labels):
            raise RpcError.gateway(ErrorCode.INVALID_PARAMS, "labels of an unknown column")
        return CsvOptions(
            delimiter=layout.delimiter,
            decimal=layout.decimal,
            date_format=layout.date_format,
            encoding=layout.encoding,
            header=layout.header,
            headers=layout.headers,
            types=layout.types,
            labels=layout.labels,
        )

    def _check_data_export(self, call: _Call, label: Label) -> None:
        """Data's export limit for an app that shows Data figures (STU-17-A5).

        The frame took the class of every Data answer it showed; above the
        class Data admits for export (``DATA_EXPORT_CLASS_MAX``) nothing leaves
        as a file, also not through rows the app hands over itself.
        """
        data = self.data
        if data is None or not call.release.data_metrics:
            return
        if not data.exportable(call.label.join(label).data_class):
            raise export_refused()

    async def _load_attachments(
        self, call: _Call, ids: list[str], *, kinds: frozenset[str] = _PHOTOS
    ) -> list[AttachmentRecord]:
        """The app's own readable attachments by id; raises ``attachment_unknown`` otherwise.

        ``kinds`` says which records the caller can handle: everything that
        reads pixels (``media.read``, documents, the form export) takes photos
        only, a picked PDF would be fed to it as a JPEG otherwise. A file the
        scanner has not passed is never handed out (ADR-0117).
        """
        if not ids:
            return []
        if self._attachments is None:
            raise reason_error("attachment_unknown", ErrorCode.NOT_FOUND)
        records = []
        for attachment_id in ids:
            record = await self._attachments.get(call.principal.tenant, attachment_id)
            if record is None or record.app_id != call.release.app_id or record.kind not in kinds:
                raise reason_error("attachment_unknown", ErrorCode.NOT_FOUND)
            if not record.readable:
                raise reason_error("file_not_ready", ErrorCode.CONFLICT)
            if not await self._may_use_photos(call, [record.id]):
                # The same answer as for an id that does not exist.
                raise reason_error("attachment_unknown", ErrorCode.NOT_FOUND)
            records.append(record)
        return records

    async def _export_form(self, call: _Call, params: _Export) -> Any:
        """The form report (S6): sections typed by the app plus the app's photos.

        Section values may contain anything the frame has seen, and the photos
        carry their own labels: the export is checked with the join of both.
        """
        if params.format is not ExportFormat.PDF or params.sections is None:
            raise RpcError.gateway(ErrorCode.INVALID_PARAMS, "form layout needs pdf and sections")
        records = await self._load_attachments(call, params.attachments)
        label = call.label
        for record in records:
            label = label.join(record.label)
        call.detail = True
        decision = await self._decide(
            call,
            Scope.export(params.format),
            data_class=label.data_class,
            ifc_reason=IfcReason.EXPORT_LABEL,
        )
        if decision.obligation(ObligationKind.AGGREGATE_MIN_K) is not None:
            error = error_for_reason(ReasonCode.CLASS_POLICY)
            error.extra_reasons = (IfcReason.EXPORT_LABEL.value,)
            raise error
        # Reading the photos into the file is reading them: the frame rises.
        await self._raise(call, label)
        filename = safe_filename(params.filename, default=call.release.slug, fmt="pdf")
        watermark = f"{call.pseudonym} {call.now.isoformat(timespec='seconds')} {call.decision_id}"
        document = render_form(
            sections=[
                FormSection(s.heading, [FormField(f.label, f.value) for f in s.fields])
                for s in params.sections
            ],
            photos=[FormPhoto(r.data, r.width, r.height) for r in records],
            meta=ExportMeta(
                app_name=call.release.name,
                release=call.release.release_id,
                data_class=label.data_class.value,
                exported_at=call.now,
                title=params.title,
                watermark=watermark,
            ),
            filename=filename,
        )
        return await self._offer_download(call, document, rows=len(params.sections))

    async def _offer_download(self, call: _Call, document: Any, *, rows: int) -> dict[str, Any]:
        download_id = new_token()
        await self._downloads.put(
            download_id,
            Download(
                tenant=call.principal.tenant,
                session_hash=call.session.id_hash,
                filename=document.filename,
                media_type=document.media_type,
                content=document.content,
                expires_at=expiry(call.now, self._settings.export_ttl),
                app_id=call.release.app_id,
                # The form export raised the frame to its label before rendering.
                label=call.label,
                frame_key=call.frame.key if call.frame is not None else None,
            ),
        )
        call.result_size = len(document.content)
        call.rows = rows
        return {
            "filename": document.filename,
            "format": "pdf",
            "size": len(document.content),
            "download_url": f"/gw/v1/exports/{download_id}",
            "export_id": download_id,
        }

    # --------------------------------------------------------------- egress
    async def _egress_send(self, call: _Call, raw: dict[str, Any]) -> Any:
        params: _Egress = self._parse(_Egress, raw)
        call.detail = True
        try:
            scope = Scope.egress(params.channel, params.target)
        except ScopeError as exc:
            raise error_for_reason(ReasonCode.UNDECLARED) from exc
        # Every channel refuses a send after a model answer right after the
        # rights decision (PLT-60 (1)): an app without the grant gets that refusal.
        operation = f"egress.{params.channel.value}"
        if params.channel.value == "mail":
            return await self._egress_mail(call, scope, raw, operation, params.target)
        if params.channel.value == "flow":
            self._require_flow()
            return await self._egress_flow(call, scope, raw, operation, params.target)
        if not self._egress.enabled:
            raise RpcError.gateway(ErrorCode.METHOD_NOT_ALLOWED, "egress disabled")
        await self._decide(
            call, scope, data_class=call.label.data_class, ifc_reason=IfcReason.EGRESS_LABEL
        )
        await self._require_person_after_model(
            call,
            "send",
            operation,
            params.target,
            request=raw,
            connection=params.target,
            content=_content_of(params.payload),
        )
        try:
            target = self._egress.target(call.bundle, scope)
            self._egress.check_label(target, call.label)
            if target.url is not None:
                self._check_outbound(call, str(target.url))
            token = self._tokens.mint_downstream(
                call.principal,
                audience=f"egress:{scope.resource}",
                app_id=call.release.app_id,
                release_id=call.release.release_id,
                scopes=[scope],
            )
            status = await self._egress.deliver(
                target,
                token=token,
                envelope=egress_envelope(
                    app_id=call.release.app_id,
                    release_id=call.release.release_id,
                    sent_at=call.now,
                    payload=params.payload,
                    label=call.label,
                ),
                request_id=current_request_id(),
            )
        except EgressNotAllowedError as exc:
            code = (
                ErrorCode.USER_FORBIDDEN
                if exc.reason is IfcReason.EGRESS_TARGET
                else ErrorCode.DATA_CLASS
            )
            raise ifc_error(exc.reason.value, code) from exc
        except EgressDeliveryError as exc:
            raise RpcError.gateway(ErrorCode.UNAVAILABLE, str(exc), retry_after=30) from exc
        return {"delivered": True, "status": status}

    async def _egress_flow(
        self, call: _Call, scope: Scope, raw: Mapping[str, Any], operation: str, target_name: str
    ) -> Any:
        """Start or signal a Flow workflow as the person (ADR-0071).

        Same gate as every egress channel (policy, allowlist, label ceiling and
        reader clauses), then the person's token is exchanged for the audience
        of the target's connector, or of the platform's Flow for a target
        without an address (ADR-0092). The app names only the target.
        """
        await self._decide(
            call, scope, data_class=call.label.data_class, ifc_reason=IfcReason.EGRESS_LABEL
        )
        payload = raw["payload"]
        await self._require_person_after_model(
            call,
            "send",
            operation,
            target_name,
            request=raw,
            connection=FLOW_NAME,
            content=_content_of(payload),
        )
        try:
            target = self._egress.target(call.bundle, scope)
            self._egress.check_label(target, call.label)
            base_url, token = await self._flow_access(call, target)
            result = await self._egress.deliver_flow(
                target,
                token=token,
                payload=payload,
                request_id=current_request_id(),
                idempotency_key=self._idempotency_key(call, format_scope(scope)),
                origin=origin_label(call.release.name, slug=call.release.slug),
                base_url=base_url,
            )
        except FlowRefusedError as exc:
            raise _flow_refused(exc) from exc
        except EgressNotAllowedError as exc:
            code = (
                ErrorCode.USER_FORBIDDEN
                if exc.reason is IfcReason.EGRESS_TARGET
                else ErrorCode.DATA_CLASS
            )
            raise ifc_error(exc.reason.value, code) from exc
        except EgressPayloadError as exc:
            raise RpcError.gateway(ErrorCode.INVALID_PARAMS, str(exc)) from exc
        except EgressDeliveryError as exc:
            raise RpcError.gateway(ErrorCode.UNAVAILABLE, str(exc), retry_after=30) from exc
        if target.mode == "start" and result.run_id is not None:
            await self._record_run(call, target_name, result.run_id)
        return result.to_dict()

    def _require_flow(self) -> None:
        """Flow is reachable for apps: outbound sending is on, or the platform offers Flow."""
        if not self._egress.flow_allowed:
            raise reason_error("flow_not_connected", ErrorCode.METHOD_NOT_ALLOWED)

    async def _flow_access(self, call: _Call, target: EgressTargetConfig) -> tuple[str, str]:
        """``(base address, the person's token)`` of the Flow a target uses.

        A target with address and connector names its own Flow. One without
        both uses the platform's Flow; its address comes from the platform
        catalog or the operator's settings, never from a document or an app.
        """
        if target.url is None and target.connector is None:
            config = self._flow_steps.config
            if config is None:
                raise reason_error("flow_not_connected", ErrorCode.METHOD_NOT_ALLOWED)
            return config.api_url, await self._flow_token(call, config.exchange)
        connector = call.bundle.connector(target.connector)
        if target.url is None or connector is None or connector.token_exchange is None:
            raise RpcError.gateway(ErrorCode.UNAVAILABLE, "flow connector not configured")
        self._check_outbound(call, str(target.url))
        idp = call.session.tokens(self._sealed)
        try:
            token = await self._exchange(
                call, f"connector:{connector.id}", connector.token_exchange, idp.access_token
            )
        except TokenExchangeError as exc:
            raise _flow_exchange_error(exc) from exc
        return str(target.url), token

    def _assertion(self, call: _Call) -> str:
        """The control plane's assertion of the calling person."""
        identity = call.session.identity
        return self._tokens.mint_principal_assertion(
            call.principal,
            display_name=identity.display_name,
            qualification_claims=identity.qualification_claims(),
        )

    async def _record_run(self, call: _Call, target: str, run_id: str) -> None:
        """Keep the started run for the person's list; the start never fails for it.

        The run exists in Flow by now. An entry that could not be stored is
        missing in "my requests", nothing else.
        """
        try:
            async with asyncio.timeout(_RUN_RECORD_SECONDS):
                await self._control_plane.record_flow_run(
                    tenant=call.principal.tenant,
                    assertion=self._assertion(call),
                    app_id=call.release.app_id,
                    target=target,
                    run_id=run_id,
                )
        except (ControlPlaneError, TimeoutError) as exc:
            _LOG.warning(
                "flow run not recorded",
                extra={"error_type": type(exc).__name__, "app": call.release.app_id},
            )

    def _idempotency_key(self, call: _Call, scope: str) -> str:
        """Key of one call for Flow: the same call of the same document repeats
        it, every other call is new.

        An app numbers its calls from one in every document it is loaded
        into, so the envelope id alone would repeat after a reload and Flow
        would answer with the run started before. The frame tells the
        documents apart; the implicit frame of an old shell cannot.
        """
        frame = call.frame.key.hex() if call.frame is not None and call.frame.explicit else ""
        material = "\x1f".join(
            (
                call.session.id_hash.hex(),
                call.release.app_id,
                call.release.release_id,
                scope,
                frame,
                call.call_id or call.decision_id,
            )
        )
        return hashlib.sha256(material.encode("utf-8")).hexdigest()

    async def _flow_run(self, call: _Call, raw: dict[str, Any]) -> Any:
        """State of a run the person started from a declared start target (S-17).

        The run must name the person as ``started_by`` and the target's
        workflow; everything else (another person's run, another workflow,
        an answer that does not fit) is ``not_found`` without data.
        """
        params: _FlowRun = self._parse(_FlowRun, raw)
        target = await self._start_target(call, params.target)
        base_url, token = await self._flow_access(call, target)
        try:
            run = await self._flow_steps.run(
                base_url, params.run_id, token=token, request_id=current_request_id()
            )
        except FlowStepError as exc:
            if exc.kind == "refused":
                raise _flow_step_error(exc) from exc
            if exc.kind == "unavailable":
                raise RpcError.gateway(ErrorCode.UNAVAILABLE, "flow", retry_after=30) from exc
            raise reason_error("flow_run_not_found", ErrorCode.NOT_FOUND) from exc
        if not _own_run(run, call.principal, target):
            # Runs of other people are not readable from an app (STU-20-A5),
            # whatever Flow would show the person elsewhere.
            raise reason_error("flow_run_not_found", ErrorCode.NOT_FOUND)
        await self._raise(
            call,
            _run_label(
                target, noted=bool(run.notes), preset=call.bundle.parsed_preset().egress_max_class
            ),
        )
        return run.to_dict()

    async def _start_target(self, call: _Call, name: str) -> EgressTargetConfig:
        """The declared start target ``name``, after the rights decision of the app."""
        try:
            scope = Scope.egress(EgressChannel.FLOW, name)
        except ScopeError as exc:
            raise error_for_reason(ReasonCode.UNDECLARED) from exc
        self._require_flow()
        await self._decide(call, scope, data_class=DataClass.PUBLIC)
        try:
            target = self._egress.target(call.bundle, scope)
        except EgressNotAllowedError as exc:
            raise ifc_error(exc.reason.value, ErrorCode.USER_FORBIDDEN) from exc
        if target.mode != "start":
            raise RpcError.gateway(ErrorCode.NOT_FOUND, "no start target")
        return target

    async def _flow_runs(self, call: _Call, raw: dict[str, Any]) -> Any:
        """The person's own runs of one declared start target, newest first (ADR-0092).

        Studio keeps which runs the person started; what became of them is
        read from Flow as the person, now. A run Flow does not name to them,
        or cannot answer for, has the status ``unknown``.
        """
        params: _FlowRuns = self._parse(_FlowRuns, raw)
        target = await self._start_target(call, params.target)
        try:
            records = await self._control_plane.flow_runs(
                tenant=call.principal.tenant,
                assertion=self._assertion(call),
                app_id=call.release.app_id,
                target=params.target,
            )
        except ControlPlaneError as exc:
            _LOG.info("flow runs unavailable: %s", exc)
            raise RpcError.gateway(ErrorCode.UNAVAILABLE, "flow runs", retry_after=30) from exc
        records = records[:_MAX_RUNS]
        states = await self._run_states(call, target, records) if records else {}
        items: list[dict[str, Any]] = []
        for record in records:
            run = states.get(record.run_id)
            item: dict[str, Any] = {
                "run_id": record.run_id,
                "started_at": record.started_at.astimezone(UTC).isoformat(),
                "status": "unknown" if run is None else run.status,
                "decision": None if run is None else run.decision,
            }
            if run is not None:
                item |= run.extras()
            items.append(item)
        if items:
            noted = any(run.notes for run in states.values())
            await self._raise(
                call,
                _run_label(
                    target, noted=noted, preset=call.bundle.parsed_preset().egress_max_class
                ),
            )
        call.rows = call.result_size = len(items)
        return {"items": items}

    async def _run_states(
        self, call: _Call, target: EgressTargetConfig, records: Sequence[FlowRunRecord]
    ) -> dict[str, FlowRun]:
        """State per run id, a few at a time; runs without an answer are left out."""
        try:
            base_url, token = await self._flow_access(call, target)
        except RpcError as exc:
            if exc.code is ErrorCode.SESSION_EXPIRED:
                raise
            return {}
        found: dict[str, FlowRun] = {}
        slots = asyncio.Semaphore(_RUN_READS)
        down = asyncio.Event()

        async def read(run_id: str) -> None:
            async with slots:
                if down.is_set():
                    return
                try:
                    run = await self._flow_steps.run(
                        base_url, run_id, token=token, request_id=current_request_id()
                    )
                except FlowStepError as exc:
                    # One run may be gone; no answer at all counts for all of them.
                    if exc.kind in {"unavailable", "refused"}:
                        down.set()
                    return
            if _own_run(run, call.principal, target):
                found[run_id] = run

        try:
            async with asyncio.timeout(_RUN_READS_SECONDS), asyncio.TaskGroup() as group:
                for record in records:
                    group.create_task(read(record.run_id))
        except TimeoutError:
            _LOG.info("flow answered only a part of the runs in time")
        return found

    # -------------------------------------------------------------- entries
    async def _nested(
        self,
        call: _Call,
        method: str,
        params: Mapping[str, Any],
        body: Callable[[_Call], Awaitable[Any]],
    ) -> Any:
        """A second effect inside a call, with a decision and an audit row of its own.

        What the call may do does not follow from what it did before: the
        emergency stop and the limits of a shared terminal are asked again.
        """
        sub = replace(
            call,
            method=method,
            decision_id=new_decision_id(),
            scope=None,
            decision=None,
            result_size=0,
            detail=True,
            arguments={},
            notes=[],
            details={},
            rows=0,
            confirm=None,
            receipt=None,
            audit=self._audit_target(call, method, params),
        )
        started = time.monotonic()
        error: RpcError | None = None
        try:
            effect = _HALTED_METHODS.get(method)
            if effect is not None:
                self._require_no_halt(sub, effect)
            if sub.session.is_kiosk:
                self._check_kiosk(sub)
            return await body(sub)
        except RpcError as exc:
            exc.decision_id = sub.decision_id
            error = exc
            raise
        except BaseException:
            error = RpcError.gateway(ErrorCode.INTERNAL)
            raise
        finally:
            call.label, call.frame = sub.label, sub.frame
            await self._audit_row(sub, error)
            await self._record(sub, error, started)

    async def _hand_over(
        self,
        call: _Call,
        params: _StoreInsert,
        process: _InsertProcess,
        row_id: str,
        *,
        fresh: bool,
    ) -> dict[str, Any]:
        """The second half of an insert with a process. The entry is stored by now, so
        nothing here fails the call: the answer says what became of the start.
        ``fresh``: this very call stored the row.
        """
        submit = _FlowSubmit(
            table=params.table,
            id=row_id,
            target=process.target,
            fields=process.fields,
            link=process.link,
        )
        # Values the person just typed into this frame need no dialog: a frame
        # with a model answer was asked before the insert. An entry that waited on
        # the device comes in a fresh frame, which cannot know what the first one held,
        # and the row of an earlier call may have changed since: neither is what the
        # person has just typed or agreed to.
        typed = fresh and params.offline is None
        try:
            answer: dict[str, Any] = await self._nested(
                call,
                "flow.submit",
                {"target": process.target},
                lambda sub: self._submit(
                    sub, submit, confirmed=typed, typed=None if fresh else params.rows[0]
                ),
            )
        except RpcError as exc:
            answer = {"status": "open", "code": exc.code.value, "message_key": exc.message_key}
            if exc.fields:
                answer["fields"] = [dict(f) for f in exc.fields]
        except Exception:
            # The row says what is known; a repeat finds it there.
            _LOG.exception("hand-over of a stored entry failed")
            answer = {"status": "unclear", "repeatable": True}
        if answer["status"] != "started":
            call.receipt = None
        return answer

    async def _flow_submit(self, call: _Call, raw: dict[str, Any]) -> Any:
        """Hand an entry over later, or once more after an answer that never came."""
        if "step" in raw:
            step: _StepSubmit = self._parse(_StepSubmit, raw)
            return await self._submit_step(call, step, confirmed=False)
        params: _FlowSubmit = self._parse(_FlowSubmit, raw)
        return await self._submit(call, params, confirmed=False)

    async def _submit_step(
        self, call: _Call, params: _StepSubmit, *, confirmed: bool
    ) -> dict[str, Any]:
        """Hand the confirmation of one step over, at most once (ADR-0113).

        Only the person who confirmed it does, while they still may confirm the
        entry: the run is theirs, as Flow keeps keys per person.
        """
        _, table = self._store_table(call, params.table)
        handover = (
            None
            if table is None or table.assignment is None
            else table.assignment.handover_of(params.step)
        )
        if handover is None:
            raise RpcError.gateway(ErrorCode.INVALID_PARAMS, "this step hands nothing over")
        link = (
            None
            if handover.link is None
            else _EntryLink(field=handover.link.field, screen=handover.link.screen)
        )
        submit = _FlowSubmit(
            table=params.table,
            id=params.id,
            target=handover.target,
            fields=dict(handover.fields),
            link=link,
        )
        return await self._submit(call, submit, confirmed=confirmed, step=params.step)

    async def _own_row(
        self, call: _Call, params: _FlowSubmit, step: str | None = None
    ) -> tuple[Scope, _OwnRow]:
        """The rights of table and channel, and the row as only its creator reaches it.

        For the confirmation of ``step``: the row as whoever may confirm it reaches it;
        the mark says whose confirmation it is.
        """
        store_scope, table = self._store_table(call, params.table)
        call.detail = True
        await self._decide(call, store_scope, consume_rate=False)
        if step is None:
            call.table_access(table, TableOperation.INSERT)
            access = RowAccess(call.clearance, call.principal.groups, owner_sub=call.principal.sub)
        else:
            access = call.table_access(table, TableOperation.UPDATE, [step])
        try:
            scope = Scope.egress(EgressChannel.FLOW, params.target)
        except ScopeError as exc:
            raise error_for_reason(ReasonCode.UNDECLARED) from exc
        self._require_flow()
        if call.bundle.egress_target(EgressChannel.FLOW.value, params.target) is None:
            # The app may name a process before the administration enables it (ADR-0095).
            raise reason_error("flow_target_missing", ErrorCode.UNAVAILABLE)
        store, table = await self._store_ready(call, table)
        return scope, _OwnRow(
            store=store,
            table=table,
            tenant=call.principal.tenant,
            app_id=call.release.app_id,
            row_id=params.id,
            access=access,
            step=step,
        )

    @staticmethod
    def _own_title(call: _Call, table: StoreTable, row: Mapping[str, Any]) -> str | None:
        """The title of an own entry, if the grants let its creator read it."""
        try:
            call.table_access(table, TableOperation.READ)
        except RpcError:
            return None
        return entry_title(table, row, call.clearance)

    async def _changed_since(
        self, row: _OwnRow, seen: RowClaim, params: _FlowSubmit, typed: Mapping[str, Any] | None
    ) -> bool:
        """Whether an open entry says something else than its creator typed; marks it then."""
        if seen.mark is not None and seen.mark.ask:
            return True
        if typed is None or same_values(row.table, typed, seen.row, params.fields.values()):
            return False

        def ask(claim: RowClaim) -> FlowMark | None:
            if claim.mark is not None and claim.mark.state != "open":
                return None
            return FlowMark("open", params.target, self._clock(), ask=True)

        await row.claim(ask)
        return True

    async def _submit(  # noqa: PLR0915 - one start, its checks and its marks
        self,
        call: _Call,
        params: _FlowSubmit,
        *,
        confirmed: bool,
        typed: Mapping[str, Any] | None = None,
        step: str | None = None,
    ) -> dict[str, Any]:
        """Start the process of one stored row, at most once (ADR-0104).

        Only the person who entered the row may hand it over: the run belongs
        to them, and Flow recognises a repeat per person. The input is read
        from the row, not taken from the app, so what runs in Flow is what was
        saved. Everything that can fail without Flow comes before the row is
        marked; from the mark on, only a definite refusal opens it again.
        ``typed`` is what the person entered when an earlier call stored the row.
        If the row says something else by now, they have not seen what would go
        out: the mark remembers that, so every later attempt asks first.
        """
        scope, row = await self._own_row(call, params, step)
        table = row.table
        seen: list[RowClaim] = []

        def look(claim: RowClaim) -> None:
            # A confirmation is handed over by the person who gave it, and no one else.
            if step is None or (claim.mark is not None and claim.mark.by == call.principal.sub):
                seen.append(claim)

        mark = await row.claim(look)
        if not seen:
            raise RpcError.gateway(ErrorCode.NOT_FOUND, "no such entry of this person")
        if mark is not None and mark.state == "started":
            return _submitted(mark)
        label = call.label.join(seen[0].label)
        await self._decide(
            call, scope, data_class=label.data_class, ifc_reason=IfcReason.EGRESS_LABEL
        )
        entry = (
            None
            if params.link is None
            else (
                params.link.field,
                entry_link(
                    self._settings.public_url, call.release.slug, params.link.screen, params.id
                ),
            )
        )

        def build(claim: RowClaim) -> dict[str, Any]:
            try:
                return flow_input(table, claim.row, params.fields, link=entry)
            except SubmissionInputError as exc:
                raise RpcError.gateway(ErrorCode.INVALID_PARAMS, str(exc)) from exc

        # What goes out: a repeat sends what was sent before, whatever the row says now.
        sent = mark.input if mark is not None and mark.state == "sent" else None
        content = build(seen[0]) if sent is None else dict(sent)
        changed = sent is None and await self._changed_since(row, seen[0], params, typed)
        # The same input has left before, with the person's yes where one was needed.
        if not confirmed and sent is None:
            await self._require_person_after_model(
                call,
                "send",
                "flow.submit",
                params.target,
                # With the content: a row changed behind the dialog needs another "yes".
                request=params.model_dump(mode="json") | {"input": content},
                connection=FLOW_NAME,
                content=content,
                words=self._flow_words(call, table, params.fields, params.link),
                title=self._own_title(call, table, seen[0].row),
                # The row may hold a model answer that another frame stored.
                stored=bool(call.manifest.permissions_of(LlmPermission)),
                changed=changed,
            )
        try:
            target = self._egress.target(call.bundle, scope)
            self._egress.check_label(target, label)
        except EgressNotAllowedError as exc:
            raise _egress_refused(exc) from exc
        if target.mode != "start":
            raise RpcError.gateway(ErrorCode.NOT_FOUND, "no start target")
        base_url, token = await self._flow_access(call, target)
        now = self._clock()
        repeat = False
        seen_since = None if seen[0].mark is None else seen[0].mark.since

        def mark_sent(claim: RowClaim) -> FlowMark | None:
            nonlocal repeat
            before = claim.mark
            if not label.join(claim.label).flows_to(label):
                # Changed to a higher class since it was decided on.
                raise RpcError.gateway(ErrorCode.CONFLICT, "entry changed, retry")
            if step is not None and (
                before is None or before.by != call.principal.sub or before.since != seen_since
            ):
                # Confirmed again, or by somebody else, since the first look.
                raise RpcError.gateway(ErrorCode.CONFLICT, "entry changed, retry")
            if before is None or before.state == "open":
                if build(claim) != content:
                    raise RpcError.gateway(ErrorCode.CONFLICT, "entry changed, retry")
                return FlowMark(
                    "sent",
                    params.target,
                    now,
                    first_at=now,
                    input=content,
                    ask=changed,
                    by=None if before is None else before.by,
                    since=None if before is None else before.since,
                )
            if (
                before.state == "started"
                or before.target != params.target
                or before.under_way(now)
                or not before.repeatable(now)
            ):
                return None
            repeat = True
            return replace(before, at=now)

        mark = await row.claim(mark_sent)
        if mark is None:  # pragma: no cover - deleted between the two looks
            raise RpcError.gateway(ErrorCode.NOT_FOUND, "no such entry of this person")
        if mark.state == "started":
            return _submitted(mark)
        if mark.at != now or mark.input is None:
            return _unclear(mark, now, params.target)
        return await self._send_entry(call, row, mark, target, base_url, token, repeat=repeat)

    async def _send_entry(  # noqa: PLR0913, PLR0917 - the parts of one start
        self,
        call: _Call,
        row: _OwnRow,
        mark: FlowMark,
        target: EgressTargetConfig,
        base_url: str,
        token: str,
        *,
        repeat: bool,
    ) -> dict[str, Any]:
        """Send a marked row and write down what is certain about the outcome.

        A refusal of the *first* attempt proves that nothing runs. A refusal of
        a repeat does not: Flow checks rights and quotas before it looks up the
        key, so the first start may well have run. Only its check of the input,
        which comes after the key, tells.
        """
        refused = FlowMark("open", mark.target, mark.at, ask=mark.ask, by=mark.by, since=mark.since)
        try:
            result = await self._egress.deliver_flow(
                target,
                token=token,
                payload=dict(mark.input or {}),
                request_id=current_request_id(),
                idempotency_key=row.key(mark),
                origin=origin_label(call.release.name, slug=call.release.slug),
                base_url=base_url,
            )
        except FlowRefusedError as exc:
            error = _flow_refused(exc)
            certain = not repeat or bool(error.fields) or exc.kind == "input"
            if not certain:
                call.notes.append("flow_start_unclear")
                return _unclear(mark, mark.at, mark.target)
            await row.settle(refused)
            raise error from exc
        except EgressNotAllowedError as exc:
            await row.settle(refused)
            raise _egress_refused(exc) from exc
        except EgressPayloadError as exc:
            await row.settle(refused)
            raise RpcError.gateway(ErrorCode.INVALID_PARAMS, str(exc)) from exc
        except EgressDeliveryError as exc:
            if exc.sent or repeat:
                call.notes.append("flow_start_unclear")
                return _unclear(mark, mark.at, mark.target)
            await row.settle(refused)
            raise RpcError.gateway(ErrorCode.UNAVAILABLE, str(exc), retry_after=30) from exc
        if result.run_id is None:
            call.notes.append("flow_start_unclear")
            return _unclear(mark, mark.at, mark.target)
        started = FlowMark(
            "started", mark.target, mark.at, run_id=result.run_id, by=mark.by, since=mark.since
        )
        await row.settle(started)
        await self._record_run(call, mark.target, result.run_id)
        return _submitted(started)

    async def _flow_entries(self, call: _Call, raw: dict[str, Any]) -> Any:
        """What became of the named entries, for whoever may read them (ADR-0104).

        The person who handed an entry over sees the state Flow gives them now.
        Everybody else sees that it was handed over, not what became of it:
        Flow decides who may see a run, and Studio keeps no copy of its state.
        """
        params: _FlowEntries = self._parse(_FlowEntries, raw)
        scope, table = self._store_table(call, params.table)
        await self._decide(call, scope)
        access = call.table_access(table, TableOperation.READ)
        store, table = await self._store_ready(call, table)
        marks, label = await store.flow_marks(
            tenant=call.principal.tenant,
            app_id=call.release.app_id,
            table=table,
            ids=params.ids,
            access=access,
            owner_sub=call.principal.sub,
        )
        await self._raise(call, label)
        own = [
            FlowRunRecord(run_id=mark.run_id, started_at=mark.at)
            for mark, mine in marks.values()
            if mine
            and mark is not None
            and mark.run_id is not None
            and mark.target == params.target
        ][:_MAX_RUNS]
        states: dict[str, FlowRun] = {}
        if own:
            try:
                target = await self._start_target(call, params.target)
                states = await self._run_states(call, target, own)
                noted = any(run.notes for run in states.values())
                await self._raise(
                    call,
                    _run_label(
                        target, noted=noted, preset=call.bundle.parsed_preset().egress_max_class
                    ),
                )
            except RpcError as exc:
                if exc.code is ErrorCode.SESSION_EXPIRED:
                    raise
                # Without Flow the entries stay readable; their state is unknown.
                call.notes.append("flow_states_unavailable")
        items = [
            _entry_item(row_id, *marks[row_id], states, call.now)
            for row_id in dict.fromkeys(params.ids)
            if row_id in marks
        ]
        call.rows = call.result_size = len(items)
        return {"items": items}

    async def flow_processes(self, session: Session) -> tuple[FlowProcess, ...]:
        """The workflows the session's person may start, as Flow lists them (ADR-0092)."""
        config = self._flow_steps.config
        if config is None:
            raise reason_error("flow_not_connected", ErrorCode.METHOD_NOT_ALLOWED)
        token = await self._session_flow_token(session, config.exchange)
        try:
            return await self._flow_steps.processes(token=token, request_id=current_request_id())
        except FlowStepError as exc:
            raise _flow_step_error(exc) from exc

    async def flow_as_person(self, session: Session) -> tuple[FlowSteps, str]:
        """Flow's routes and the session's person's token for them, outside an app call."""
        config = self._flow_steps.config
        if config is None:
            raise reason_error("flow_not_connected", ErrorCode.METHOD_NOT_ALLOWED)
        return self._flow_steps, await self._session_flow_token(session, config.exchange)

    async def _session_flow_token(self, session: Session, exchange: Any) -> str:
        """The person's token for the platform's Flow, outside an app call."""
        try:
            return await self.exchange_for_session(session, "flow:tasks", exchange)
        except TokenExchangeError as exc:
            raise _flow_exchange_error(exc) from exc

    async def _flow_token(self, call: _Call, exchange: Any = None) -> str:
        """The person's token for the audience of the platform's Flow."""
        config = exchange if exchange is not None else self._flow_steps.exchange
        if config is None:
            raise reason_error("flow_not_connected", ErrorCode.METHOD_NOT_ALLOWED)
        idp = call.session.tokens(self._sealed)
        try:
            return await self._exchange(call, "flow:tasks", config, idp.access_token)
        except TokenExchangeError as exc:
            raise _flow_exchange_error(exc) from exc

    async def _bound_task(self, call: _Call, requested: str | None) -> FlowTask:
        """The frame's task, read fresh from Flow as the person."""
        frame = call.frame
        bound = None if frame is None or not frame.explicit else frame.task_id
        if bound is None:
            raise reason_error("flow_task_unbound", ErrorCode.METHOD_NOT_ALLOWED)
        if requested is not None and requested != bound:
            # The app tried to point its frame at another task (STU-21-A2).
            self._security.emit(
                "flow_task_foreign",
                tenant=call.principal.tenant,
                user=call.pseudonym,
                app=call.release.app_id,
            )
            raise reason_error("flow_task_foreign", ErrorCode.USER_FORBIDDEN)
        if not self._flow_steps.enabled:
            raise RpcError.gateway(ErrorCode.UNAVAILABLE, "flow not configured", retry_after=30)
        token = await self._flow_token(call)
        call.details["flow_task"] = 1
        try:
            return await self._flow_steps.task(bound, token=token, request_id=current_request_id())
        except FlowStepError as exc:
            raise _flow_step_error(exc) from exc

    async def _task_context(self, call: _Call, raw: dict[str, Any]) -> Any:
        """The input of the frame's Flow step, read only (S-18)."""
        params: _TaskContext = self._parse(_TaskContext, raw)
        task = await self._bound_task(call, params.task_id)
        # What Flow shows an assignee leaves the frame only as personal data.
        await self._raise(call, Label.of_source(TASK_DATA_CLASS))
        return task.context()

    async def _task_complete(self, call: _Call, raw: dict[str, Any]) -> Any:
        """Decide the frame's approval step or fill in its form step, once (S-18)."""
        params: _TaskComplete = self._parse(_TaskComplete, raw)
        call.detail = True
        if params.fields is not None and (
            len(json.dumps(params.fields, separators=(",", ":"))) > _MAX_TASK_FIELDS
        ):
            raise RpcError.gateway(ErrorCode.PAYLOAD_TOO_LARGE)
        task = await self._bound_task(call, params.task_id)
        call.audit = _flow_task_target(self._audit_client, task.task_id)
        if params.decision is None:
            if task.kind != "form":
                raise RpcError.gateway(ErrorCode.INVALID_PARAMS, "decision")
            if params.fields is None:
                raise RpcError.gateway(ErrorCode.INVALID_PARAMS, "fields")
        elif params.decision not in task.outcomes:
            # A form step is decided as well: Flow calls every step with a form one,
            # also an approval that only shows its values.
            raise RpcError.gateway(ErrorCode.INVALID_PARAMS, "decision")
        if not task.open:
            raise reason_error("flow_task_done", ErrorCode.CONFLICT)
        if params.fields is not None and not call.label.flows_to(Label.of_source(TASK_DATA_CLASS)):
            # Data the app read from more protected sources does not go to Flow.
            raise ifc_error(IfcReason.EGRESS_LABEL.value)
        # Deciding a step or filling a form in Flow is a write as the person:
        # after a model answer, a decision taken from it waits for the person
        # (PLT-60). The card names the task and the decision from the call.
        await self._require_person_after_model(
            call,
            "write",
            "task.complete",
            f"task {task.task_id}: {params.decision if params.decision is not None else 'form'}",
            request={**raw, "task_id": task.task_id},
            connection=FLOW_NAME,
            content=params.fields,
        )
        token = await self._flow_token(call)
        try:
            vote = await self._flow_steps.complete(
                task,
                token=token,
                decision=params.decision,
                fields=params.fields,
                # Flow records the app and the release that decided (STU-21-A5).
                origin=origin_label(
                    call.release.name,
                    slug=call.release.slug,
                    release_id=call.release.release_id,
                ),
                request_id=current_request_id(),
                call_key=self._idempotency_key(call, f"task:{task.task_id}"),
            )
        except FlowStepError as exc:
            raise _flow_step_error(exc) from exc
        if vote.decided:
            return {"completed": True, "task_id": task.task_id}
        # The vote counts, the step still waits for the votes of others.
        call.details["flow_vote_open"] = 1
        answer: dict[str, Any] = {"completed": False, "task_id": task.task_id, "counted": True}
        if vote.votes is not None and vote.quorum is not None:
            answer |= {"votes": vote.votes, "quorum": vote.quorum}
        return answer

    async def _egress_mail(
        self,
        call: _Call,
        scope: Scope,
        request: Mapping[str, Any],
        operation: str,
        target_name: str,
    ) -> Any:
        """Outbound mail to a fixed target (S12, ADR-0043)."""
        raw = request["payload"]
        if self._mailer is None or not self._mailer.enabled:
            raise reason_error("egress_mail_disabled", ErrorCode.METHOD_NOT_ALLOWED)
        if not isinstance(raw, dict):
            raise RpcError.gateway(ErrorCode.INVALID_PARAMS, "mail payload must be an object")
        payload: _MailPayload = self._parse(_MailPayload, raw)
        # The rights decision on the frame's label comes before attachments are
        # taken: a refused mail (no grant, or a model answer in the frame) does
        # not use up the one-time exports it names. The full decision on the
        # label with the attachments follows below.
        await self._decide(
            call,
            scope,
            data_class=call.label.data_class,
            consume_rate=False,
            ifc_reason=IfcReason.EGRESS_LABEL,
        )
        await self._require_person_after_model(
            call,
            "send",
            operation,
            target_name,
            request=request,
            connection=self._mail_recipients(call, scope) or target_name,
            content={"subject": payload.subject, "text": payload.text}
            | ({"attachments": len(payload.attachments)} if payload.attachments else {}),
        )
        files: list[MailAttachment] = []
        label = call.label
        total = 0
        for item in payload.attachments:
            if not _UUID_RE.fullmatch(item):
                # An export of this session. It carries its own label: a fresh
                # frame (a reload, another iframe) starts at the bottom label,
                # so the frame label says nothing about the file (RT-02, third
                # review round). The export's label joins the mail label, and
                # another app of the same session cannot attach it at all.
                # Attaching it uses the one-time download up.
                download = await self._downloads.take(item, call.session.id_hash, call.now)
                if download is None or download.app_id != call.release.app_id:
                    raise reason_error("attachment_unknown", ErrorCode.INVALID_PARAMS)
                label = label.join(download.label)
                files.append(
                    MailAttachment(download.filename, download.media_type, download.content)
                )
                total += len(download.content)
                continue
            (record,) = await self._load_attachments(call, [item], kinds=_ANY_ATTACHMENT)
            label = label.join(record.label)
            filename = record.name or f"photo-{record.id[:8]}.jpg"
            files.append(MailAttachment(filename, record.mime.split(";")[0], record.data))
            total += record.size_bytes
        if total > MAX_ATTACHMENTS_BYTES:
            raise RpcError.gateway(ErrorCode.PAYLOAD_TOO_LARGE, "attachments larger than 5 MiB")
        await self._decide(
            call, scope, data_class=label.data_class, ifc_reason=IfcReason.EGRESS_LABEL
        )
        try:
            target = self._egress.target(call.bundle, scope)
            self._egress.check_label(target, label)
        except EgressNotAllowedError as exc:
            code = (
                ErrorCode.USER_FORBIDDEN
                if exc.reason is IfcReason.EGRESS_TARGET
                else ErrorCode.DATA_CLASS
            )
            raise ifc_error(exc.reason.value, code) from exc
        if not target.recipients:
            raise reason_error("egress_recipient_not_allowed", ErrorCode.UNAVAILABLE)
        if label.data_class in MAIL_FORBIDDEN_CLASSES:
            raise ifc_error(IfcReason.EGRESS_LABEL.value)
        if external_recipients(target.recipients, call.bundle.internal_mail_domains) and (
            label.data_class > min(call.preset.mail_external_max_class, DataClass.PARTNER_CONTACT)
        ):
            raise ifc_error(IfcReason.EGRESS_LABEL.value)
        hour = call.now.replace(minute=0, second=0, microsecond=0)
        if not await self._egress_counters.take(
            call.principal.tenant, target.target, hour, target.max_per_hour
        ):
            raise RpcError.gateway(ErrorCode.RATE_LIMITED, "mail target limit", retry_after=3600)
        message = self._mailer.build(
            recipients=target.recipients,
            subject=payload.subject,
            text=payload.text,
            app_slug=call.release.slug,
            app_name=call.release.name,
            version=call.release.release_id,
            attachments=files,
        )
        try:
            await self._mailer.send(message)
        except MailDeliveryError as exc:
            raise RpcError.gateway(ErrorCode.UNAVAILABLE, str(exc), retry_after=60) from exc
        call.result_size = total + len(payload.text)
        return {"delivered": True, "recipients": len(target.recipients)}

    def _mail_recipients(self, call: _Call, scope: Scope) -> Sequence[str]:
        """Who gets the mail, from the administrators' target; empty when it is not allowlisted."""
        try:
            return tuple(self._egress.target(call.bundle, scope).recipients)
        except EgressNotAllowedError:
            return ""

    # ---------------------------------------------------------------- media
    async def _media_read(self, call: _Call, raw: dict[str, Any]) -> Any:
        """Read one of the app's photos (S6); the frame takes the photo's label."""
        params: _MediaRead = self._parse(_MediaRead, raw)
        call.detail = True
        try:
            scope = Scope.media("photo")
        except ScopeError as exc:  # pragma: no cover - fixed scope
            raise error_for_reason(ReasonCode.UNDECLARED) from exc
        await self._decide(call, scope)
        (record,) = await self._load_attachments(call, [params.attachment_id])
        await self._raise(call, record.label)
        call.result_size = record.size_bytes
        return {
            "attachment_id": record.id,
            "mime": record.mime,
            "width": record.width,
            "height": record.height,
            "bytes": record.size_bytes,
            "data": base64.b64encode(record.data).decode("ascii"),
        }

    # ---------------------------------------------------------------- files
    @staticmethod
    def _file_answer(record: AttachmentRecord) -> dict[str, Any]:
        return {
            "attachment_id": record.id,
            "name": record.name or "file",
            "bytes": record.size_bytes,
            "mime": record.mime.split(";")[0],
            "status": record.status,
        }

    async def _files_info(self, call: _Call, raw: dict[str, Any]) -> Any:
        """Name, size, type and state of a picked file; the frame takes its label."""
        params: _FileRef = self._parse(_FileRef, raw)
        call.detail = True
        await self._decide(call, Scope.media(MediaCapture.FILE.value))
        (record,) = await self._load_attachments(call, [params.attachment_id], kinds=_FILES)
        # The name can be as telling as the content.
        await self._raise(call, record.label)
        return self._file_answer(record)

    async def _files_open(self, call: _Call, raw: dict[str, Any]) -> Any:
        """A one-time download of a picked file for the shell (like an export).

        The bytes never reach the app frame: the bridge hands the link to the
        shell, which saves the file. The download is served as an attachment
        with the type found in the content, ``nosniff`` and a sandbox CSP.
        """
        params: _FileRef = self._parse(_FileRef, raw)
        call.detail = True
        await self._decide(call, Scope.media(MediaCapture.FILE.value))
        (record,) = await self._load_attachments(call, [params.attachment_id], kinds=_FILES)
        await self._raise(call, record.label)
        download_id = new_token()
        filename = record.name or "file"
        mime = record.mime.split(";")[0]
        await self._downloads.put(
            download_id,
            Download(
                tenant=call.principal.tenant,
                session_hash=call.session.id_hash,
                filename=filename,
                media_type=record.mime,
                content=record.data,
                expires_at=expiry(call.now, self._settings.export_ttl),
                app_id=call.release.app_id,
                label=call.label,
                frame_key=call.frame.key if call.frame is not None else None,
            ),
        )
        call.result_size = record.size_bytes
        return {
            "download_url": f"/gw/v1/exports/{download_id}",
            "filename": filename,
            "mime": mime,
            "bytes": record.size_bytes,
        }

    # ------------------------------------------------------------- user/app
    async def _user_me(self, call: _Call, raw: dict[str, Any]) -> Any:
        self._parse(_Empty, raw)
        identity = call.session.identity
        # The display name is directory information: internal, not public.
        await self._raise(call, Label(DataClass.INTERNAL))
        locale = identity.locale or call.language or "en"
        return {"display_name": identity.display_name, "locale": locale}

    async def _app_info(self, call: _Call, raw: dict[str, Any]) -> Any:
        self._parse(_Empty, raw)
        return {
            "slug": call.release.slug,
            "name": call.release.name,
            "version": call.release.release_id,
            "status": call.release.status,
            # Apps with voice commands hide the microphone where it cannot work.
            "speech": self.speech_available,
            # Models of this app that read images (ADR-0103): a document block
            # says beforehand that it cannot read, not after three photos.
            "image_models": sorted(
                alias
                for p in call.manifest.permissions_of(LlmPermission)
                for alias in p.models
                if self._reads_images(call, alias)
            ),
            # A shared terminal neither assigns nor lists assigned entries (S9):
            # an app leaves out the screens built on them.
            "assignments": not call.session.is_kiosk,
            # What the person may do in each table, so that an app can leave out
            # a screen that is of no use to them. Every call is decided anew.
            "tables": {
                table.name: self._table_rights(call, table)
                for table in call.manifest.spec.store.tables
            },
        }

    @staticmethod
    def _table_rights(call: _Call, table: StoreTable) -> list[str]:
        principal = call.principal
        person: dict[str, Any] = {
            "is_owner": _is_owner(principal, call.release),
            "groups": principal.groups,
            "audience": _is_person(principal, kiosk=call.session.is_kiosk),
        }
        allowed = table_access(table, **person)
        rights = [operation.value for operation in TableOperation if operation in allowed]
        # A shared terminal never assigns (S9): an app does not offer what is refused there.
        if call.session.is_kiosk:
            return rights
        return [*rights, "assign"] if may_assign(table, **person) else rights


#: Note on an allowed ``llm.chat`` whose answer lost foreign addresses (PLT-60 (3)).
MODEL_ADDRESSES_REMOVED = "model_addresses_removed"


def _value_text(value: Any) -> str:
    """A value as the person reads it in the dialog; anything but a scalar as JSON."""
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def _conditions(values: Mapping[str, Any]) -> tuple[str, int]:
    """The arguments of an effect as ``name=value`` text for its confirmation.

    Every condition counts, also ``{"ne": ...}`` and lists: a filter that is
    left out would make "all entries" look like nothing. A text that could be
    taken for another condition stands in quotation marks.
    """

    def said(value: Any) -> str:
        if isinstance(value, str) and re.search(r'[,="]', value):
            return json.dumps(value, ensure_ascii=False)
        return _value_text(value)

    return _listed([f"{k}={said(v)}" for k, v in sorted(values.items())], 200)


def _listed(parts: Sequence[str], limit: int) -> tuple[str, int]:
    """As many whole ``parts`` as fit, and how many are left out. One alone is cut visibly."""
    text = ""
    for index, part in enumerate(parts):
        longer = part if index == 0 else f"{text}, {part}"
        if len(longer) > limit:
            if index == 0:
                return _cut(part, limit), len(parts) - 1
            return text, len(parts) - index
        text = longer
    return text, 0


def _cut(text: str, limit: int) -> str:
    """``text`` with a visible sign where it was shortened."""
    return text if len(text) <= limit else text[: limit - 1] + "…"


#: Entries and characters per entry the dialog shows of what is written or sent. Characters
#: are code points here and in the bridge of the shell (``write.ts``), which refuses longer ones.
_DIALOG_ENTRIES: Final = 20
_DIALOG_TEXT: Final = 300


def _content_of(payload: Any) -> Mapping[str, Any]:
    return payload if isinstance(payload, dict) else {"payload": payload}


def _shown_content(
    content: Mapping[str, Any], words: DialogWords
) -> tuple[list[dict[str, Any]], int]:
    """What the dialog lists of the content, and how many entries it leaves out.

    ``more`` of an entry counts the characters its value leaves out: a value may
    itself end with "…".
    """
    shown: list[dict[str, Any]] = []
    for name, value in list(content.items())[:_DIALOG_ENTRIES]:
        text = readable(_value_text(value))
        cut = _cut(text, _DIALOG_TEXT)
        left = {} if cut == text else {"more": len(text) - len(cut) + 1}
        name_text = _cut(readable(str(name)), 64)
        shown.append({"name": name_text, "value": cut, **left, **words.describe(name, value)})
    return shown, max(0, len(content) - _DIALOG_ENTRIES)


_ACCESS_ORDER = tuple(Access)


def _gateway_refusal(code: str) -> RpcError:
    """The app's error for a refusal of the model gateway, by its code.

    ``class_exceeded`` is the data-class refusal of Studio's own check, with its
    fixed text (``policy.class_policy``); ``invalid_data_class`` is invalid
    input; ``route_class_unknown`` is an unavailable backend. The code itself
    is added to the reason codes, so the decision log tells the second line
    from the first.
    """
    if code == CLASS_EXCEEDED:
        error = error_for_reason(ReasonCode.CLASS_POLICY)
    elif code == INVALID_DATA_CLASS:
        error = RpcError.gateway(ErrorCode.INVALID_PARAMS, f"model gateway: {code}")
    else:
        error = RpcError.gateway(ErrorCode.UNAVAILABLE, f"model gateway: {code}", retry_after=5)
    error.extra_reasons = (code,)
    return error


def _route_classes(model: LlmModelConfig, routes: PlatformRoutes) -> tuple[str, str]:
    """Catalog and backend class of the backend of ``model`` that came closest.

    That is the backend with the highest effective class (first in preference
    order on a tie); ``none`` for a route the catalog closes, ``unknown`` for a
    backend class that is not exactly a name of the scale.
    """

    def rank(backend: LlmBackendConfig) -> int:
        entry = backend_entry(model.alias, backend, routes)
        return -1 if entry.closed else entry.max_class.rank

    closest = max(model.backends, key=rank)
    ceiling = routes.ceiling(closest.model)
    catalog_class = "none" if ceiling.catalog_class is None else ceiling.catalog_class.value
    own = strict_data_class(closest.max_class)
    return catalog_class, "unknown" if own is None else own.value


@dataclass(frozen=True, slots=True)
class _OwnRow:
    """One stored row of the calling person, for its hand-over."""

    store: AppStore
    table: StoreTable
    tenant: str
    app_id: str
    row_id: str
    access: RowAccess
    #: The confirmation column whose hand-over this is (ADR-0113); ``None``: the row's own.
    step: str | None = None

    async def claim(self, decide: Callable[[RowClaim], FlowMark | None]) -> FlowMark | None:
        return await self.store.claim_flow(
            tenant=self.tenant,
            app_id=self.app_id,
            table=self.table,
            row_id=self.row_id,
            access=self.access,
            decide=decide,
            step=self.step,
        )

    async def settle(self, mark: FlowMark) -> None:
        await self.store.settle_flow(
            tenant=self.tenant,
            app_id=self.app_id,
            table=self.table,
            row_id=self.row_id,
            mark=mark,
            step=self.step,
        )

    def key(self, mark: FlowMark) -> str:
        """Flow's idempotency key of this hand-over."""
        if self.step is None:
            return submission_key(
                tenant=self.tenant,
                app_id=self.app_id,
                table=self.table.name,
                row_id=self.row_id,
                target=mark.target,
            )
        return step_key(
            tenant=self.tenant,
            app_id=self.app_id,
            table=self.table.name,
            row_id=self.row_id,
            step=self.step,
            mark=mark,
        )


def _submitted(mark: FlowMark) -> dict[str, Any]:
    return {"status": "started", "run_id": mark.run_id}


def _unclear(mark: FlowMark, now: datetime, target: str) -> dict[str, Any]:
    """Nobody knows yet whether the process runs; ``repeatable``: asking again is safe."""
    return {"status": "unclear", "repeatable": mark.target == target and mark.repeatable(now)}


def _entry_item(
    row_id: str,
    mark: FlowMark | None,
    mine: bool,
    states: Mapping[str, FlowRun],
    now: datetime,
) -> dict[str, Any]:
    """The hand-over state of one entry as the app sees it."""
    item: dict[str, Any] = {"id": row_id, "own": mine}
    if mark is None or mark.state == "open":
        return item | {"status": "open"}
    item["at"] = mark.at.astimezone(UTC).isoformat()
    if mark.state == "sent":
        return item | _unclear(mark, now, mark.target)
    item["run_id"] = mark.run_id
    if not mine:
        return item | {"status": "submitted"}
    run = states.get(mark.run_id or "")
    item |= {
        "status": "unknown" if run is None else run.status,
        "decision": None if run is None else run.decision,
    }
    return item if run is None else item | run.extras()


def _step_state(
    column: str,
    mark: FlowMark,
    me: str,
    now: datetime,
    runs: Mapping[tuple[str, str], FlowRun],
    *,
    unread: Collection[str] = (),
) -> dict[str, Any]:
    """The hand-over of one confirmation as the list of entries shows it (ADR-0113).

    Whose confirmation it is says only "you" or "somebody else", like the trail.
    The person who confirmed reads the state, the decision and the notes of
    their run as Flow gives them now, like the hand-over of a form; everybody
    else reads "handed over" and no more, and so does the person when the run
    is above their clearance (``unread``).
    """
    item: dict[str, Any] = {"step": column, "mine": mark.by == me}
    if mark.state == "open":
        return item | {"status": "open"}
    item["at"] = mark.at.astimezone(UTC).isoformat()
    if mark.state == "sent":
        return item | _unclear(mark, now, mark.target)
    if mark.by != me or mark.run_id is None or mark.target in unread:
        return item | {"status": "submitted"}
    run = runs.get((mark.target, mark.run_id))
    item |= {
        "run_id": mark.run_id,
        "status": "unknown" if run is None else run.status,
        "decision": None if run is None else run.decision,
    }
    return item if run is None else item | run.extras()


def _egress_refused(exc: EgressNotAllowedError) -> RpcError:
    """The target is not allowlisted, or the data is above what it may receive."""
    return ifc_error(
        exc.reason.value,
        ErrorCode.USER_FORBIDDEN if exc.reason is IfcReason.EGRESS_TARGET else ErrorCode.DATA_CLASS,
    )


#: Store methods and their effect in the audit row.
_STORE_EFFECTS: dict[str, Effect] = {
    "store.insert": "write",
    "store.update": "write",
    #: Assigning an entry and taking it back is a write on the row (ADR-0081, every write).
    "store.assign": "write",
    "store.delete": "delete",
}
#: Failures of the gateway or the target (``result: error``); every other refusal is ``denied``.
_AUDIT_ERROR_CODES = frozenset({ErrorCode.UNAVAILABLE, ErrorCode.INTERNAL})
_DATA_CLASSES = frozenset(c.value for c in DataClass)


def _default_class(access: Access) -> str:
    """Class of a write without a declaration: deletes are final, writes reach others."""
    return "final" if access is Access.DELETE else "affects_others"


def _own_run(run: FlowRun, principal: Principal, target: EgressTargetConfig) -> bool:
    """Whether ``principal`` started ``run`` and it belongs to the target's workflow.

    Flow names people by the claim its operator chose: the person id, where
    Studio knows one, or the subject.
    """
    return (
        run.started_by in {principal.person_id, principal.sub} and run.workflow == target.workflow
    )


def _run_label(
    target: EgressTargetConfig, *, noted: bool = False, preset: DataClass | None = None
) -> Label:
    """Label of what the person's runs of a start target say: state, time and decision.

    The target's own ceiling is the class administrators approved for what
    goes into the workflow, and so for what became of it: the frame may still
    send the next request to this target, but no longer to a lower one. At
    least ``internal``, because it is about a person, and at most the class of a
    Flow step, because no content comes back. ``noted``: the answer carries the
    run's notes (ADR-0113), which are content of the run; then the target's
    ceiling holds without the cap. Without a ceiling it is ``preset``, the
    installation's ``egress_max_class``: the most any target may receive, so
    the frame can still send what the egress check would let through.
    """
    if noted:
        fallback = preset if preset is not None else DataClass.ordered()[-1]
        ceiling = parse_data_class(target.max_class) if target.max_class else fallback
        return Label.of_source(max(DataClass.INTERNAL, ceiling))
    ceiling = parse_data_class(target.max_class) if target.max_class else TASK_DATA_CLASS
    return Label.of_source(max(DataClass.INTERNAL, min(ceiling, TASK_DATA_CLASS)))


def _flow_refused(exc: FlowRefusedError) -> RpcError:
    """The protocol error for a start or signal Flow refused (no text of Flow's)."""
    if exc.kind == "refused" and exc.refusal.reason is not None:
        return flow_error(
            exc.refusal.reason, retry_after=exc.refusal.retry_after, fields=exc.refusal.fields
        )
    if exc.kind == "input":
        return flow_error("flow_input_invalid", fields=exc.refusal.fields)
    return RpcError.gateway(ErrorCode.DOWNSTREAM_DENIED, "flow refused")


def _flow_exchange_error(exc: TokenExchangeError) -> RpcError:
    """No token for Flow: not connected while the pairing is open, else unavailable."""
    if isinstance(exc, ExchangeNotAllowedError):
        return reason_error("flow_not_connected", ErrorCode.UNAVAILABLE)
    _LOG.info("token exchange for flow failed: %s", type(exc).__name__)
    return RpcError.gateway(ErrorCode.UNAVAILABLE, "flow token", retry_after=30)


#: Reason and code of a failure of Flow that carries no reason of its own.
_FLOW_FAILURES: Final[Mapping[str, tuple[str, ErrorCode]]] = {
    "not_assigned": ("flow_task_not_assigned", ErrorCode.USER_FORBIDDEN),
    "not_found": ("flow_task_not_assigned", ErrorCode.USER_FORBIDDEN),
    "done": ("flow_task_done", ErrorCode.CONFLICT),
    "voted": ("flow_task_voted", ErrorCode.CONFLICT),
    "invalid": ("flow_task_invalid", ErrorCode.INVALID_PARAMS),
}


def _flow_step_error(exc: FlowStepError) -> RpcError:
    """The protocol error for a refusal or failure of Flow (no text of Flow's)."""
    if exc.kind == "refused" and exc.refusal.reason is not None:
        return flow_error(
            exc.refusal.reason, retry_after=exc.refusal.retry_after, fields=exc.refusal.fields
        )
    known = _FLOW_FAILURES.get(exc.kind)
    if known is None:
        return RpcError.gateway(ErrorCode.UNAVAILABLE, "flow", retry_after=30)
    error = reason_error(*known)
    error.fields = exc.refusal.fields
    return error


def _origin(url: str | None) -> str | None:
    """Scheme, host and port of a URL for security events (never path or query)."""
    if not url:
        return None
    try:
        parsed = httpx.URL(url)
    except (httpx.InvalidURL, TypeError):
        return None
    port = f":{parsed.port}" if parsed.port else ""
    return f"{parsed.scheme}://{parsed.host}{port}"


def _count_rows(payload: Any) -> int:
    """Rows in a tool result for volume accounting (lists count their items)."""
    if isinstance(payload, list):
        return len(payload)
    if isinstance(payload, dict):
        lists = [v for v in payload.values() if isinstance(v, list)]
        if lists:
            return sum(len(v) for v in lists)
    return 1
