"""papaia Flow as Studio meets it, for the suite test overlay (docker-compose.suite-test.yml).

Stands in for Flow's module relay and the API behind it, with the shapes of
Flow's released contract (``contract/relay-routes.yaml``, docs/contracts/studio-flow.md):

* only the relay's routes and exactly their queries, everything else 404;
* a person token of the identity provider for the audience ``flow`` alone,
  from the client ``papaia-studio-gateway``, else 401 or 403;
* problem documents with a code. Their text is a marker no person may ever
  read in Studio (:data:`FOREIGN_TEXT`);
* four workflows of its own: an order, a driver's order and a delivery note, each
  with an approval step that a Studio app serves, and a travel request nobody
  has enabled for apps yet;
* the example workflows of the guide (``docs/guides/examples/flow-*.yaml``,
  ``SUITE_EXAMPLES``) under their own names, so that the app templates find the
  targets they hand over to: ``driver-orders``, ``driver-order-done`` (the
  confirmation "done" of an assigned order, ADR-0113) and ``delivery-note``.
  Their approval step is served by the same app; a decided run gives the person
  who started it the workflow's ``notes`` (Flow ADR 0187);
* a start with a known key and the same request answers with the first run, with
  another request it is refused.

Unlike Flow it checks the signature itself, keeps everything in memory and
knows one approver, whatever group a step names. Whoever starts a run may not
decide it. Test use only.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

import httpx
import jwt
import uvicorn
import yaml
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
log = logging.getLogger("suite-double")

ISSUER = os.environ["SUITE_IDP_ISSUER"]
JWKS_URL = ISSUER + "/protocol/openid-connect/certs"
#: Person who decides the approval step (``person_id``, the identity provider's user id).
APPROVER = os.environ["SUITE_APPROVER_ID"]
AUDIENCE = "flow"
CALLER = "papaia-studio-gateway"
#: What Flow writes into its answers for its own people; Studio never passes it on.
FOREIGN_TEXT = "FLOW-INTERNAL-TEXT"
#: The app that serves the approval step, as a short name.
STEP_APP = "suite-approval"
JWKS_REFRESH = 5.0
MAX_AMOUNT = 5000

ORDER: dict[str, Any] = {
    "workflow": "suite-order",
    "title": "Bestellung freigeben",
    "description": "Bestellungen gehen an den Einkauf und werden dort entschieden.",
    "input_schema": {
        "type": "object",
        "additionalProperties": False,
        "required": ["item", "amount", "kind"],
        "properties": {
            "item": {"type": "string", "maxLength": 80, "title": "Gegenstand"},
            "kind": {"type": "string", "enum": ["Kauf", "Miete"], "title": "Art"},
            "amount": {
                "type": "number",
                "minimum": 1,
                "maximum": MAX_AMOUNT,
                "title": "Betrag in Euro",
            },
            "needed_by": {"type": "string", "format": "date", "title": "Benötigt bis"},
        },
    },
    "digest": "sha256:" + "a" * 64,
    "version": 1,
}
#: The form of the approval step: it shows the order.
FORM: dict[str, Any] = {
    "type": "object",
    "properties": {"item": {"type": "string"}, "amount": {"type": "number"}},
}
#: An entry of an app that is handed over (ADR-0104): it carries the way back to the entry.
DRIVER_ORDER: dict[str, Any] = {
    "workflow": "suite-driver-order",
    "title": "Fahrauftrag freigeben",
    "description": None,
    "input_schema": {
        "type": "object",
        "additionalProperties": False,
        "required": ["customer", "pickup", "delivery", "due_on", "goods", "dangerous_goods"],
        "properties": {
            "customer": {"type": "string", "title": "Kunde"},
            "pickup": {"type": "string", "title": "Abholung"},
            "delivery": {"type": "string", "title": "Lieferung"},
            "due_on": {"type": "string", "format": "date", "title": "Termin"},
            "goods": {"type": "string", "title": "Ware"},
            "pallets": {"type": "integer", "minimum": 0, "maximum": 66, "title": "Paletten"},
            "dangerous_goods": {"type": "string", "enum": ["Ja", "Nein"], "title": "Gefahrgut"},
            "order_link": {"type": "string", "title": "Link zum Auftrag"},
        },
    },
    "digest": "sha256:" + "c" * 64,
    "version": 1,
}
#: A checked delivery note (ADR-0103, ADR-0104): result of the rules, way back to the pages.
DELIVERY_NOTE: dict[str, Any] = {
    "workflow": "suite-delivery-note",
    "title": "Lieferschein freigeben",
    "description": None,
    "input_schema": {
        "type": "object",
        "additionalProperties": False,
        "required": ["note_no", "dangerous_goods"],
        "properties": {
            "note_no": {"type": "string", "title": "Lieferschein-Nr."},
            "supplier": {"type": "string", "title": "Lieferant"},
            "delivered_on": {"type": "string", "format": "date", "title": "Lieferdatum"},
            "goods": {"type": "string", "title": "Ware"},
            "dangerous_goods": {
                "type": "string",
                "enum": ["found", "possible", "none", "unreadable"],
                "title": "Gefahrgut-Prüfung",
            },
            "signs": {"type": "string", "title": "Hinweise"},
            "note_link": {"type": "string", "title": "Link zum Lieferschein"},
        },
    },
    "digest": "sha256:" + "d" * 64,
    "version": 1,
}
TRAVEL: dict[str, Any] = {
    "workflow": "suite-travel",
    "title": "Dienstreise beantragen",
    "description": None,
    "input_schema": {
        "type": "object",
        "required": ["destination"],
        "properties": {"destination": {"type": "string", "title": "Reiseziel"}},
    },
    "digest": "sha256:" + "b" * 64,
    "version": 1,
}
#: Folder of the guide's example workflows; missing: only the workflows above.
EXAMPLES = Path(os.environ.get("SUITE_EXAMPLES", "/examples"))
_PLACEHOLDER = re.compile(r"\$\{trigger\.data\.([a-z_][a-z0-9_]*)\}")
#: A note of the examples: ``decision == '<word>' ? '<text>' : '<other text>'``.
_CHOICE = re.compile(
    r"\$\{\s*steps\.[a-z_]+\.output\.decision\s*==\s*'([a-z]+)'\s*\?\s*'([^']*)'\s*:\s*'([^']*)'\s*\}",
    re.DOTALL,
)


def _example(path: Path) -> dict[str, Any] | None:
    """A workflow of the guide as the relay lists it, with its approval step; ``None`` otherwise."""
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(document, dict) or document.get("kind") != "Workflow":
        return None
    spec = document["spec"]
    trigger = next(t for t in spec["triggers"] if t["type"] == "manual@1")
    approval = next((s for s in spec["steps"] if s["type"] == "approval@1"), None)
    if approval is None:
        return None
    name = str(document["metadata"]["name"])
    return {
        "workflow": name,
        "title": document["metadata"]["title"],
        "description": document["metadata"].get("description"),
        "input_schema": trigger["input_schema"],
        "digest": "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest(),
        "version": 1,
        # Not listed: what only the stand-in needs to serve the step and the notes.
        "_step": approval["title"],
        "_notes": dict(spec.get("notes") or {}),
    }


def _examples() -> list[dict[str, Any]]:
    if not EXAMPLES.is_dir():
        return []
    found = (_example(p) for p in sorted(EXAMPLES.glob("flow-*.yaml")))
    return [w for w in found if w is not None]


WORKFLOWS = {w["workflow"]: w for w in (ORDER, DRIVER_ORDER, DELIVERY_NOTE, TRAVEL, *_examples())}
#: Workflows with an approval step, and the entry its app shows as the item.
APPROVALS = {
    "suite-order": "item",
    "suite-driver-order": "customer",
    "suite-delivery-note": "note_no",
    # The first field of an example's start form names the entry.
    **{
        w["workflow"]: next(iter(w["input_schema"]["properties"]))
        for w in WORKFLOWS.values()
        if "_step" in w
    },
}
#: Titles of the tasks in "My tasks", by workflow; an example takes the title of its step.
TASK_TITLES = {
    "suite-order": {"de": "Bestellung entscheiden", "en": "Decide on an order"},
    "suite-driver-order": {"de": "Fahrauftrag entscheiden", "en": "Decide on a driver's order"},
    "suite-delivery-note": {"de": "Lieferschein entscheiden", "en": "Decide on a delivery note"},
}


def _listed(workflow: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in workflow.items() if not k.startswith("_")}


def _filled(template: str, data: dict[str, Any]) -> str:
    return _PLACEHOLDER.sub(lambda m: str(data.get(m.group(1), "")), template)


def _task_title(run: dict[str, Any]) -> dict[str, str]:
    workflow = WORKFLOWS[run["workflow"]]
    if "_step" in workflow:
        text = _filled(workflow["_step"], run["input"])[:200]
        return {"de": text, "en": text}
    return TASK_TITLES[run["workflow"]]


def _run_notes(run: dict[str, Any]) -> dict[str, str]:
    """The notes of a decided run of an example, rendered as Flow renders them at the end."""
    notes: dict[str, str] = {}
    for name, template in WORKFLOWS[run["workflow"]].get("_notes", {}).items():
        choice = _CHOICE.search(str(template))
        if choice is not None:
            word, yes, no = choice.groups()
            notes[name] = (yes if run["decision"] == word else no)[:1000]
    return notes


_keys: dict[str, Any] = {}
_fetched = 0.0
_runs: dict[int, dict[str, Any]] = {}
#: Run and request of each key a person used.
_by_key: dict[tuple[str, str], tuple[int, str]] = {}


class Refused(Exception):  # noqa: N818 - an answer, not a failure
    """An answer of Flow other than a success."""

    def __init__(self, status: int, code: str, errors: list[dict[str, Any]] | None = None) -> None:
        super().__init__(code)
        self.status = status
        self.code = code
        self.errors = errors


def _problem(_: Request, exc: Exception) -> Response:
    assert isinstance(exc, Refused)  # noqa: S101 - registered for this class only
    body: dict[str, Any] = {
        "type": f"urn:papaia:flow:error:{exc.code}",
        "status": exc.status,
        "code": exc.code,
        "title": FOREIGN_TEXT,
        "detail": FOREIGN_TEXT,
    }
    if exc.errors is not None:
        body["errors"] = exc.errors
    return JSONResponse(body, status_code=exc.status, media_type="application/problem+json")


def _not_here(_: Request, __: Exception) -> Response:
    return _problem(_, Refused(404, "FLOW-RELAY-NOT-FORWARDED"))


async def _key(kid: str) -> Any | None:
    global _fetched  # noqa: PLW0603 - tiny stub
    if kid not in _keys and time.monotonic() - _fetched > JWKS_REFRESH:
        async with httpx.AsyncClient(timeout=5.0, trust_env=False) as client:
            document = (await client.get(JWKS_URL)).json()
        _keys.clear()
        _keys.update(
            {
                str(k["kid"]): jwt.PyJWK.from_dict(k).key
                for k in document.get("keys", [])
                if "kid" in k and k.get("use", "sig") == "sig"
            }
        )
        _fetched = time.monotonic()
    return _keys.get(kid)


async def _person(request: Request) -> str:
    """The person of a token Flow would accept; raises :class:`Refused`."""
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    try:
        if scheme.lower() != "bearer":
            raise jwt.InvalidTokenError("no bearer token")
        key = await _key(str(jwt.get_unverified_header(token).get("kid")))
        if key is None:
            raise jwt.InvalidTokenError("unknown key")
        claims: dict[str, Any] = jwt.decode(
            token, key, algorithms=["RS256"], issuer=ISSUER, audience=AUDIENCE
        )
    except (jwt.PyJWTError, httpx.HTTPError):
        raise Refused(401, "FLOW-API-UNAUTHENTICATED") from None
    if claims["aud"] not in (AUDIENCE, [AUDIENCE]):
        # Studio asks for one audience per token; Flow itself would be more lenient.
        raise Refused(401, "FLOW-API-UNAUTHENTICATED")
    if claims.get("azp") != CALLER:
        raise Refused(403, "FLOW-RELAY-CLIENT-REFUSED")
    if "client_id" in claims or not claims.get("sid") or not claims.get("person_id"):
        raise Refused(403, "FLOW-RELAY-PERSON-ONLY")
    return str(claims["person_id"])


def _run(request: Request, name: str) -> dict[str, Any]:
    run = _runs.get(int(request.path_params[name]))
    if run is None:
        raise Refused(404, "FLOW-API-NOT-FOUND")
    return run


def _field_errors(schema: dict[str, Any], data: dict[str, Any]) -> list[dict[str, Any]]:
    """The rules the workflows above use, in the form of Flow's field errors."""
    properties = schema["properties"]
    errors: list[dict[str, Any]] = [
        {"field": name, "rule": "required", "message": FOREIGN_TEXT}
        for name in schema["required"]
        if name not in data
    ]
    for name, value in data.items():
        rule = properties.get(name)
        if rule is None:
            errors.append({"field": name, "rule": "unknown", "message": FOREIGN_TEXT})
        elif rule["type"] in ("number", "integer"):
            low, high = rule.get("minimum", float("-inf")), rule.get("maximum", float("inf"))
            if isinstance(value, bool) or not isinstance(value, int | float):
                errors.append({"field": name, "rule": "type", "message": FOREIGN_TEXT})
            elif not low <= value <= high:
                bounds = {k: v for k, v in (("min", low), ("max", high)) if abs(v) != float("inf")}
                errors.append({"field": name, "rule": "range", "message": FOREIGN_TEXT} | bounds)
        elif "enum" in rule and value not in rule["enum"]:
            errors.append({"field": name, "rule": "choice", "message": FOREIGN_TEXT})
    return errors


