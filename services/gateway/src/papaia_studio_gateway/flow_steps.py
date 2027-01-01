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
  person may start (ADR-0092);
* ``GET /api/v1/studio-apps/{app}/workflows`` and
  ``GET /api/v1/catalog-operations/studio.api/assign_entry/workflows``: the
  workflows the person may see that use an app (ADR-0123, Flow ADR 0234);
* ``POST /api/v1/workflow-requests`` and ``GET /api/v1/me/workflow-requests``:
  the person asks for a workflow and reads what became of it (ADR-0123, Flow
  ADR 0235).

A Flow without these routes (before 0.5) answers them with ``404`` or
``405``; that is :class:`FlowStepError` of the kind ``unsupported``, and the
console keeps its earlier way.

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
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any, Final, Literal

import httpx
from papaia_kit.correlation import correlation_headers

from papaia_studio_gateway.correlation import current_correlation_id

__all__ = [
    "FLOW_REASONS",
    "REQUEST_DESCRIPTION_MAX",
    "REQUEST_STATES",
    "REQUEST_TITLE_MAX",
    "WAIT_KINDS",
    "ASSIGN_OPERATION",
    "FlowAppUse",
    "FlowReference",
    "FlowWorkflowRequest",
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
    "WaitingStep",
    "app_path",
    "app_uses",
    "origin_label",
    "parse_processes",
    "parse_references",
    "parse_requests",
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
#: Answers of a Flow that does not offer a route: the relay forwards no such path.
_UNSUPPORTED: Final = frozenset({404, 405, 501})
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
    "FLOW-REQUEST-INVALID": "flow_request_invalid",
    "FLOW-REQUEST-LIMIT": "flow_request_limit",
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


Failure = Literal[
    "not_assigned", "done", "voted", "invalid", "unavailable", "not_found", "refused", "unsupported"
]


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


#: What a waiting run waits for (Flow ADR 0236); a later kind is ``other``.
WAIT_KINDS: Final = frozenset({"approval", "form", "signal", "timer", "retry", "other"})
#: Longest title of a waiting step Flow sends (one line).
_STEP_TITLE_MAX: Final = 120
#: Start of a Flow expression; a step title holding one is a template, not a name.
_EXPRESSION: Final = "${"


@dataclass(frozen=True, slots=True)
class WaitingStep:
    """The step a waiting run waits at, as a person reads it (Flow ADR 0236).

    The display name of the step in the workflow's version and what it waits
    for; metadata of the version, never a value of the run.
    """

    title: str
    kind: str

    def to_dict(self) -> dict[str, str]:
        """JSON form for an app."""
        return {"title": self.title, "kind": self.kind}


def _one_line(value: Any, limit: int) -> str | None:
    """``value`` as one line of plain text without control characters, or ``None``."""
    if not isinstance(value, str):
        return None
    text = _SPACES.sub(" ", _CONTROL.sub(" ", value)).strip()[:limit].rstrip()
    return text or None


def _waiting_step(value: Any) -> WaitingStep | None:
    """Flow's ``waiting_step``; anything that does not fit is no step (an older Flow)."""
    if not isinstance(value, dict):
        return None
    title = _one_line(value.get("title"), _STEP_TITLE_MAX)
    if title is None or _EXPRESSION in title:
        # A title written as a template ("Done: ${trigger.data.customer}") comes
        # unrendered; the app then says what the run waits for in its own words.
        return None
    kind = value.get("kind")
    return WaitingStep(title, kind if isinstance(kind, str) and kind in WAIT_KINDS else "other")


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
    #: The step the run waits at, while it waits and Flow names it (ADR-0123).
    waiting_step: WaitingStep | None = None

    def extras(self) -> dict[str, Any]:
        """The notes and the waiting step, where there are any."""
        found: dict[str, Any] = {}
        if self.notes:
            found["notes"] = dict(self.notes)
        if self.waiting_step is not None:
            found["waiting_step"] = self.waiting_step.to_dict()
        return found

    def to_dict(self) -> dict[str, Any]:
        """What ``flow.run`` hands to the app: no input, no output, no steps, no person.

        The title of the waiting step is the only text of the workflow: it is
        part of the version, not of the run (Flow ADR 0236).
        """
        found: dict[str, Any] = {"run_id": self.run_id, "state": self.state, "status": self.status}
        if self.decision is not None:
            found["decision"] = self.decision
        return found | self.extras()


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
    waiting = _waiting_step(document.get("waiting_step")) if status == "waiting" else None
    return FlowRun(run_id, workflow, started_by, state, status, decision, _notes(document), waiting)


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


# ------------------------------------------------------------------ references
#: The operation of Studio's catalog entry a run assigns entries with (ADR-0113).
ASSIGN_OPERATION: Final = "/api/v1/catalog-operations/studio.api/assign_entry/workflows"
#: Flow answers at most 200 workflows per call and says when there are more.
_MAX_REFERENCES: Final = 200
_REFERENCE_STATUS: Final = frozenset(
    {"draft", "in_review", "approved", "active", "rejected", "archived"}
)
#: An app as a step names it (Flow's ``APP_REF_PATTERN``).
_APP_REF = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_SLUG = re.compile(r"^[a-z0-9-]{3,40}$")
_REFERENCE_TITLE_MAX: Final = 200


@dataclass(frozen=True, slots=True)
class FlowReference:
    """One workflow of Flow's answer "which workflows use this" (Flow ADR 0234).

    ``steps`` holds, per referencing step, how it refers (``studio_app`` or
    ``operation``) and the app a step of the operation fixes (``None``: the app
    comes from the run).
    """

    workflow: str
    title: str
    status: str
    has_active: bool
    steps: tuple[tuple[str, str | None], ...]


def parse_references(document: Any) -> tuple[tuple[FlowReference, ...], bool] | None:
    """Flow's answer of a reference route, or ``None`` when it does not fit."""
    items = document.get("workflows") if isinstance(document, dict) else None
    truncated = document.get("truncated") if isinstance(document, dict) else None
    if not isinstance(items, list) or len(items) > _MAX_REFERENCES:
        return None
    found: list[FlowReference] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        name = item.get("workflow")
        status = item.get("status")
        steps = item.get("steps")
        if (
            not isinstance(name, str)
            or not _WORKFLOW.fullmatch(name)
            or status not in _REFERENCE_STATUS
            or not isinstance(steps, list)
        ):
            continue
        refs: list[tuple[str, str | None]] = []
        for step in steps:
            via = step.get("via") if isinstance(step, dict) else None
            if via not in {"studio_app", "operation"}:
                continue
            app = step.get("app")
            fixed = app if isinstance(app, str) and _APP_REF.fullmatch(app) else None
            refs.append((str(via), fixed))
        if refs:
            found.append(
                FlowReference(
                    workflow=name,
                    title=_one_line(item.get("title"), _REFERENCE_TITLE_MAX) or name,
                    status=str(status),
                    has_active=item.get("has_active") is True,
                    steps=tuple(refs),
                )
            )
    return tuple(found), truncated is True


def app_path(ref: str) -> str:
    """Flow's route of the workflows with a step the app ``ref`` (id or slug) serves."""
    if not (_UUID.fullmatch(ref) or _SLUG.fullmatch(ref)):
        raise FlowStepError("invalid", "app")
    return f"/api/v1/studio-apps/{ref}/workflows"


@dataclass(frozen=True, slots=True)
class FlowAppUse:
    """A workflow the person may see that uses one app (ADR-0123).

    ``serves_step``: a step of it is served by the app (``task.context``);
    ``assigns``: a step assigns entries of the app (``fixed``) or of an app the
    run names only while it runs (``run``); ``None``: it does not assign.
    """

    workflow: str
    title: str
    status: str
    has_active: bool
    serves_step: bool
    assigns: Literal["fixed", "run"] | None

    def to_dict(self) -> dict[str, Any]:
        """JSON form for the console."""
        return {
            "workflow": self.workflow,
            "title": self.title,
            "status": self.status,
            "has_active": self.has_active,
            "serves_step": self.serves_step,
            "assigns": self.assigns,
        }


def app_uses(
    references: Iterable[FlowReference], *, app_id: str, slug: str, assigns: bool
) -> tuple[FlowAppUse, ...]:
    """The workflows of ``references`` that use the app, one entry per workflow.

    A step of the operation counts when it fixes this app, by id or slug, or
    when the app comes from the run and the app has entries to assign
    (``assigns``); a step that fixes another app does not.
    """
    names = {app_id.lower(), slug}
    found: dict[str, FlowAppUse] = {}
    for ref in references:
        serves = False
        fixed = False
        run = False
        for via, app in ref.steps:
            if via == "studio_app":
                serves = True
            elif app is None:
                run = run or assigns
            elif app in names or app.lower() in names:
                fixed = True
        if not (serves or fixed or run):
            continue
        before = found.get(ref.workflow)
        serves = serves or (before is not None and before.serves_step)
        fixed = fixed or (before is not None and before.assigns == "fixed")
        run = run or (before is not None and before.assigns == "run")
        # Every answer reads the same version of a workflow; the first one names it.
        named = ref if before is None else before
        found[ref.workflow] = FlowAppUse(
            workflow=ref.workflow,
            title=named.title,
            status=named.status,
            has_active=named.has_active,
            serves_step=serves,
            assigns="fixed" if fixed else ("run" if run else None),
        )
    return tuple(sorted(found.values(), key=lambda u: (u.title.casefold(), u.workflow)))


# ------------------------------------------------------------------ requests
#: Limits of a request for a workflow (Flow ADR 0235).
REQUEST_TITLE_MAX: Final = 200
REQUEST_DESCRIPTION_MAX: Final = 4000
_REQUEST_REASON_MAX: Final = 500
_MAX_REQUESTS: Final = 200
REQUEST_STATES: Final = ("open", "accepted", "declined", "done")
_REQUEST_ID = re.compile(r"^[0-9]{1,18}$")
_TIMESTAMP = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9:.]+(?:Z|[+-][0-9]{2}:[0-9]{2})$")


