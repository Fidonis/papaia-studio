"""One row of an app table as one start of a papaia Flow process (ADR-0104).

A form saves an entry and hands it over to a process in the same step. The
state of that hand-over stands in the row itself (system column ``_flow``), so
it lives and dies with the entry: retention, erasure and the row scope of the
table cover it without a second record about the person.

States of a row:

* no mark: never handed over;
* ``open``: the last attempt ended before anything reached Flow, or Flow
  refused it for certain. It may be tried again with the entry as it is now,
  after a look of its creator when it is not what they typed (``ask``);
* ``sent``: a start is on its way, or its answer never came. Only a repeat of
  *exactly* that start is allowed: same key, same input;
* ``started``: Flow named the run. Final; nothing starts a second one.

**Never twice.** The key of a start is derived from the row, not from the call,
and Flow answers a repeat of the same key with the first run. Flow keeps a key
for 24 hours. After :data:`REPEAT_FOR` an unanswered start is therefore not
repeated any more: whether it runs has to be looked up in Flow.
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, Final, Literal

from papaia_studio_core.manifest import ColumnType, StoreTable

__all__ = [
    "ATTEMPT_FOR",
    "REPEAT_FOR",
    "FlowMark",
    "SubmissionInputError",
    "entry_link",
    "flow_input",
    "step_key",
    "submission_key",
]

State = Literal["open", "sent", "started"]
_STATES: Final = frozenset({"open", "sent", "started"})

#: Flow stores the answer to a key for 24 hours (its ``IDEMPOTENCY_KEEP_S``). The
#: margin covers clocks that differ and a request that is still under way.
REPEAT_FOR: Final = timedelta(hours=23)
#: Longest time one attempt can take: token exchange, request and answer.
ATTEMPT_FOR: Final = timedelta(seconds=60)


class SubmissionInputError(ValueError):
    """The mapping names a column the table does not have, or one Flow cannot take."""


@dataclass(frozen=True, slots=True)
class FlowMark:
    """The hand-over state of one row."""

    state: State
    #: Name of the egress target; a row belongs to one process.
    target: str
    #: Time of the last attempt, or of the start for ``started``.
    at: datetime
    #: Time of the first attempt that may have reached Flow (``sent``).
    first_at: datetime | None = None
    run_id: str | None = None
    #: What was sent; kept while the outcome is unknown, because a repeat must be equal.
    input: Mapping[str, Any] | None = None
    #: The entry was no longer what its creator typed: they see it before it goes out.
    ask: bool = False
    #: Hand-over of a confirmation (ADR-0113): the person who confirmed, whose run it is.
    by: str | None = None
    #: Hand-over of a confirmation: when it was confirmed. Each confirmation is its own start.
    since: datetime | None = None

    @classmethod
    def from_json(cls, value: Any) -> FlowMark | None:
        """The stored mark; ``None`` for a row that was never handed over."""
        if value is None:
            return None
        if not isinstance(value, dict) or value.get("state") not in _STATES:
            # Written by the gateway only. An unreadable mark must not allow another start.
            return cls("sent", "", datetime.fromtimestamp(0, UTC), datetime.fromtimestamp(0, UTC))
        first = value.get("first_at")
        return cls(
            state=value["state"],
            target=str(value.get("target", "")),
            at=datetime.fromisoformat(value["at"]),
            first_at=None if first is None else datetime.fromisoformat(first),
            run_id=value.get("run_id"),
            input=value.get("input"),
            ask=value.get("ask") is True,
            by=value.get("by"),
            since=None if value.get("since") is None else datetime.fromisoformat(value["since"]),
        )

    def to_json(self) -> dict[str, Any]:
        """The stored form."""
        out: dict[str, Any] = {
            "state": self.state,
            "target": self.target,
            "at": self.at.isoformat(),
        }
        if self.first_at is not None:
            out["first_at"] = self.first_at.isoformat()
        if self.run_id is not None:
            out["run_id"] = self.run_id
        if self.input is not None:
            out["input"] = dict(self.input)
        if self.ask:
            out["ask"] = True
        if self.by is not None:
            out["by"] = self.by
        if self.since is not None:
            out["since"] = self.since.isoformat()
        return out

    def under_way(self, now: datetime) -> bool:
        """Whether another call may still be sending this row."""
        return self.state == "sent" and now - self.at < ATTEMPT_FOR

    def repeatable(self, now: datetime) -> bool:
        """Whether Flow would still recognise a repeat of the unanswered start."""
        return self.first_at is not None and now - self.first_at < REPEAT_FOR


def submission_key(*, tenant: str, app_id: str, table: str, row_id: str, target: str) -> str:
    """Flow's idempotency key of a row: equal in every frame, session and release."""
    material = "\x1f".join(("studio-entry", tenant, app_id, table, row_id, target))
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def step_key(  # noqa: PLR0913 - one argument per part of the key
    *, tenant: str, app_id: str, table: str, row_id: str, step: str, mark: FlowMark
) -> str:
    """Flow's idempotency key of one confirmation (ADR-0113).

    Person and time of the confirmation are part of it: a confirmation after the
    entry went to somebody else, or back to the same person, is a start of its own,
    a repeat of the same confirmation is not.
    """
    since = "" if mark.since is None else mark.since.isoformat()
    material = "\x1f".join(
        ("studio-step", tenant, app_id, table, row_id, step, mark.target, mark.by or "", since)
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _flow_value(value: Any) -> Any:
    """A column value in the JSON types of Flow's input schema."""
    if isinstance(value, Decimal):
        number = int(value) if value == value.to_integral_value() else float(value)
        return number if isinstance(number, int) or math.isfinite(number) else None
    if isinstance(value, datetime | date):
        return value.isoformat()
    return value


def flow_input(
    table: StoreTable,
    row: Mapping[str, Any],
    fields: Mapping[str, str],
    *,
    link: tuple[str, str] | None = None,
) -> dict[str, Any]:
    """The input of the process from the stored row: ``{name in Flow: value}``.

    ``fields`` maps names of the process to columns. Empty columns are left
    out, so Flow says itself what it requires. A photo has no counterpart in a
    start: it is refused here, and the entry's link takes its place.
    """
    columns = {column.name: column.type for column in table.columns}
    out: dict[str, Any] = {}
    for name, column in fields.items():
        kind = columns.get(column)
        if kind is None:
            raise SubmissionInputError("unknown column")
        if kind in {ColumnType.ATTACHMENT, ColumnType.JSON}:
            raise SubmissionInputError("this column cannot be handed over")
        value = _flow_value(row.get(column))
        if value is not None:
            out[name] = value
    if link is not None:
        out[link[0]] = link[1]
    return out


def entry_link(public_url: str, slug: str, screen: str, row_id: str) -> str:
    """Address of one entry in its app. It opens nothing by itself: whoever
    follows it signs in and sees the entry only with a right to read it."""
    return f"{public_url.rstrip('/')}/a/{slug}/{screen}/{row_id}"
