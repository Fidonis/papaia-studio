"""Studio apps as form or approval steps of papaia Flow runs (S-18, ADR-0077).

A Flow step that a Studio app serves names the app in its task (``app_ref``):
the app's id (a UUID, what Flow stores) or its slug, optionally followed by
``:<n>``, the lowest release number that may serve the step. Everything here
talks to Flow's module relay with the person's token exchanged for Flow's
audience; Flow checks the assignment on every request, the gateway never
decides it.

* ``GET /api/v1/tasks/{task}``: the task with what the app shows (read
  strictly: only the fields below reach the app. Flow's ``parameters`` are the
  whole configuration of the step; the app gets its business values only, see
  :func:`step_input`);
* ``POST /api/v1/tasks/{task}/decision`` (approval) or ``/form`` (form step).
  Flow counts one vote per person and refuses another one. The key
  ``studio-task-<task>-<call>`` covers a repeat of the same call; a new
  attempt gets a new key, so Flow's own answer ("already decided") reaches
  the person instead of a copy of the first answer;
* ``GET /api/v1/runs/{run}``: the state of a run the person started (S-17);
* ``GET /api/v1/workflows?startable=true&channel=studio``: the workflows the
  person may start (ADR-0092).

Refusals travel as Flow's codes; :data:`FLOW_REASONS` is the one table that
turns them into Studio's reasons. Flow's texts are never read, passed on or
logged; only status codes, codes of that table and reasons are.
"""

from __future__ import annotations

import json
import logging
import math
import re
import unicodedata
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field
from typing import Any, Final, Literal

import httpx
from papaia_kit.correlation import correlation_headers

from papaia_studio_gateway.correlation import current_correlation_id

__all__ = [
    "FLOW_REASONS",
    "FlowProcess",
    "FlowTasksConfig",
    "IDEMPOTENCY_PREFIX",
    "ORIGIN_MAX",
    "RUN_ID_PATTERN",
    "TASK_ID_PATTERN",
    "FlowRefusal",
    "FlowRun",
    "FlowStepError",
    "FlowSteps",
    "FlowTask",
    "FlowVote",
    "TaskRef",
    "origin_label",
    "parse_processes",
    "parse_run",
    "parse_task",
    "read_refusal",
    "step_input",
]


@dataclass(frozen=True, slots=True)
class FlowTasksConfig:
    """Where Flow lives and how to reach it as the person (ADR-0066)."""

    api_url: str
    console_url: str
    #: Token exchange for Flow's audience (``controlplane.TokenExchangeConfig``).
    exchange: Any


_LOG = logging.getLogger("papaia_studio.gateway.flow_steps")
#: Flow's task and run ids are integers (``bigint``).
TASK_ID_PATTERN = r"^[0-9]{1,18}$"
RUN_ID_PATTERN = TASK_ID_PATTERN
_TASK_ID = re.compile(TASK_ID_PATTERN)
_RUN_ID = re.compile(RUN_ID_PATTERN)
#: Longest origin label Flow's relay accepts (``X-Papaia-Origin-Label``).
ORIGIN_MAX = 120
_ORIGIN_PREFIX = "Studio / "
_ELLIPSIS = "..."
#: Shortest part of the app name kept when the release id is long.
_ORIGIN_MIN_NAME = 8
#: German letters whose decomposition would lose a letter ("ä" -> "a").
_FOLD = str.maketrans(
    {"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue", "ß": "ss", "ẞ": "SS"}
)
_NOT_PRINTABLE = re.compile(r"[^\x20-\x7e]+")
_SPACES = re.compile(r"\s+")
#: Tried first: a slug may look like a UUID, a UUID is never read as a slug.
_ID_REF = re.compile(
    r"^(?P<id>[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})"
    r"(?::(?P<min>[0-9]{1,6}))?$",
    re.IGNORECASE,
)
_SLUG_REF = re.compile(r"^(?P<slug>[a-z0-9-]{3,40})(?::(?P<min>[0-9]{1,6}))?$")
_WORD = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")
#: Notes of a run (Flow ADR 0187): at most ten, each at most 1000 characters.
NOTES_MAX: Final = 10
NOTE_MAX: Final = 1000
_NOTE_NAME = re.compile(r"^[a-z][a-z0-9_-]{0,62}$")
#: Control characters except line breaks and tabs.
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2066-\u2069]")
_TIMEOUT = 10.0
_MAX_ANSWER = 256 * 1024
_MAX_TEXT = 300
IDEMPOTENCY_PREFIX = "studio-task-"
#: Flow's code for a vote of a person who voted on this task before. The task is
#: still open while more votes are needed.
_VOTED_CODE: Final = "FLOW-APPROVAL-ALREADY-DECIDED"
#: Flow's error codes meaning "this task is decided or closed already".
_DONE_CODES = frozenset(
    {
        _VOTED_CODE,
        "FLOW-APPROVAL-NOT-OPEN",
        "FLOW-API-IDEMPOTENCY-KEY-REUSED",
        "FLOW-API-IDEMPOTENCY-IN-PROGRESS",
    }
)