def _timestamp(value: Any) -> str | None:
    return value if isinstance(value, str) and _TIMESTAMP.fullmatch(value) else None


def _plain_text(value: Any, limit: int) -> str:
    """A text of several lines without control characters (tabs and breaks stay)."""
    if not isinstance(value, str):
        return ""
    return _CONTROL.sub("", value).strip()[:limit]


@dataclass(frozen=True, slots=True)
class FlowWorkflowRequest:
    """One of the person's own requests for a workflow (Flow ADR 0235).

    ``workflow`` is the one that answers a ``done`` request, as ``(name,
    title)``, only when the person may see it. Who decided is never named.
    """

    request_id: str
    title: str
    description: str
    app_ref: str | None
    state: str
    reason: str | None
    workflow: tuple[str, str] | None
    created_at: str | None
    decided_at: str | None

    def to_dict(self) -> dict[str, Any]:
        """JSON form for the console."""
        return {
            "id": self.request_id,
            "title": self.title,
            "description": self.description,
            "app_id": self.app_ref,
            "state": self.state,
            "reason": self.reason,
            "workflow": None
            if self.workflow is None
            else {"name": self.workflow[0], "title": self.workflow[1]},
            "created_at": self.created_at,
            "decided_at": self.decided_at,
        }


def _request(item: Any) -> FlowWorkflowRequest | None:
    if not isinstance(item, dict):
        return None
    request_id = _id(item.get("id"), _REQUEST_ID)
    title = _one_line(item.get("title"), REQUEST_TITLE_MAX)
    state = item.get("state")
    if request_id is None or title is None or state not in REQUEST_STATES:
        return None
    app = item.get("app_ref")
    linked = item.get("workflow")
    workflow: tuple[str, str] | None = None
    if isinstance(linked, dict):
        name = linked.get("name")
        if isinstance(name, str) and _WORKFLOW.fullmatch(name):
            workflow = (name, _one_line(linked.get("title"), _REFERENCE_TITLE_MAX) or name)
    return FlowWorkflowRequest(
        request_id=request_id,
        title=title,
        description=_plain_text(item.get("description"), REQUEST_DESCRIPTION_MAX),
        app_ref=app if isinstance(app, str) and _APP_REF.fullmatch(app) else None,
        state=str(state),
        reason=_plain_text(item.get("reason"), _REQUEST_REASON_MAX) or None,
        workflow=workflow,
        created_at=_timestamp(item.get("created_at")),
        decided_at=_timestamp(item.get("decided_at")),
    )


