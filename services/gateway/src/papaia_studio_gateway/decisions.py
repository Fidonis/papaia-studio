"""Pseudonymous decision log for the admin access simulator (spec section 7).

Every RPC call, store visibility filter, masking step and sink check ends in
one :class:`DecisionRecord`: who (pseudonym only), which app and release,
which method and scope, allowed or denied, and *all* reason codes that
contributed (core rule plus information-flow reasons). The record id is
returned to the shell with every denial (``error.decision_id``), so a user
can quote it in a problem report and an administrator finds the exact
decision without anyone handling personal data.

What is *not* stored: arguments, payloads, row contents, display names or
subjects. Administrators who want to know "what happened to Alice" enter
Alice's subject in the console; the gateway converts it into the pseudonym
server-side and never returns the subject (works-council requirement: no
person-related performance trail, only decision forensics).

Retention: ``PAPAIA_STUDIO_DECISION_LOG_RETENTION_DAYS`` (default 30), enforced by
the housekeeping job.
"""

from __future__ import annotations

import base64
import binascii
import json
import uuid
from collections import deque
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from typing import Any, Protocol

from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool

__all__ = [
    "DecisionLog",
    "DecisionQuery",
    "DecisionRecord",
    "MemoryDecisionLog",
    "PostgresDecisionLog",
    "new_decision_id",
]

MAX_PAGE = 200


def new_decision_id() -> str:
    """Random, unguessable decision id (shown to users in error messages)."""
    return uuid.uuid4().hex


@dataclass(frozen=True, slots=True)
class DecisionRecord:
    """One decision, pseudonymous and payload-free."""

    id: str
    at: datetime
    tenant: str
    user: str
    app_id: str | None
    release_id: str | None
    method: str
    scope: str | None
    decision: str
    reason_codes: tuple[str, ...]
    label: str | None = None
    channel: str = "shell"
    request_id: str | None = None
    obligations: tuple[str, ...] = ()
    details: dict[str, int] = field(default_factory=dict)

    def to_json(self) -> dict[str, Any]:
        """API form."""
        data = asdict(self)
        data["at"] = self.at.isoformat()
        data["reason_codes"] = list(self.reason_codes)
        data["obligations"] = list(self.obligations)
        return data


@dataclass(frozen=True, slots=True)
class DecisionQuery:
    """Filters of ``GET /gw/v1/admin/decisions``; all optional, ANDed."""

    tenant: str
    user: str | None = None
    app_id: str | None = None
    decision: str | None = None
    reason: str | None = None
    decision_id: str | None = None
    since: datetime | None = None
    until: datetime | None = None
    limit: int = 50

    def matches(self, record: DecisionRecord) -> bool:
        """In-memory evaluation of the filter."""
        return (
            record.tenant == self.tenant
            and (self.user is None or record.user == self.user)
            and (self.app_id is None or record.app_id == self.app_id)
            and (self.decision is None or record.decision == self.decision)
            and (self.reason is None or self.reason in record.reason_codes)
            and (self.decision_id is None or record.id == self.decision_id)
            and (self.since is None or record.at >= self.since)
            and (self.until is None or record.at < self.until)
        )


def encode_token(at: datetime, record_id: str) -> str:
    """Opaque continuation token (newest first: position of the last row)."""
    raw = json.dumps({"t": at.isoformat(), "i": record_id}).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_token(token: str | None) -> tuple[datetime, str] | None:
    """Position from a continuation token; ``ValueError`` for anything malformed."""
    if token is None:
        return None
    try:
        data = json.loads(base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)))
        return datetime.fromisoformat(str(data["t"])), str(data["i"])
    except (binascii.Error, ValueError, KeyError, TypeError) as exc:
        raise ValueError("invalid page token") from exc


class DecisionLog(Protocol):
    """Storage of decision records."""

    async def append(self, record: DecisionRecord) -> None:
        """Store one record (must not raise into the request path)."""
        ...

    async def query(
        self, query: DecisionQuery, page_token: str | None
    ) -> tuple[list[DecisionRecord], str | None]:
        """Newest first; returns one page and the token for the next."""
        ...

    async def purge(self, now: datetime) -> int:
        """Delete records older than the retention period."""
        ...