#: The one table from Flow's codes to Studio's reasons, for starts, signals,
#: tasks and runs. A code missing here keeps the general mapping of its status.
FLOW_REASONS: Final[Mapping[str, str]] = {
    "FLOW-DELEGATION-REQUIRED": "flow_delegation_required",
    "FLOW-RUN-NO-START-TRIGGER": "flow_not_startable",
    "FLOW-API-NOT-ACTIVE": "flow_not_startable",
    "FLOW-QUOTA-RUNS-EXCEEDED": "flow_quota",
    "FLOW-QUOTA-CONCURRENT-EXCEEDED": "flow_quota",
    "FLOW-RUN-INPUT-INVALID": "flow_input_invalid",
    "FLOW-FORM-INVALID": "flow_input_invalid",
    "FLOW-APPROVAL-SELF": "flow_task_self_approval",
    "FLOW-APPROVAL-STALE": "flow_task_changed",
}
#: Reason of every 401: Flow did not accept the person's token.
_UNAUTHENTICATED: Final = "flow_sign_in_again"
#: Rules of Flow's field errors that Studio passes on.
_RULES: Final = frozenset(
    {"required", "type", "range", "length", "date", "choice", "unknown", "invalid"}
)
_MAX_FIELD_ERRORS: Final = 50
_MAX_FIELD_NAME: Final = 128
#: ``Retry-After`` when Flow names none or nonsense (seconds), and the longest passed on.
_RETRY_DEFAULT: Final = 60
_RETRY_MAX: Final = 24 * 3600

FieldErrors = tuple[Mapping[str, object], ...]


@dataclass(frozen=True, slots=True)
class FlowRefusal:
    """What Studio takes from a refusal of Flow: its own reason, never Flow's text."""

    #: Flow's code when it is one of :data:`FLOW_REASONS` or a "done" code.
    code: str | None
    reason: str | None
    retry_after: int | None = None
    fields: FieldErrors = ()


def _bound(value: Any) -> int | float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def _field_errors(errors: Any, names: Collection[str]) -> FieldErrors:
    """At most 50 ``{field, rule, min?, max?}`` with names of ``names`` only.

    A rule about the whole input, or about a field the caller did not name,
    comes with an empty ``field``: the person learns what is wrong, the app
    learns no name it does not know.
    """
    if not isinstance(errors, list):
        return ()
    found: list[Mapping[str, object]] = []
    for item in errors:
        if len(found) == _MAX_FIELD_ERRORS:
            break
        rule = item.get("rule") if isinstance(item, dict) else None
        if not isinstance(rule, str) or rule not in _RULES:
            continue
        name = item.get("field")
        known = isinstance(name, str) and len(name) <= _MAX_FIELD_NAME and name in names
        entry: dict[str, object] = {"field": name if known else "", "rule": rule}
        for bound in ("min", "max"):
            value = _bound(item.get(bound))
            if value is not None:
                entry[bound] = value
        if entry not in found:
            found.append(entry)
    return tuple(found)


def _retry_after(response: httpx.Response) -> int:
    raw = response.headers.get("retry-after", "").strip()
    if not re.fullmatch(r"[0-9]{1,9}", raw):
        return _RETRY_DEFAULT
    return min(max(int(raw), 1), _RETRY_MAX)


