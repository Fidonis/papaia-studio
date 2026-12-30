"""Links between an app and papaia Flow, derived from the release (Studio and Flow).

Studio owns screens and data, Flow owns processes. Where the two meet is
already written down in a release, so nobody has to keep a second list:

* ``start``: a block "Start workflow" (or a flow egress target of a hand-written
  app) starts a run as the person who sends it (ADR-0071, ADR-0092);
* ``handover``: a form or a document block hands a saved entry over (ADR-0104);
* ``step_handover``: a confirmation of an assigned entry goes on (ADR-0113);
* ``runs``: a block "My requests" reads the state of the person's own runs back;
* ``assign``: a table with ``assignment`` may be assigned by a run through the
  operation ``assign_entry`` of ``studio.api`` (ADR-0113, Flow ADR 0227), as the
  person the run acts for;
* ``task``: the code of the app serves a Flow step (``task.context`` /
  ``task.complete``, ADR-0077); Flow's step names the app.

The first four point from the app to Flow (``app_starts``), the last two from
Flow to the app (``flow_uses``). Which workflow uses an app the other way is
set in Flow, so for ``assign`` and ``task`` no target is known here.

Nothing here reads data or runs; the function is pure and deterministic.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any, Final, Literal

from papaia_studio_core.manifest import EgressChannel, EgressPermission, Manifest

__all__ = ["FlowLink", "FlowLinkField", "flow_links", "serves_flow_steps"]

LinkKind = Literal["start", "handover", "step_handover", "runs", "assign", "task"]
Direction = Literal["app_starts", "flow_uses"]
RunsAs = Literal["person", "run_person", "assignee"]

#: Calls of the bridge that serve a Flow step (ADR-0077).
_TASK_CALL: Final = re.compile(r"\btask\s*\.\s*(?:context|complete)\s*\(")
#: Files of a bundle that may hold such a call.
_CODE_SUFFIXES: Final = (".js", ".mjs", ".ts", ".tsx", ".jsx", ".html")
#: A bundle file larger than this is not scanned (vendored libraries).
_MAX_SCAN: Final = 2 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class FlowLinkField:
    """One value that crosses: the field of the process and where it comes from.

    ``source`` is ``column`` (a column of ``table``), ``typed`` (what the
    person types into the block, ``label`` says what they read), ``link``
    (the address of the entry, never its content) or ``person`` (whom a run
    assigns the entry to).
    """

    name: str
    source: Literal["column", "typed", "link", "person"]
    column: str | None = None
    label: str | None = None


@dataclass(frozen=True, slots=True)
class FlowLink:
    """One link between the app and Flow."""

    kind: LinkKind
    direction: Direction
    #: The flow egress target (it fixes the workflow); ``None`` when Flow decides.
    target: str | None
    runs_as: RunsAs
    table: str | None = None
    #: Confirmation column of a ``step_handover``.
    step: str | None = None
    #: Data class of the table the values come from; ``None`` for typed values.
    table_class: str | None = None
    fields: tuple[FlowLinkField, ...] = field(default=())
    #: The app shows the state of the run (own runs only, ADR-0092).
    reads_runs: bool = False

    def to_dict(self) -> dict[str, Any]:
        """JSON form for the console."""
        return {
            "kind": self.kind,
            "direction": self.direction,
            "target": self.target,
            "runs_as": self.runs_as,
            "table": self.table,
            "step": self.step,
            "table_class": self.table_class,
            "reads_runs": self.reads_runs,
            "fields": [
                {"name": f.name, "source": f.source, "column": f.column, "label": f.label}
                for f in self.fields
            ],
        }


def _document(screens: bytes | None) -> Mapping[str, Any]:
    if not screens:
        return {}
    try:
        document = json.loads(screens.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        return {}
    return document if isinstance(document, dict) else {}


def _blocks(document: Mapping[str, Any]) -> Iterable[Mapping[str, Any]]:
    for screen in document.get("screens") or []:
        if not isinstance(screen, Mapping):
            continue
        for block in screen.get("blocks") or []:
            if isinstance(block, Mapping):
                yield block


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def _process_fields(process: Mapping[str, Any]) -> tuple[FlowLinkField, ...]:
    out = [
        FlowLinkField(name=str(item["name"]), source="column", column=str(item["column"]))
        for item in process.get("fields") or []
        if isinstance(item, Mapping) and _text(item.get("name")) and _text(item.get("column"))
    ]
    if link := _text(process.get("link")):
        out.append(FlowLinkField(name=link, source="link"))
    return tuple(out)


def _typed_fields(block: Mapping[str, Any]) -> tuple[FlowLinkField, ...]:
    return tuple(
        FlowLinkField(name=str(item["name"]), source="typed", label=_text(item.get("label")))
        for item in block.get("fields") or []
        if isinstance(item, Mapping) and _text(item.get("name"))
    )


def flow_links(  # noqa: PLR0912 - one branch per kind of link
    manifest: Manifest, screens: bytes | None, *, serves_steps: bool = False
) -> list[FlowLink]:
    """Every link of a release, in a stable order.

    ``screens`` is the release's ``app.screens.json`` (``None`` for a
    hand-written app). The store and the egress permissions come from the
    manifest, which covers hand-written apps as well; the blocks add what a
    person types, which columns a form hands over and which lists read runs.
    """
    classes = {t.name: t.class_.value for t in manifest.spec.store.tables}
    links: list[FlowLink] = []
    started: set[str] = set()
    reading: set[str] = set()
    for block in _blocks(_document(screens)):
        kind = block.get("type")
        target = _text(block.get("target"))
        if kind == "workflow" and target:
            started.add(target)
            links.append(
                FlowLink(
                    "start",
                    "app_starts",
                    target,
                    "person",
                    fields=_typed_fields(block),
                    reads_runs=True,
                )
            )
        elif kind == "requests" and target:
            reading.add(target)
            table = _text(block.get("table"))
            links.append(
                FlowLink(
                    "runs",
                    "app_starts",
                    target,
                    "person",
                    table=table,
                    table_class=classes.get(table or ""),
                    reads_runs=True,
                )
            )
        process = block.get("process")
        if isinstance(process, Mapping) and (handed := _text(process.get("target"))):
            started.add(handed)
            table = _text(block.get("table"))
            links.append(
                FlowLink(
                    "handover",
                    "app_starts",
                    handed,
                    "person",
                    table=table,
                    table_class=classes.get(table or ""),
                    fields=_process_fields(process),
                )
            )
    for store_table in manifest.spec.store.tables:
        assignment = store_table.assignment
        if assignment is None:
            continue
        for handover in assignment.handover:
            started.add(handover.target)
            fields = [
                FlowLinkField(name=name, source="column", column=column)
                for name, column in handover.fields.items()
            ]
            if handover.link is not None:
                fields.append(FlowLinkField(name=handover.link.field, source="link"))
            links.append(
                FlowLink(
                    "step_handover",
                    "app_starts",
                    handover.target,
                    "person",
                    table=store_table.name,
                    step=handover.step,
                    table_class=store_table.class_.value,
                    fields=tuple(fields),
                    reads_runs=True,
                )
            )
        links.append(
            FlowLink(
                "assign",
                "flow_uses",
                None,
                "run_person",
                table=store_table.name,
                table_class=store_table.class_.value,
                fields=(FlowLinkField(name="person", source="person"),),
            )
        )
    # A hand-written app names its targets in the manifest only.
    for permission in manifest.spec.permissions:
        if isinstance(permission, EgressPermission) and permission.channel is EgressChannel.FLOW:
            for target in permission.targets:
                if target not in started and target not in reading:
                    started.add(target)
                    links.append(FlowLink("start", "app_starts", target, "person"))
    if serves_steps:
        links.append(FlowLink("task", "flow_uses", None, "assignee", table_class="personal"))
    return links


def serves_flow_steps(files: Mapping[str, bytes] | None) -> bool:
    """Whether the code of a bundle calls ``task.context`` or ``task.complete`` (ADR-0077)."""
    if not files:
        return False
    for name, content in files.items():
        if not name.endswith(_CODE_SUFFIXES) or len(content) > _MAX_SCAN:
            continue
        if "node_modules/" in name or name.startswith("vendor/"):
            continue
        if _TASK_CALL.search(content.decode("utf-8", errors="ignore")):
            return True
    return False