async def workflows(request: Request) -> Response:
    await _person(request)
    if sorted(request.query_params.multi_items()) != [("channel", "studio"), ("startable", "true")]:
        raise Refused(404, "FLOW-RELAY-NOT-FORWARDED")
    listed = [_listed(w) for w in WORKFLOWS.values()]
    return JSONResponse({"channel": "studio", "workflows": listed})


async def start(request: Request) -> Response:
    person = await _person(request)
    key = request.headers.get("idempotency-key", "")
    if not key:
        raise Refused(400, "FLOW-API-IDEMPOTENCY-KEY-REQUIRED")
    body = await request.json()
    if set(body) - {"workflow", "input"}:
        raise Refused(422, "FLOW-API-INVALID-REQUEST")
    workflow = WORKFLOWS.get(str(body.get("workflow")))
    if workflow is None:
        raise Refused(404, "FLOW-API-NOT-FOUND")
    request_text = json.dumps(body, sort_keys=True)
    known = _by_key.get((person, key))
    if known is not None and known[1] != request_text:
        raise Refused(409, "FLOW-API-IDEMPOTENCY-KEY-REUSED")
    if known is None:
        errors = _field_errors(workflow["input_schema"], body.get("input", {}))
        if errors:
            raise Refused(422, "FLOW-RUN-INPUT-INVALID", errors)
        # Run ids stay unique over a restart, as those of a database do.
        run_id = max(_runs, default=int(time.time())) + 1
        _by_key[person, key] = (run_id, request_text)
        _runs[run_id] = {
            "run_id": run_id,
            "workflow": workflow["workflow"],
            "state": "waiting",
            "started_by": person,
            "input": body.get("input", {}),
            "created_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
            "decision": None,
        }
        log.info(
            json.dumps(
                {
                    "event": "run.started",
                    "run_id": run_id,
                    "origin": request.headers.get("x-papaia-origin-label"),
                    "correlation_id": request.headers.get("x-papaia-correlation-id"),
                }
            )
        )
    run = _runs[_by_key[person, key][0]]
    return JSONResponse({"run_id": run["run_id"], "state": "running"}, status_code=201)


