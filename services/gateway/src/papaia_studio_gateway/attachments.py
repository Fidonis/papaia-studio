"""Photo attachments captured through the shell (S6, ADR-0042).

The app frame never gets camera access. The shell captures or picks a photo,
scales and re-encodes it as JPEG (which already drops EXIF) and uploads it
with ``POST /gw/v1/attachments``. The gateway does not trust that step:

* the body must be a JPEG (magic bytes ``FF D8 FF``), at most 10 MiB, at most
  4096 pixels on each edge (read from the frame header, not from the client);
* every metadata segment (``APP1`` to ``APP15`` and comments) is removed
  before storage, so location and device data never reach the database even
  from a modified shell; ``APP0`` (JFIF) stays because decoders rely on it;
* the release must declare ``media:photo``; the attachment's label is the
  ``media`` permission's declared class (the photo is new data from the
  person; the class says how sensitive the author expects it to be).

Attachments belong to one app and one person (``owner_sub``). Somebody else
reads one only through an entry: when they may read a row that holds the photo
(grants and row scope of the table, ADR-0104). Knowing the id is no right.
Store columns of type ``attachment`` accept only ids the writer may read
themselves, so nobody gains a photo by writing its id into an own row. Reading
one through ``media.read`` or ``GET /gw/v1/attachments/{id}`` raises the frame
label.
Erasure requests and table retention cover them (``owner_sub``, ``expires_at``).

Since ADR-0117 the same table holds files the person picked in the shell
(``kind = 'file'``): a PDF, a picture, a text or an Office document that
passed the content checks of :mod:`papaia_studio_gateway.file_safety`. A file
has a ``status``: ``pending`` while the scanner reads it, ``clean`` when it may
be read; an infected file is deleted at once and never readable. Only clean
records leave the gateway. A file nobody put into an entry within a day is
removed (``purge``), and deleting the last entry that holds a file deletes the
file (:meth:`AttachmentStore.delete_ids`).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any, Final, Literal, Protocol

from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool

from papaia_studio_gateway.ifc import Label

__all__ = [
    "MAX_ATTACHMENT_BYTES",
    "MAX_EDGE",
    "PENDING_GRACE",
    "UNATTACHED_GRACE",
    "AttachmentError",
    "AttachmentRecord",
    "AttachmentStore",
    "MemoryAttachmentStore",
    "PostgresAttachmentStore",
    "inspect_jpeg",
]

MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024
MAX_EDGE = 4096
#: A file still ``pending`` after this long lost its scan (a restart): removed.
PENDING_GRACE: Final = timedelta(hours=1)
#: A file that no entry holds after this long was picked and never saved: removed.
UNATTACHED_GRACE: Final = timedelta(days=1)

AttachmentKind = Literal["photo", "file"]
AttachmentStatus = Literal["pending", "clean"]
_SOF_MARKERS = frozenset(range(0xC0, 0xD0)) - {0xC4, 0xC8, 0xCC}
_STANDALONE = frozenset({0x01, *range(0xD0, 0xD8)})


class AttachmentError(ValueError):
    """The upload is not an acceptable JPEG photo."""


@dataclass(frozen=True, slots=True)
class AttachmentRecord:
    """One stored attachment."""

    id: str
    tenant: str
    app_id: str
    release_id: str
    owner_sub: str
    mime: str
    size_bytes: int
    width: int
    height: int
    label: Label
    data: bytes
    created_at: datetime
    expires_at: datetime | None = None
    #: ``photo`` (shell camera, S6) or ``file`` (shell file dialog, ADR-0117).
    kind: AttachmentKind = "photo"
    #: The person's file name, cleaned, with the extension of the found type.
    name: str | None = None
    status: AttachmentStatus = "clean"
    #: Name of the scanner that read the file; ``None`` when none is configured.
    scanned_by: str | None = None
    #: When an entry first held it; ``None`` until then.
    attached_at: datetime | None = None

    @property
    def readable(self) -> bool:
        """Only clean records are handed out."""
        return self.status == "clean"


def inspect_jpeg(data: bytes) -> tuple[bytes, int, int]:  # noqa: PLR0912 - one branch per marker
    """Validate a baseline or progressive JPEG and strip its metadata.

    Returns ``(clean bytes, width, height)``. Walks the marker segments up to
    the start of scan; anything malformed is refused rather than repaired.
    """
    if len(data) > MAX_ATTACHMENT_BYTES:
        raise AttachmentError("photo is larger than 10 MiB")
    if len(data) < 4 or data[:3] != b"\xff\xd8\xff":  # noqa: PLR2004
        raise AttachmentError("not a JPEG image")
    out = bytearray(b"\xff\xd8")
    i = 2
    width = height = 0
    while i < len(data):
        if data[i] != 0xFF:  # noqa: PLR2004
            raise AttachmentError("malformed JPEG segment")
        marker = data[i + 1] if i + 1 < len(data) else -1
        if marker == 0xFF:  # noqa: PLR2004 - fill byte
            i += 1
            continue
        if marker in _STANDALONE:
            out += data[i : i + 2]
            i += 2
            continue
        if marker == -1 or i + 4 > len(data):
            raise AttachmentError("truncated JPEG")
        length = int.from_bytes(data[i + 2 : i + 4], "big")
        end = i + 2 + length
        if length < 2 or end > len(data):  # noqa: PLR2004
            raise AttachmentError("truncated JPEG segment")
        if marker in _SOF_MARKERS:
            if length < 7:  # noqa: PLR2004
                raise AttachmentError("malformed JPEG frame header")
            height = int.from_bytes(data[i + 5 : i + 7], "big")
            width = int.from_bytes(data[i + 7 : i + 9], "big")
        is_metadata = 0xE1 <= marker <= 0xEF or marker == 0xFE  # noqa: PLR2004
        if not is_metadata:
            out += data[i:end]
        if marker == 0xDA:  # noqa: PLR2004 - start of scan: entropy-coded data follows
            out += data[end:]
            break
        i = end
    else:
        raise AttachmentError("JPEG has no image data")
    if width <= 0 or height <= 0:
        raise AttachmentError("JPEG has no frame header")
    if width > MAX_EDGE or height > MAX_EDGE:
        raise AttachmentError("photo is larger than 4096 pixels on an edge")
    return bytes(out), width, height


def new_attachment_id() -> str:
    """A random attachment id."""
    return str(uuid.uuid4())


class AttachmentStore(Protocol):
    """Persistence of attachments."""

    async def put(self, record: AttachmentRecord) -> None:
        """Store a new attachment."""
        ...

    async def get(self, tenant: str, attachment_id: str) -> AttachmentRecord | None:
        """Load by id within a tenant."""
        ...

    async def labels(self, tenant: str, app_id: str, ids: list[str]) -> dict[str, Label]:
        """Labels of the given ids that exist for this app (others are absent)."""
        ...

    async def owners(self, tenant: str, app_id: str, ids: list[str]) -> dict[str, str]:
        """``owner_sub`` of the given ids that exist for this app (others are absent)."""
        ...

    async def delete_owner(self, tenant: str, owner_sub: str) -> int:
        """Erase every attachment of a person (subject request)."""
        ...

    async def purge(self, now: datetime) -> int:
        """Remove attachments past their retention, lost scans and files never saved."""
        ...

    async def mark_clean(self, tenant: str, attachment_id: str, scanned_by: str | None) -> None:
        """A pending file passed the scan."""
        ...

    async def attach(self, tenant: str, app_id: str, ids: list[str], now: datetime) -> None:
        """Entries hold these attachments now (first time only)."""
        ...

    async def delete_ids(self, tenant: str, app_id: str, ids: list[str], kind: str) -> int:
        """Delete attachments of one kind by id (an infected file, a deleted entry's file)."""
        ...

    async def usage(self, tenant: str, app_id: str) -> int:
        """Bytes of the app's attachments."""
        ...

    async def usage_by_app(self, tenant: str) -> dict[str, int]:
        """Bytes of attachments per app of ``tenant``."""
        ...


class MemoryAttachmentStore:
    """Process-local store for tests and development."""

    def __init__(self) -> None:
        self.rows: dict[str, AttachmentRecord] = {}

    async def put(self, record: AttachmentRecord) -> None:
        """Store."""
        self.rows[record.id] = replace(record)

    async def get(self, tenant: str, attachment_id: str) -> AttachmentRecord | None:
        """Load."""
        row = self.rows.get(attachment_id)
        return row if row is not None and row.tenant == tenant else None

    async def labels(self, tenant: str, app_id: str, ids: list[str]) -> dict[str, Label]:
        """Labels of the app's own attachments."""
        return {
            i: r.label
            for i in ids
            if (r := self.rows.get(i)) is not None and r.tenant == tenant and r.app_id == app_id
        }

    async def owners(self, tenant: str, app_id: str, ids: list[str]) -> dict[str, str]:
        """Owners of the app's own attachments."""
        return {
            i: r.owner_sub
            for i in ids
            if (r := self.rows.get(i)) is not None and r.tenant == tenant and r.app_id == app_id
        }

    async def delete_owner(self, tenant: str, owner_sub: str) -> int:
        """Erase a person's attachments."""
        gone = [k for k, v in self.rows.items() if v.tenant == tenant and v.owner_sub == owner_sub]
        for key in gone:
            del self.rows[key]
        return len(gone)

    async def purge(self, now: datetime) -> int:
        """Remove expired attachments, lost scans and files never saved."""
        gone = [k for k, v in self.rows.items() if _expired(v, now)]
        for key in gone:
            del self.rows[key]
        return len(gone)

    async def mark_clean(self, tenant: str, attachment_id: str, scanned_by: str | None) -> None:
        """Mark a pending file clean."""
        row = self.rows.get(attachment_id)
        if row is not None and row.tenant == tenant:
            self.rows[attachment_id] = replace(row, status="clean", scanned_by=scanned_by)

    async def attach(self, tenant: str, app_id: str, ids: list[str], now: datetime) -> None:
        """Record the first entry that holds each id."""
        for i in ids:
            row = self.rows.get(i)
            if (
                row is not None
                and row.tenant == tenant
                and row.app_id == app_id
                and row.attached_at is None
            ):
                self.rows[i] = replace(row, attached_at=now)

    async def delete_ids(self, tenant: str, app_id: str, ids: list[str], kind: str) -> int:
        """Delete by id within the app and kind."""
        gone = [
            i
            for i in ids
            if (r := self.rows.get(i)) is not None
            and r.tenant == tenant
            and r.app_id == app_id
            and r.kind == kind
        ]
        for key in gone:
            del self.rows[key]
        return len(gone)

    async def usage(self, tenant: str, app_id: str) -> int:
        """Bytes of the app's attachments."""
        return sum(
            r.size_bytes for r in self.rows.values() if r.tenant == tenant and r.app_id == app_id
        )

    async def usage_by_app(self, tenant: str) -> dict[str, int]:
        """Bytes of attachments per app of ``tenant`` (storage report, ADR-0118)."""
        found: dict[str, int] = {}
        for r in self.rows.values():
            if r.tenant == tenant:
                found[r.app_id] = found.get(r.app_id, 0) + r.size_bytes
        return found


def _expired(row: AttachmentRecord, now: datetime) -> bool:
    if row.expires_at is not None and row.expires_at <= now:
        return True
    if row.status == "pending" and row.created_at <= now - PENDING_GRACE:
        return True
    return (
        row.kind == "file" and row.attached_at is None and row.created_at <= now - UNATTACHED_GRACE
    )


_COLUMNS = (
    "id, tenant_id, app_id, release_id, owner_sub, mime, size_bytes, width, height, label, "
    "data, created_at, expires_at, kind, name, status, scanned_by, attached_at"
)


def _from_row(row: Any) -> AttachmentRecord:
    return AttachmentRecord(
        id=str(row[0]),
        tenant=row[1],
        app_id=row[2],
        release_id=row[3],
        owner_sub=row[4],
        mime=row[5],
        size_bytes=int(row[6]),
        width=int(row[7] or 0),
        height=int(row[8] or 0),
        label=Label.from_json(row[9]),
        data=bytes(row[10]),
        created_at=row[11],
        expires_at=row[12],
        kind="file" if row[13] == "file" else "photo",
        name=row[14],
        status="clean" if row[15] == "clean" else "pending",
        scanned_by=row[16],
        attached_at=row[17],
    )


class PostgresAttachmentStore:
    """Table ``gateway.app_attachments`` (migration 4, files since migration 9)."""

    def __init__(self, pool: AsyncConnectionPool[Any]) -> None:
        self._pool = pool

    async def put(self, record: AttachmentRecord) -> None:
        """Insert."""
        async with self._pool.connection() as conn:
            await conn.execute(
                f"INSERT INTO gateway.app_attachments ({_COLUMNS}) "  # noqa: S608 - fixed list
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    record.id,
                    record.tenant,
                    record.app_id,
                    record.release_id,
                    record.owner_sub,
                    record.mime,
                    record.size_bytes,
                    record.width,
                    record.height,
                    Jsonb(record.label.to_json()),
                    record.data,
                    record.created_at,
                    record.expires_at,
                    record.kind,
                    record.name,
                    record.status,
                    record.scanned_by,
                    record.attached_at,
                ),
            )

    async def get(self, tenant: str, attachment_id: str) -> AttachmentRecord | None:
        """Load by id."""
        try:
            key = uuid.UUID(attachment_id)
        except ValueError:
            return None
        async with self._pool.connection() as conn:
            result = await conn.execute(
                f"SELECT {_COLUMNS} FROM gateway.app_attachments "  # noqa: S608 - fixed list
                "WHERE tenant_id = %s AND id = %s",
                (tenant, key),
            )
            row = await result.fetchone()
        return None if row is None else _from_row(row)

    async def labels(self, tenant: str, app_id: str, ids: list[str]) -> dict[str, Label]:
        """Labels of the app's own attachments."""
        keys = []
        for value in ids:
            try:
                keys.append(uuid.UUID(value))
            except ValueError:
                continue
        if not keys:
            return {}
        async with self._pool.connection() as conn:
            result = await conn.execute(
                "SELECT id, label FROM gateway.app_attachments "
                "WHERE tenant_id = %s AND app_id = %s AND id = ANY(%s)",
                (tenant, app_id, keys),
            )
            rows = await result.fetchall()
        return {str(r[0]): Label.from_json(r[1]) for r in rows}

    async def owners(self, tenant: str, app_id: str, ids: list[str]) -> dict[str, str]:
        """Owners of the app's own attachments."""
        async with self._pool.connection() as conn:
            result = await conn.execute(
                "SELECT id::text, owner_sub FROM gateway.app_attachments "
                "WHERE tenant_id = %s AND app_id = %s AND id::text = ANY(%s)",
                (tenant, app_id, ids),
            )
            return {str(r[0]): str(r[1]) for r in await result.fetchall()}

    async def delete_owner(self, tenant: str, owner_sub: str) -> int:
        """Erase a person's attachments."""
        async with self._pool.connection() as conn:
            result = await conn.execute(
                "DELETE FROM gateway.app_attachments WHERE tenant_id = %s AND owner_sub = %s",
                (tenant, owner_sub),
            )
            return int(result.rowcount)

    async def purge(self, now: datetime) -> int:
        """Remove expired attachments, lost scans and files never saved."""
        async with self._pool.connection() as conn:
            result = await conn.execute(
                "DELETE FROM gateway.app_attachments WHERE expires_at <= %s"
                " OR (status = 'pending' AND created_at <= %s)"
                " OR (kind = 'file' AND attached_at IS NULL AND created_at <= %s)",
                (now, now - PENDING_GRACE, now - UNATTACHED_GRACE),
            )
            return int(result.rowcount)

    async def mark_clean(self, tenant: str, attachment_id: str, scanned_by: str | None) -> None:
        """Mark a pending file clean."""
        async with self._pool.connection() as conn:
            await conn.execute(
                "UPDATE gateway.app_attachments SET status = 'clean', scanned_by = %s "
                "WHERE tenant_id = %s AND id = %s",
                (scanned_by, tenant, uuid.UUID(attachment_id)),
            )

    async def attach(self, tenant: str, app_id: str, ids: list[str], now: datetime) -> None:
        """Record the first entry that holds each id."""
        if not ids:
            return
        async with self._pool.connection() as conn:
            await conn.execute(
                "UPDATE gateway.app_attachments SET attached_at = %s "
                "WHERE tenant_id = %s AND app_id = %s AND id::text = ANY(%s) "
                "AND attached_at IS NULL",
                (now, tenant, app_id, ids),
            )

    async def delete_ids(self, tenant: str, app_id: str, ids: list[str], kind: str) -> int:
        """Delete by id within the app and kind."""
        if not ids:
            return 0
        async with self._pool.connection() as conn:
            result = await conn.execute(
                "DELETE FROM gateway.app_attachments "
                "WHERE tenant_id = %s AND app_id = %s AND kind = %s AND id::text = ANY(%s)",
                (tenant, app_id, kind, ids),
            )
            return int(result.rowcount)

    async def usage_by_app(self, tenant: str) -> dict[str, int]:
        """Bytes of attachments per app of ``tenant`` (storage report, ADR-0118)."""
        async with self._pool.connection() as conn:
            result = await conn.execute(
                "SELECT app_id, SUM(size_bytes) FROM gateway.app_attachments "
                "WHERE tenant_id = %s GROUP BY app_id",
                (tenant,),
            )
            rows = await result.fetchall()
        return {str(r[0]): int(r[1]) for r in rows}

    async def usage(self, tenant: str, app_id: str) -> int:
        """Bytes of the app's attachments."""
        async with self._pool.connection() as conn:
            result = await conn.execute(
                "SELECT COALESCE(SUM(size_bytes), 0) FROM gateway.app_attachments "
                "WHERE tenant_id = %s AND app_id = %s",
                (tenant, app_id),
            )
            row = await result.fetchone()
        return int(row[0]) if row is not None else 0
