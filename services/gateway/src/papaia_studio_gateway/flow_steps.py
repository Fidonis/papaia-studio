"""Studio apps as form or approval steps of papaia Flow runs (S-18, ADR-0077).

A Flow step that a Studio app serves names the app in its task (``app_ref``):
the app's slug, optionally followed by ``:<n>``, the lowest release number
that may serve the step. Everything here talks to Flow's module relay with the
person's token exchanged for Flow's audience; Flow checks the assignment on
every request, the gateway never decides it.

* ``GET /api/v1/tasks/{task}``: the task with what the app shows (read
  strictly: only the fields below reach the app, ``parameters`` as the
  read-only input of the step);
* ``POST /api/v1/tasks/{task}/decision`` (approval) or ``/form`` (form step),
  with ``Idempotency-Key: studio-task-<task>``: Flow keeps one answer per key
  and person for 24 h and marks a repeat with ``Idempotency-Replayed: true``,
  so a second submission (second tab, resend) is reported as already done;
* ``GET /api/v1/runs/{run}``: the state of a run the person started (S-17).

Answers of Flow are never logged; only status codes and reason codes are.
"""

from __future__ import annotations

import json
import logging
import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

import httpx

__all__ = [
    "FlowTasksConfig",
    "IDEMPOTENCY_PREFIX",
    "ORIGIN_MAX",
    "RUN_ID_PATTERN",
    "TASK_ID_PATTERN",
    "FlowRun",
    "FlowStepError",
    "FlowSteps",
    "FlowTask",
    "TaskRef",
    "origin_label",
    "parse_run",
    "parse_task",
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
_REF = re.compile(r"^(?P<slug>[a-z0-9-]{3,40})(?::(?P<min>[0-9]{1,6}))?$")
_WORD = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")
_TIMEOUT = 10.0
_MAX_ANSWER = 256 * 1024
_MAX_TEXT = 300
IDEMPOTENCY_PREFIX = "studio-task-"
#: Flow's error codes meaning "this task is decided or closed already".
_DONE_CODES = frozenset(
    {
        "FLOW-APPROVAL-ALREADY-DECIDED",
        "FLOW-APPROVAL-NOT-OPEN",
        "FLOW-API-IDEMPOTENCY-KEY-REUSED",
        "FLOW-API-IDEMPOTENCY-IN-PROGRESS",
    }
)

Failure = Literal["not_assigned", "done", "invalid", "unavailable", "not_found"]


class FlowStepError(RuntimeError):
    """Flow refused or could not answer; ``kind`` says how, never with Flow's text."""

    def __init__(self, kind: Failure, detail: str = "") -> None:
        super().__init__(detail or kind)
        self.kind: Failure = kind


@dataclass(frozen=True, slots=True)
class TaskRef:
    """The app a Flow step names: slug and the lowest release number, if any."""

    slug: str
    min_release: int | None

    @classmethod
    def parse(cls, value: Any) -> TaskRef | None:
        """``<slug>`` or ``<slug>:<number>``; anything else is not a Studio app."""
        if not isinstance(value, str):
            return None
        match = _REF.fullmatch(value)
        if match is None:
            return None
        low = match.group("min")
        return cls(match.group("slug"), None if low is None else int(low))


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
            "input": self.parameters,
            "due_at": self.due_at,
        }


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

    def to_dict(self) -> dict[str, Any]:
        """What ``flow.run`` hands to the app: no input, no output, no steps."""
        return {"run_id": self.run_id, "state": self.state, "status": self.status}


def _last_outcome(steps: Any) -> str | None:
    if not isinstance(steps, list):
        return None
    for step in reversed(steps):
        output = step.get("output") if isinstance(step, dict) else None
        outcome = output.get("outcome") if isinstance(output, dict) else None
        if isinstance(outcome, str):
            return outcome.strip().lower()
    return None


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
    if state == "waiting":
        status = "waiting"
    elif state in _RUNNING:
        status = "running"
    elif state == "succeeded":
        outcome = _last_outcome(document.get("steps"))
        status = (
            "approved"
            if outcome in _APPROVED
            else "rejected"
            if outcome in _REJECTED
            else "completed"
        )
    else:
        status = "ended"
    return FlowRun(run_id, workflow, started_by, state, status)


def _code(response: httpx.Response) -> str | None:
    try:
        body = response.json() if len(response.content) <= _MAX_ANSWER else None
    except ValueError:
        return None
    code = body.get("code") if isinstance(body, dict) else None
    return code if isinstance(code, str) else None


class FlowSteps:
    """Flow's task and run routes for Studio apps, as the person."""

    def __init__(self, http: httpx.AsyncClient, config: FlowTasksConfig | None) -> None:
        self._http = http
        self._config = config

    @property
    def enabled(self) -> bool:
        """Whether Flow's relay and its token exchange are configured."""
        return self._config is not None

    @property
    def exchange(self) -> Any:
        """Token-exchange settings for Flow's audience."""
        return None if self._config is None else self._config.exchange

    def _url(self, path: str) -> str:
        if self._config is None:
            raise FlowStepError("unavailable", "flow not configured")
        return self._config.api_url.rstrip("/") + path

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
                    **({} if body is None else {"Content-Type": "application/json"}),
                    **headers,
                },
                timeout=_TIMEOUT,
                follow_redirects=False,
            )
        except httpx.HTTPError as exc:
            _LOG.info("flow unreachable: %s", type(exc).__name__)
            raise FlowStepError("unavailable", type(exc).__name__) from exc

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
    ) -> None:
        """Send the decision (approval) or the form (form step) once."""
        if task.kind == "approval":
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
                "Idempotency-Key": IDEMPOTENCY_PREFIX + task.task_id,
                "X-Papaia-Origin-Label": origin,
                "X-Request-Id": request_id,
            },
        )
        if response.status_code == 200:  # noqa: PLR2004
            if response.headers.get("idempotency-replayed", "").lower() == "true":
                # Flow answered a repeat of the same decision: it was sent before.
                raise FlowStepError("done", "replayed")
            return
        code = _code(response)
        _LOG.info("flow refused the decision: status %s", response.status_code)
        if code in _DONE_CODES:
            raise FlowStepError("done", code or "")
        if response.status_code in {403, 404}:
            raise FlowStepError("not_assigned", f"status {response.status_code}")
        if response.status_code in {400, 409, 422}:
            raise FlowStepError("invalid", code or f"status {response.status_code}")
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
        if response.status_code != 200:  # noqa: PLR2004
            raise FlowStepError("unavailable", f"status {response.status_code}")
        try:
            run = parse_run(response.json() if len(response.content) <= _MAX_ANSWER else None)
        except ValueError:
            run = None
        if run is None:
            raise FlowStepError("not_found", "answer does not fit")
        return run