def read_refusal(response: httpx.Response, *, names: Collection[str] = ()) -> FlowRefusal:
    """Flow's refusal reduced to Studio's reason (``names``: fields the caller knows)."""
    try:
        body = response.json() if len(response.content) <= _MAX_ANSWER else None
    except ValueError:
        body = None
    raw = body.get("code") if isinstance(body, dict) else None
    code = raw if isinstance(raw, str) and (raw in FLOW_REASONS or raw in _DONE_CODES) else None
    if response.status_code == 401:  # noqa: PLR2004
        return FlowRefusal(code, _UNAUTHENTICATED)
    reason = None if code is None else FLOW_REASONS.get(code)
    return FlowRefusal(
        code,
        reason,
        retry_after=_retry_after(response) if reason == "flow_quota" else None,
        fields=_field_errors(body.get("errors"), names)
        if isinstance(body, dict) and response.status_code == 422  # noqa: PLR2004
        else (),
    )


Failure = Literal["not_assigned", "done", "voted", "invalid", "unavailable", "not_found", "refused"]


class FlowStepError(RuntimeError):
    """Flow refused or could not answer; ``kind`` says how, never with Flow's text.

    ``refused`` carries a reason of :data:`FLOW_REASONS`; ``invalid`` may carry
    the field errors.
    """

    def __init__(
        self,
        kind: Failure,
        detail: str = "",
        *,
        refusal: FlowRefusal | None = None,
    ) -> None:
        super().__init__(detail or kind)
        self.kind: Failure = kind
        self.refusal = refusal if refusal is not None else FlowRefusal(None, None)


@dataclass(frozen=True, slots=True)
class TaskRef:
    """The app a Flow step names, by id or slug, and the lowest release number, if any."""

    slug: str | None
    min_release: int | None
    app_id: str | None = None

    @classmethod
    def parse(cls, value: Any) -> TaskRef | None:
        """``<uuid>[:<n>]``, then ``<slug>[:<n>]``; anything else is not a Studio app."""
        if not isinstance(value, str):
            return None
        match = _ID_REF.fullmatch(value) or _SLUG_REF.fullmatch(value)
        if match is None:
            return None
        parts = match.groupdict()
        low = None if parts["min"] is None else int(parts["min"])
        if "id" in parts:
            return cls(None, low, str(parts["id"]).lower())
        return cls(parts["slug"], low)

    @property
    def ref(self) -> str:
        """The id or slug as the console uses it to open the app."""
        return self.app_id or self.slug or ""

    def names(self, *, app_id: str, slug: str) -> bool:
        """Whether this step is served by the app with ``app_id`` and ``slug``."""
        if self.app_id is not None:
            return self.app_id == app_id.lower()
        return self.slug == slug


@dataclass(frozen=True, slots=True)
class FlowTask:
    """A task as the app sees it (only the fields of Flow's answer listed here)."""

    task_id: str
    run_id: str
    workflow: str
    kind: Literal["approval", "form"]
    state: str
    title: str | None
    outcomes: tuple[str, ...]
    form: Mapping[str, Any] | None
    parameters: Any
    parameter_hash: str
    due_at: str | None
    app: TaskRef | None
    #: Votes the step needs for an outcome (1 unless the step says otherwise).
    quorum: int = 1

    @property
    def open(self) -> bool:
        """Whether the step still waits for a decision."""
        return self.state == "open"

    def context(self) -> dict[str, Any]:
        """What ``task.context`` hands to the app (read only)."""
        return {
            "task_id": self.task_id,
            "run_id": self.run_id,
            "workflow": self.workflow,
            "kind": self.kind,
            "state": self.state,
            "title": self.title,
            "outcomes": list(self.outcomes),
            "form": None if self.form is None else dict(self.form),
            "input": step_input(self.parameters),
            "due_at": self.due_at,
        }


#: Settings of a Flow step. They name people, deadlines and other modules; an app
#: needs none of them (what it needs has a member of its own in ``context``).
_STEP_SETTINGS: Final = frozenset(
    {"assignees", "escalation", "quorum", "outcomes", "due", "form", "studio_app"}
)


def step_input(parameters: Any) -> Any:
    """The business values of a step out of Flow's ``parameters``.

    Flow's planner hands out the evaluated configuration of the step. Its
    settings stay out. The values a workflow passes to the person are the
    initial values of the step's form; they are the input, together with any
    key that is not a setting (``value`` and ``problems`` of a review step, and
    whatever a step of an older Flow carried).
    """
    if not isinstance(parameters, dict):
        return parameters
    form = parameters.get("form")
    initial = form.get("initial") if isinstance(form, dict) else None
    values = dict(initial) if isinstance(initial, dict) else {}
    return values | {k: v for k, v in parameters.items() if k not in _STEP_SETTINGS}