async def run_state(request: Request) -> Response:
    person = await _person(request)
    run = _run(request, "run_id")
    if person not in (run["started_by"], APPROVER):
        raise Refused(404, "FLOW-API-NOT-FOUND")
    decided = run["decision"]
    step: dict[str, Any] = {"id": "release", "type": "approval@1", "state": "waiting"}
    shown: dict[str, Any] = {k: v for k, v in run.items() if k != "decision"}
    if decided is not None:
        output = {"decision": decided, "decided_by": APPROVER, "comment": FOREIGN_TEXT}
        step |= {"state": "succeeded", "output": output}
        notes = _run_notes(run)
        if notes:
            # In full for the person who started the run, withheld for everybody else.
            full = person == run["started_by"]
            shown |= {"payload_view": "full" if full else "withheld"}
            if full:
                shown |= {"notes": notes}
    return JSONResponse(shown | {"steps": [step]})


def _served_by_app(run: dict[str, Any], person: str) -> dict[str, Any]:
    """The approval step of an order, for the one person it is assigned to."""
    if person != APPROVER or run["workflow"] not in APPROVALS:
        raise Refused(403, "FLOW-APPROVAL-NOT-ASSIGNED")
    return run


def _hash(run: dict[str, Any]) -> str:
    text = json.dumps(run["input"], sort_keys=True)
    return "sha256:" + hashlib.sha256(text.encode()).hexdigest()