class MemoryDecisionLog:
    """Bounded in-memory log (tests and development)."""

    def __init__(self, *, retention_days: int = 30, capacity: int = 50_000) -> None:
        self._rows: deque[DecisionRecord] = deque(maxlen=capacity)
        self._retention = timedelta(days=retention_days)

    @property
    def records(self) -> list[DecisionRecord]:
        """All records, oldest first (tests)."""
        return list(self._rows)

    async def append(self, record: DecisionRecord) -> None:
        """Store one record."""
        self._rows.append(record)

    async def query(
        self, query: DecisionQuery, page_token: str | None
    ) -> tuple[list[DecisionRecord], str | None]:
        """Filter newest first."""
        position = decode_token(page_token)
        rows = sorted(
            (r for r in self._rows if query.matches(r)), key=lambda r: (r.at, r.id), reverse=True
        )
        if position is not None:
            rows = [r for r in rows if (r.at, r.id) < position]
        limit = max(1, min(query.limit, MAX_PAGE))
        page = rows[:limit]
        token = encode_token(page[-1].at, page[-1].id) if len(rows) > limit else None
        return page, token

    async def purge(self, now: datetime) -> int:
        """Drop expired records."""
        before = len(self._rows)
        keep = [r for r in self._rows if r.at >= now - self._retention]
        self._rows.clear()
        self._rows.extend(keep)
        return before - len(keep)


class PostgresDecisionLog:
    """Records in ``gateway.decision_log`` (migration 3)."""

    def __init__(self, pool: AsyncConnectionPool[Any], *, retention_days: int = 30) -> None:
        self._pool = pool
        self._retention = timedelta(days=retention_days)

    async def append(self, record: DecisionRecord) -> None:
        """Insert one record."""
        async with self._pool.connection() as conn:
            await conn.execute(
                """
                INSERT INTO gateway.decision_log
                    (id, at, tenant_id, user_pseudonym, app_id, release_id, method, scope,
                     decision, reason_codes, label, channel, request_id, obligations, details)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    record.id,
                    record.at,
                    record.tenant,
                    record.user,
                    record.app_id,
                    record.release_id,
                    record.method,
                    record.scope,
                    record.decision,
                    list(record.reason_codes),
                    record.label,
                    record.channel,
                    record.request_id,
                    list(record.obligations),
                    Jsonb(record.details),
                ),
            )

    async def query(
        self, query: DecisionQuery, page_token: str | None
    ) -> tuple[list[DecisionRecord], str | None]:
        """Filter newest first with keyset pagination."""
        clauses = ["tenant_id = %s"]
        params: list[Any] = [query.tenant]
        for column, value in (
            ("user_pseudonym", query.user),
            ("app_id", query.app_id),
            ("decision", query.decision),
            ("id", query.decision_id),
        ):
            if value is not None:
                clauses.append(f"{column} = %s")
                params.append(value)
        if query.reason is not None:
            clauses.append("%s = ANY(reason_codes)")
            params.append(query.reason)
        if query.since is not None:
            clauses.append("at >= %s")
            params.append(query.since)
        if query.until is not None:
            clauses.append("at < %s")
            params.append(query.until)
        position = decode_token(page_token)
        if position is not None:
            clauses.append("(at, id) < (%s, %s)")
            params.extend(position)
        limit = max(1, min(query.limit, MAX_PAGE))
        params.append(limit + 1)
        statement = (
            "SELECT id, at, tenant_id, user_pseudonym, app_id, release_id, method, scope, "
            "decision, reason_codes, label, channel, request_id, obligations, details "
            "FROM gateway.decision_log WHERE "  # noqa: S608 - fixed column names, bound values
            + " AND ".join(clauses)
            + " ORDER BY at DESC, id DESC LIMIT %s"
        )
        async with self._pool.connection() as conn:
            result = await conn.execute(statement.encode(), params)
            raw = await result.fetchall()
        records = [
            DecisionRecord(
                id=r[0],
                at=r[1],
                tenant=r[2],
                user=r[3],
                app_id=r[4],
                release_id=r[5],
                method=r[6],
                scope=r[7],
                decision=r[8],
                reason_codes=tuple(r[9] or ()),
                label=r[10],
                channel=r[11],
                request_id=r[12],
                obligations=tuple(r[13] or ()),
                details={str(k): int(v) for k, v in dict(r[14] or {}).items()},
            )
            for r in raw
        ]
        page = records[:limit]
        token = encode_token(page[-1].at, page[-1].id) if len(records) > limit else None
        return page, token

    async def purge(self, now: datetime) -> int:
        """Delete records older than the retention period."""
        async with self._pool.connection() as conn:
            result = await conn.execute(
                "DELETE FROM gateway.decision_log WHERE at < %s", (now - self._retention,)
            )
            return int(result.rowcount)