def _text(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()[:_MAX_TEXT]
    return None


def _ascii_line(text: str) -> str:
    """``text`` folded to printable ASCII on one line ("Anträge" -> "Antraege")."""
    decomposed = unicodedata.normalize("NFKD", text.translate(_FOLD))
    kept = "".join(c for c in decomposed if not unicodedata.combining(c))
    return _SPACES.sub(" ", _NOT_PRINTABLE.sub(" ", kept)).strip()


def _shorten(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[: max(limit - len(_ELLIPSIS), 1)].rstrip() + _ELLIPSIS


def origin_label(name: str, *, slug: str, release_id: str | None = None) -> str:
    """The origin label Flow records for a start, signal or decision (FL-22).

    Flow's relay accepts one line of at most ``ORIGIN_MAX`` characters without
    control characters, and HTTP header values travel as ASCII. The app name
    is therefore folded to printable ASCII ("Anträge für Einkauf" ->
    "Antraege fuer Einkauf"); a name with nothing left gives the app's slug. A
    name that does not fit is shortened with "...", never the release id,
    which stays readable for the person checking who decided (STU-21-A5).
    """
    shown = _ascii_line(name) or _ascii_line(slug) or "app"
    if release_id is None:
        return _shorten(_ORIGIN_PREFIX + shown, ORIGIN_MAX)
    release = _ascii_line(release_id)
    room = ORIGIN_MAX - len(_ORIGIN_PREFIX) - len(" ()")
    release = _shorten(release, room - _ORIGIN_MIN_NAME)
    shown = _shorten(shown, room - len(release))
    return f"{_ORIGIN_PREFIX}{shown} ({release})"


def _id(value: Any, pattern: re.Pattern[str]) -> str | None:
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        return None
    text = str(value)
    return text if pattern.fullmatch(text) else None


def parse_task(document: Any) -> FlowTask | None:
    """Flow's ``GET /api/v1/tasks/{task}`` answer, or ``None`` when it does not fit."""
    if not isinstance(document, dict):
        return None
    task_id = _id(document.get("task"), _TASK_ID)
    run_id = _id(document.get("run_id"), _RUN_ID)
    workflow, state = _text(document.get("workflow")), _id(document.get("state"), _WORD)
    kind = document.get("kind")
    outcomes = document.get("outcomes")
    form = document.get("form")
    parameter_hash = document.get("parameter_hash")
    quorum = document.get("quorum")
    if (
        task_id is None
        or run_id is None
        or workflow is None
        or state is None
        or kind not in {"approval", "form"}
        or not isinstance(outcomes, list)
        or not all(isinstance(o, str) and _WORD.fullmatch(o) for o in outcomes)
        or not isinstance(parameter_hash, str)
        or not 1 <= len(parameter_hash) <= 256  # noqa: PLR2004
        or (form is not None and not isinstance(form, dict))
    ):
        return None
    return FlowTask(
        task_id=task_id,
        run_id=run_id,
        workflow=workflow,
        kind=kind,
        state=state,
        title=_text(document.get("title")),
        outcomes=tuple(outcomes),
        form=form,
        parameters=document.get("parameters"),
        parameter_hash=parameter_hash,
        due_at=_text(document.get("due_at")),
        app=TaskRef.parse(document.get("app_ref")),
        quorum=quorum if isinstance(quorum, int) and quorum > 1 else 1,
    )


#: Flow run states that still move (S-17: "läuft").
_RUNNING = frozenset(
    {"queued", "running", "needs_reauth", "needs_review", "paused", "compensating"}
)
_APPROVED = frozenset({"approve", "approved", "accept", "accepted", "yes", "genehmigt"})
_REJECTED = frozenset({"reject", "rejected", "deny", "denied", "decline", "no", "abgelehnt"})


@dataclass(frozen=True, slots=True)
class FlowRun:
    """The state of a run the person started (S-17, STU-20-A5)."""

    run_id: str
    workflow: str
    started_by: str
    state: str
    status: Literal["running", "waiting", "approved", "rejected", "completed", "ended"]
    #: The word of the last decision (one of the step's outcomes), once made.
    decision: str | None = None
    #: The run's notes (Flow ADR 0187) as plain text, ``(name, text)``; only
    #: when Flow showed the caller the run's payload in full (ADR-0113).
    notes: tuple[tuple[str, str], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        """What ``flow.run`` hands to the app: no input, no output, no steps, no names."""
        found: dict[str, Any] = {"run_id": self.run_id, "state": self.state, "status": self.status}
        if self.decision is not None:
            found["decision"] = self.decision
        if self.notes:
            found["notes"] = dict(self.notes)
        return found


def _word(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    word = value.strip()
    return word if _WORD.fullmatch(word) else None


def _is_approval(step: Mapping[str, Any]) -> bool:
    """Whether ``step`` is an approval; a step without a type (older Flow) may be one."""
    kind = step.get("type")
    return not isinstance(kind, str) or kind.split("@", 1)[0] == "approval"


def _last_decision(document: Mapping[str, Any]) -> str | None:
    """The outcome of the last decided approval step, never who decided or why.

    Flow writes it as ``output.decision``, older versions as
    ``output.outcome``. A person who may not see the run's payload gets no
    output; the list ``decisions`` names the outcomes then.
    """
    steps = document.get("steps")
    for step in reversed(steps if isinstance(steps, list) else []):
        output = step.get("output") if isinstance(step, dict) and _is_approval(step) else None
        if isinstance(output, dict):
            word = _word(output.get("decision")) or _word(output.get("outcome"))
            if word is not None:
                return word
    votes = document.get("decisions")
    last = votes[-1] if isinstance(votes, list) and votes else None
    return _word(last.get("outcome")) if isinstance(last, dict) else None


def _notes(document: Mapping[str, Any]) -> tuple[tuple[str, str], ...]:
    """The run's notes as plain text, when Flow showed the payload in full.

    A redacted or withheld payload (another person's run, a restricted run)
    gives none. Names follow Flow's pattern, at most :data:`NOTES_MAX` notes of
    at most :data:`NOTE_MAX` characters each; control characters are dropped,
    the text is never markup.
    """
    notes = document.get("notes")
    if document.get("payload_view") != "full" or not isinstance(notes, dict):
        return ()
    found: list[tuple[str, str]] = []
    for name, value in list(notes.items())[:NOTES_MAX]:
        if not isinstance(name, str) or not _NOTE_NAME.fullmatch(name):
            continue
        if not isinstance(value, str):
            continue
        text = _CONTROL.sub("", value).strip()[:NOTE_MAX]
        if text:
            found.append((name, text))
    return tuple(found)


def parse_run(document: Any) -> FlowRun | None:
    """Flow's ``GET /api/v1/runs/{run}`` answer reduced to its state."""
    if not isinstance(document, dict):
        return None
    run_id = _id(document.get("run_id"), _RUN_ID)
    workflow = _text(document.get("workflow"))
    state = _id(document.get("state"), _WORD)
    started_by = document.get("started_by")
    if run_id is None or workflow is None or state is None or not isinstance(started_by, str):
        return None
    status: Literal["running", "waiting", "approved", "rejected", "completed", "ended"]
    # A run that waits may wait for the next approval: the earlier one says
    # nothing about the request yet.
    decision = None if state == "waiting" else _last_decision(document)
    meaning = None if decision is None else decision.lower()
    if state == "waiting":
        status = "waiting"
    elif state in _RUNNING:
        status = "running"
    elif state in {"succeeded", "failed"} and meaning in _REJECTED:
        # Many workflows end a rejected request with a failed end step.
        status = "rejected"
    elif state == "succeeded":
        status = "approved" if meaning in _APPROVED else "completed"
    else:
        status = "ended"
    return FlowRun(run_id, workflow, started_by, state, status, decision, _notes(document))


# ------------------------------------------------------------------ processes
#: Longest text a field takes in one line; longer ones get a text area.
_ONE_LINE: Final = 200
_MAX_PROCESSES: Final = 500
_MAX_LISTING: Final = 4 * 1024 * 1024
_MAX_FIELDS: Final = 50
_MAX_OPTIONS: Final = 200
_WORKFLOW = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
#: The names a workflow block may carry (``screens.v1.json``). A name outside it is
#: reported as unsupported, else the author's screens would be invalid.
_FIELD_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")


@dataclass(frozen=True, slots=True)
class FlowProcess:
    """A workflow the person may start, with the fields a form can offer."""

    workflow: str
    title: Mapping[str, str]
    description: Mapping[str, str] | None
    fields: tuple[Mapping[str, Any], ...] = field(default=())
    #: Required input names no form field of Studio fits; an optional one is left out.
    unsupported: tuple[str, ...] = field(default=())


def _both(value: Any) -> dict[str, str] | None:
    """A text in both languages; Flow's definitions carry one text for both."""
    if isinstance(value, dict):
        german, english = _text(value.get("de")), _text(value.get("en"))
        one = german or english
        return None if one is None else {"de": german or one, "en": english or one}
    text = _text(value)
    return None if text is None else {"de": text, "en": text}


def _field_type(  # noqa: PLR0911 - one exit per kind of field
    prop: Mapping[str, Any],
) -> tuple[str, list[str]] | None:
    """``(type, options)`` of one property of the input schema, or ``None``."""
    if prop.get("writeOnly") is True:
        return None  # a secret has no place in an app
    choices = prop.get("enum")
    kind = prop.get("type")
    if isinstance(kind, list):
        # ``[X, "null"]`` is an X that may be left empty; any other mix fits no field.
        kinds = [k for k in kind if k != "null"]
        kind = kinds[0] if len(kinds) == 1 else ""
        if isinstance(choices, list):
            choices = [c for c in choices if c is not None]
    if not isinstance(kind, str | None):
        return None
    if choices is not None:
        if (
            kind not in {None, "string"}
            or not isinstance(choices, list)
            or not 1 <= len(choices) <= _MAX_OPTIONS
            or not all(isinstance(c, str) and 1 <= len(c) <= _MAX_TEXT for c in choices)
        ):
            return None
        return "choice", list(dict.fromkeys(choices))
    if kind == "string":
        if prop.get("format") == "date":
            return "date", []
        longest = prop.get("maxLength")
        return ("longtext" if isinstance(longest, int) and longest > _ONE_LINE else "text"), []
    if kind in {"integer", "number"}:
        return "number", []
    return ("boolean", []) if kind == "boolean" else None


def _process_fields(schema: Any) -> tuple[tuple[Mapping[str, Any], ...], tuple[str, ...]]:
    properties = schema.get("properties") if isinstance(schema, dict) else None
    if not isinstance(properties, dict):
        return (), ()
    listed = schema.get("required")
    required = {r for r in listed if isinstance(r, str)} if isinstance(listed, list) else set()
    fields: list[Mapping[str, Any]] = []
    unsupported: list[str] = []
    for name, prop in properties.items():
        found = _field_type(prop) if isinstance(prop, dict) else None
        if found is None or not _FIELD_NAME.fullmatch(name) or len(fields) == _MAX_FIELDS:
            if name in required:
                unsupported.append(name[:_MAX_FIELD_NAME])
            continue
        kind, options = found
        fields.append(
            {
                "name": name,
                "type": kind,
                "label": _text(prop.get("title")) or name,
                "required": name in required,
                "options": options,
            }
        )
    # A required name the schema does not describe cannot be filled in either.
    unsupported += [r[:_MAX_FIELD_NAME] for r in sorted(required - set(properties))]
    return tuple(fields), tuple(unsupported[:_MAX_FIELDS])


def parse_processes(document: Any) -> tuple[FlowProcess, ...] | None:
    """Flow's listing of the workflows the person may start; ``None`` when it does not fit."""
    items = document.get("workflows") if isinstance(document, dict) else None
    if not isinstance(items, list) or len(items) > _MAX_PROCESSES:
        return None
    found: dict[str, FlowProcess] = {}
    for item in items:
        name = item.get("workflow") if isinstance(item, dict) else None
        if not isinstance(name, str) or not _WORKFLOW.fullmatch(name):
            continue
        fields, unsupported = _process_fields(item.get("input_schema"))
        found[name] = FlowProcess(
            workflow=name,
            title=_both(item.get("title")) or {"de": name, "en": name},
            description=_both(item.get("description")),
            fields=fields,
            unsupported=unsupported,
        )
    return tuple(sorted(found.values(), key=lambda p: (p.title["de"].casefold(), p.workflow)))


@dataclass(frozen=True, slots=True)
class FlowVote:
    """What Flow says about a decision it took: the step may need more votes."""

    decided: bool
    votes: int | None = None
    quorum: int | None = None


def _vote(response: httpx.Response) -> FlowVote:
    try:
        body = response.json() if len(response.content) <= _MAX_ANSWER else None
    except ValueError:
        body = None
    if not isinstance(body, dict) or body.get("decided") is not False:
        return FlowVote(decided=True)

    def count(name: str) -> int | None:
        value = body.get(name)
        whole = isinstance(value, int) and not isinstance(value, bool) and value >= 0
        return value if whole else None

    return FlowVote(decided=False, votes=count("votes"), quorum=count("quorum"))


def _form_names(task: FlowTask, fields: Mapping[str, Any] | None) -> set[str]:
    """Field names the app may hear about: what it sent and what the step's form has."""
    properties = task.form.get("properties") if task.form is not None else None
    known = set(properties) if isinstance(properties, dict) else set()
    return known | set(fields or {})


class FlowSteps:
    """Flow's task and run routes for Studio apps, as the person."""

    def __init__(
        self,
        http: httpx.AsyncClient,
        config: FlowTasksConfig | None | Callable[[], FlowTasksConfig | None],
    ) -> None:
        self._http = http
        #: A callable is asked on every use: the platform catalog may offer Flow
        #: later or no longer, without a restart of the gateway.
        self._source = config

    @property
    def _config(self) -> FlowTasksConfig | None:
        return self._source() if callable(self._source) else self._source

    @property
    def config(self) -> FlowTasksConfig | None:
        """Where Flow is right now, or ``None``."""
        return self._config

    @property
    def enabled(self) -> bool:
        """Whether Flow's relay and its token exchange are configured."""
        return self._config is not None

    @property
    def exchange(self) -> Any:
        """Token-exchange settings for Flow's audience."""
        config = self._config
        return None if config is None else config.exchange

    def _url(self, path: str) -> str:
        config = self._config
        if config is None:
            raise FlowStepError("unavailable", "flow not configured")
        return config.api_url.rstrip("/") + path

    async def _send(
        self, method: str, url: str, *, token: str, headers: Mapping[str, str], body: Any = None
    ) -> httpx.Response:
        try:
            return await self._http.request(
                method,
                url,
                content=None
                if body is None
                else json.dumps(body, separators=(",", ":"), ensure_ascii=False).encode("utf-8"),
                headers={
                    "Authorization": f"Bearer {token}",
                    "Accept": "application/json",
                    **correlation_headers(current_correlation_id()),
                    **({} if body is None else {"Content-Type": "application/json"}),
                    **headers,
                },
                timeout=_TIMEOUT,
                follow_redirects=False,
            )
        except httpx.HTTPError as exc:
            _LOG.info("flow unreachable: %s", type(exc).__name__)
            raise FlowStepError("unavailable", type(exc).__name__) from exc

    @staticmethod
    def _check_sign_in(response: httpx.Response) -> None:
        if response.status_code == 401:  # noqa: PLR2004
            _LOG.info("flow did not accept the person's token")
            raise FlowStepError("refused", "status 401", refusal=read_refusal(response))

    async def processes(self, *, token: str, request_id: str) -> tuple[FlowProcess, ...]:
        """The workflows the person may start, by Flow's own rule of a start."""
        response = await self._send(
            "GET",
            # The relay forwards exactly this query.
            self._url("/api/v1/workflows?startable=true&channel=studio"),
            token=token,
            headers={"X-Request-Id": request_id},
        )
        self._check_sign_in(response)
        document: Any = None
        if response.status_code == 200 and len(response.content) <= _MAX_LISTING:  # noqa: PLR2004
            try:
                document = response.json()
            except ValueError:
                document = None
        found = parse_processes(document)
        if found is None:
            _LOG.info("flow processes unavailable: status %s", response.status_code)
            raise FlowStepError("unavailable", f"status {response.status_code}")
        return found

    async def task(self, task_id: str, *, token: str, request_id: str) -> FlowTask:
        """The task, if Flow says the person is an assignee."""
        if not _TASK_ID.fullmatch(task_id):
            raise FlowStepError("invalid", "task id")
        response = await self._send(
            "GET",
            self._url(f"/api/v1/tasks/{task_id}"),
            token=token,
            headers={"X-Request-Id": request_id},
        )
        if response.status_code in {403, 404}:
            # Flow answers both alike for tasks of others (SE-10).
            raise FlowStepError("not_assigned", f"status {response.status_code}")
        self._check_sign_in(response)
        if response.status_code != 200:  # noqa: PLR2004
            _LOG.info("flow task unavailable: status %s", response.status_code)
            raise FlowStepError("unavailable", f"status {response.status_code}")
        try:
            task = parse_task(response.json() if len(response.content) <= _MAX_ANSWER else None)
        except ValueError:
            task = None
        if task is None or task.task_id != task_id:
            _LOG.info("flow task unavailable: answer does not fit")
            raise FlowStepError("unavailable", "answer does not fit")
        return task

    async def complete(  # noqa: PLR0913 - the parts of one decision
        self,
        task: FlowTask,
        *,
        token: str,
        decision: str | None,
        fields: Mapping[str, Any] | None,
        origin: str,
        request_id: str,
        call_key: str,
    ) -> FlowVote:
        """Send the decision, with the form if there is one, or the form alone, once.

        Flow lets a step go on with its first outcome when only the form comes.

        ``call_key`` names this one attempt: the same call sent twice repeats
        its key, a new attempt of the person never does.
        """
        if decision is not None:
            path = f"/api/v1/tasks/{task.task_id}/decision"
            body: dict[str, Any] = {"outcome": decision, "parameter_hash": task.parameter_hash}
            if fields is not None:
                body["form"] = dict(fields)
        else:
            path = f"/api/v1/tasks/{task.task_id}/form"
            body = {"form": dict(fields or {}), "parameter_hash": task.parameter_hash}
        response = await self._send(
            "POST",
            self._url(path),
            token=token,
            body=body,
            headers={
                "Idempotency-Key": f"{IDEMPOTENCY_PREFIX}{task.task_id}-{call_key}",
                "X-Papaia-Origin-Label": origin,
                "X-Request-Id": request_id,
            },
        )
        if response.status_code == 200:  # noqa: PLR2004
            if response.headers.get("idempotency-replayed", "").lower() == "true":
                # Flow answered a repeat of the same decision: it was sent before.
                raise FlowStepError("done" if _vote(response).decided else "voted", "replayed")
            return _vote(response)
        refusal = read_refusal(response, names=_form_names(task, fields))
        _LOG.info(
            "flow refused the decision: status %s code %s", response.status_code, refusal.code
        )
        if refusal.code in _DONE_CODES:
            # The task was read a moment ago. One that needs several votes stays
            # open after the vote of one person, and says so.
            voted = refusal.code == _VOTED_CODE and task.open and task.quorum > 1
            raise FlowStepError("voted" if voted else "done", refusal.code or "")
        if refusal.reason is not None:
            raise FlowStepError("refused", refusal.reason, refusal=refusal)
        if response.status_code in {403, 404}:
            raise FlowStepError("not_assigned", f"status {response.status_code}")
        if response.status_code in {400, 409, 422}:
            raise FlowStepError("invalid", f"status {response.status_code}", refusal=refusal)
        raise FlowStepError("unavailable", f"status {response.status_code}")

    async def run(self, base_url: str, run_id: str, *, token: str, request_id: str) -> FlowRun:
        """The state of one run, read as the person."""
        if not _RUN_ID.fullmatch(run_id):
            raise FlowStepError("invalid", "run id")
        response = await self._send(
            "GET",
            base_url.rstrip("/") + f"/api/v1/runs/{run_id}",
            token=token,
            headers={"X-Request-Id": request_id},
        )
        if response.status_code in {403, 404}:
            raise FlowStepError("not_found", f"status {response.status_code}")
        self._check_sign_in(response)
        if response.status_code != 200:  # noqa: PLR2004
            raise FlowStepError("unavailable", f"status {response.status_code}")
        try:
            run = parse_run(response.json() if len(response.content) <= _MAX_ANSWER else None)
        except ValueError:
            run = None
        if run is None:
            raise FlowStepError("not_found", "answer does not fit")
        return run