def parse_requests(document: Any) -> tuple[tuple[FlowWorkflowRequest, ...], int] | None:
    """Flow's ``GET /api/v1/me/workflow-requests``, or ``None`` when it does not fit."""
    items = document.get("requests") if isinstance(document, dict) else None
    if not isinstance(items, list) or len(items) > _MAX_REQUESTS:
        return None
    limit = document.get("open_max") if isinstance(document, dict) else None
    open_max = limit if isinstance(limit, int) and not isinstance(limit, bool) and limit > 0 else 0
    found = (_request(item) for item in items)
    return tuple(r for r in found if r is not None), open_max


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

    async def _read(self, path: str, *, token: str, request_id: str) -> Any:
        """A reading route added in Flow 0.5: its JSON, or :class:`FlowStepError`."""
        response = await self._send(
            "GET", self._url(path), token=token, headers={"X-Request-Id": request_id}
        )
        self._check_sign_in(response)
        if response.status_code in _UNSUPPORTED:
            # The relay of an older Flow forwards no such route.
            raise FlowStepError("unsupported", f"status {response.status_code}")
        if response.status_code != 200 or len(response.content) > _MAX_LISTING:  # noqa: PLR2004
            _LOG.info("flow answer unavailable: status %s", response.status_code)
            raise FlowStepError("unavailable", f"status {response.status_code}")
        try:
            return response.json()
        except ValueError as exc:
            raise FlowStepError("unavailable", "not json") from exc

    async def references(
        self, path: str, *, token: str, request_id: str
    ) -> tuple[tuple[FlowReference, ...], bool]:
        """The workflows the person may see behind one reference route (Flow ADR 0234)."""
        found = parse_references(await self._read(path, token=token, request_id=request_id))
        if found is None:
            _LOG.info("flow references unavailable: answer does not fit")
            raise FlowStepError("unavailable", "answer does not fit")
        return found

    async def my_requests(
        self, *, token: str, request_id: str
    ) -> tuple[tuple[FlowWorkflowRequest, ...], int]:
        """The person's own requests for workflows, newest first (Flow ADR 0235)."""
        found = parse_requests(
            await self._read("/api/v1/me/workflow-requests", token=token, request_id=request_id)
        )
        if found is None:
            _LOG.info("flow requests unavailable: answer does not fit")
            raise FlowStepError("unavailable", "answer does not fit")
        return found

    async def submit_request(  # noqa: PLR0913 - the parts of one request
        self,
        *,
        title: str,
        description: str,
        app_ref: str | None,
        origin: str,
        key: str,
        token: str,
        request_id: str,
    ) -> tuple[str, str]:
        """Ask for a workflow as the person; ``(id, state)`` of the request.

        ``key`` names this one attempt: sent twice, Flow answers with the
        request of the first call.
        """
        body: dict[str, Any] = {"title": title}
        if description:
            body["description"] = description
        if app_ref is not None:
            body["app_ref"] = app_ref
        response = await self._send(
            "POST",
            self._url("/api/v1/workflow-requests"),
            token=token,
            body=body,
            headers={
                "Idempotency-Key": key,
                "X-Papaia-Origin-Label": origin,
                "X-Request-Id": request_id,
            },
        )
        self._check_sign_in(response)
        if response.status_code in _UNSUPPORTED:
            raise FlowStepError("unsupported", f"status {response.status_code}")
        if response.status_code in {200, 201}:
            try:
                answer = response.json() if len(response.content) <= _MAX_ANSWER else None
            except ValueError:
                answer = None
            found = _id(answer.get("id"), _REQUEST_ID) if isinstance(answer, dict) else None
            state = answer.get("state") if isinstance(answer, dict) else None
            if found is None or state not in REQUEST_STATES:
                raise FlowStepError("unavailable", "answer does not fit")
            return found, str(state)
        refusal = read_refusal(response)
        _LOG.info("flow refused the request: status %s code %s", response.status_code, refusal.code)
        if refusal.reason is not None:
            raise FlowStepError("refused", refusal.reason, refusal=refusal)
        if response.status_code in {400, 409, 422}:
            raise FlowStepError("invalid", f"status {response.status_code}", refusal=refusal)
        raise FlowStepError("unavailable", f"status {response.status_code}")