def _shown(run: dict[str, Any]) -> dict[str, Any]:
    """What the step hands to its app; the app shows ``item``."""
    return run["input"] | {"item": run["input"][APPROVALS[run["workflow"]]]}


async def task(request: Request) -> Response:
    run = _served_by_app(_run(request, "task"), await _person(request))
    return JSONResponse(
        {
            "task": run["run_id"],
            "run_id": run["run_id"],
            "workflow": run["workflow"],
            # A step with a form is one of the kind `form`, also when it only shows values.
            "kind": "form",
            "state": "open" if run["decision"] is None else "decided",
            "title": WORKFLOWS[run["workflow"]]["title"],
            "outcomes": ["approved", "rejected"],
            "form": FORM,
            # The whole configuration of the step, as Flow hands it out.
            "parameters": {
                "assignees": {"persons": [APPROVER]},
                "outcomes": ["approved", "rejected"],
                "studio_app": {"app_ref": STEP_APP},
                "form": {"schema": FORM, "initial": _shown(run)},
            },
            "parameter_hash": _hash(run),
            "due_at": None,
            "app_ref": STEP_APP,
            "quorum": 1,
        }
    )


async def decide(request: Request) -> Response:
    person = await _person(request)
    run = _run(request, "task")
    if person == run["started_by"]:
        raise Refused(403, "FLOW-APPROVAL-SELF")
    _served_by_app(run, person)
    body = await request.json()
    if set(body) != {"outcome", "parameter_hash"} or not request.headers.get("idempotency-key"):
        raise Refused(422, "FLOW-API-INVALID-REQUEST")
    if run["decision"] is not None:
        raise Refused(409, "FLOW-APPROVAL-NOT-OPEN")
    if body["parameter_hash"] != _hash(run):
        raise Refused(409, "FLOW-APPROVAL-STALE")
    if body["outcome"] not in ("approved", "rejected"):
        raise Refused(422, "FLOW-API-INVALID-REQUEST")
    run |= {"decision": body["outcome"], "state": "succeeded"}
    return JSONResponse({"decided": True, "outcome": body["outcome"], "votes": 1, "quorum": 1})


def _open_tasks(person: str) -> list[dict[str, Any]]:
    if person != APPROVER:
        return []
    return [
        {
            "format": "papaia.task-item/1",
            "id": f"flow:task:{run['run_id']}",
            "source": "flow",
            "kind": "studio_app",
            "title": _task_title(run),
            "subject": None,
            "folder": "/purchasing",
            "href": f"/tasks/{run['run_id']}",
            "created_at": run["created_at"],
            "due_at": None,
            "risk_level": None,
            "ref": {"run_id": run["run_id"], "task": run["run_id"]},
            "decide": {"where": "studio", "max_age_s": 300, "one_click": False},
            "app_ref": STEP_APP,
            "open_in": {
                "module": "studio",
                "target": "task",
                "id": f"flow:task:{run['run_id']}",
            },
        }
        for run in _runs.values()
        if run["decision"] is None and run["workflow"] in APPROVALS
    ]


async def my_tasks(request: Request) -> Response:
    tasks = _open_tasks(await _person(request))
    return JSONResponse({"format": "papaia.task-item/1", "tasks": tasks})


async def my_summary(request: Request) -> Response:
    tasks = _open_tasks(await _person(request))
    revision = hashlib.sha256(json.dumps([t["id"] for t in tasks]).encode()).hexdigest()[:16]
    return JSONResponse({"open": len(tasks), "overdue": 0, "revision": revision})


async def healthz(_: Request) -> Response:
    return JSONResponse({"status": "ok"})


_ID = re.compile(r"^[0-9]{1,18}$")


def _numbered(endpoint: Any, name: str) -> Any:
    async def checked(request: Request) -> Response:
        if not _ID.fullmatch(request.path_params[name]):
            raise Refused(404, "FLOW-RELAY-NOT-FORWARDED")
        answer: Response = await endpoint(request)
        return answer

    return checked


app = Starlette(
    routes=[
        Route("/healthz", healthz, methods=["GET"]),
        Route("/api/v1/me/tasks", my_tasks, methods=["GET"]),
        Route("/api/v1/me/tasks/summary", my_summary, methods=["GET"]),
        Route("/api/v1/workflows", workflows, methods=["GET"]),
        Route("/api/v1/runs", start, methods=["POST"]),
        Route("/api/v1/runs/{run_id}", _numbered(run_state, "run_id"), methods=["GET"]),
        Route("/api/v1/tasks/{task}", _numbered(task, "task"), methods=["GET"]),
        Route("/api/v1/tasks/{task}/decision", _numbered(decide, "task"), methods=["POST"]),
    ],
    exception_handlers={Refused: _problem, 404: _not_here, 405: _not_here},
)

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8080, log_level="warning")  # noqa: S104 - container port
