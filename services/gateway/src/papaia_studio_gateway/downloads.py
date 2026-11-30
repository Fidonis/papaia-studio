"""Pending export downloads, bound to the session that created them.

``export.create`` stores the rendered file and returns a download URL with a
random id. The download is only served to the same session, only once and
only for ``PAPAIA_STUDIO_EXPORT_TTL`` seconds; ids are stored as digests. Postgres
storage makes the link work on any replica; the memory store serves tests and
single-process development.

Each export also keeps the app, the frame and the label it was created under
(RT-02, third review round). The download link is for the person, but an
export id can also be attached to outbound mail; there the label must travel
with the file, because a fresh frame of the same session starts at the bottom
label and would otherwise mail a high-class export unchecked.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Protocol

from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool

from papaia_studio_gateway.crypto import token_digest
from papaia_studio_gateway.ifc import Label

__all__ = ["Download", "DownloadStore", "MemoryDownloadStore", "PostgresDownloadStore"]


@dataclass(frozen=True, slots=True)
class Download:
    """A stored export."""

    tenant: str
    session_hash: bytes
    filename: str
    media_type: str
    content: bytes
    expires_at: datetime
    #: App that created the export; another app of the session may not attach it.
    app_id: str
    #: Label of the exported data (the frame label joined with the rows' label).
    label: Label
    #: Frame the export was created in (``None`` for frameless legacy calls).
    frame_key: bytes | None = None


class DownloadStore(Protocol):
    """Storage of pending downloads."""

    async def put(self, download_id: str, download: Download) -> None:
        """Store a download."""
        ...

    async def take(self, download_id: str, session_hash: bytes, now: datetime) -> Download | None:
        """Remove and return the download if it belongs to the session and is fresh."""
        ...

    async def purge(self, now: datetime) -> None:
        """Remove expired downloads."""
        ...


class MemoryDownloadStore:
    """Process-local downloads."""

    def __init__(self) -> None:
        self._items: dict[bytes, Download] = {}

    async def put(self, download_id: str, download: Download) -> None:
        """Store a download."""
        self._items[token_digest(download_id)] = download

    async def take(self, download_id: str, session_hash: bytes, now: datetime) -> Download | None:
        """One-time retrieval for the owning session."""
        key = token_digest(download_id)
        item = self._items.get(key)
        if item is None or item.session_hash != session_hash:
            return None
        del self._items[key]
        return item if item.expires_at > now else None

    async def purge(self, now: datetime) -> None:
        """Remove expired downloads."""
        for key in [k for k, v in self._items.items() if v.expires_at <= now]:
            del self._items[key]


class PostgresDownloadStore:
    """Downloads in ``gateway.exports``."""

    def __init__(self, pool: AsyncConnectionPool[Any]) -> None:
        self._pool = pool

    async def put(self, download_id: str, download: Download) -> None:
        """Store a download."""
        async with self._pool.connection() as conn:
            await conn.execute(
                """
                INSERT INTO gateway.exports
                    (id_hash, tenant_id, session_hash, filename, media_type, content, expires_at,
                     app_id, label, frame_key)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    token_digest(download_id),
                    download.tenant,
                    download.session_hash,
                    download.filename,
                    download.media_type,
                    download.content,
                    download.expires_at,
                    download.app_id,
                    Jsonb(download.label.to_json()),
                    download.frame_key,
                ),
            )

    async def take(self, download_id: str, session_hash: bytes, now: datetime) -> Download | None:
        """Delete and return the row if it belongs to the session and is fresh."""
        async with self._pool.connection() as conn:
            result = await conn.execute(
                """
                DELETE FROM gateway.exports
                WHERE id_hash = %s AND session_hash = %s
                RETURNING tenant_id, filename, media_type, content, expires_at,
                          app_id, label, frame_key
                """,
                (token_digest(download_id), session_hash),
            )
            row = await result.fetchone()
        if row is None:
            return None
        tenant, filename, media_type, content, expires, app_id, label, frame_key = row
        if expires <= now:
            return None
        # Rows written before migration 5 have no app or label: they get an
        # empty app id (never matches) and the most restrictive label.
        return Download(
            tenant,
            session_hash,
            filename,
            media_type,
            bytes(content),
            expires,
            app_id=app_id or "",
            label=Label.from_json(label),
            frame_key=bytes(frame_key) if frame_key is not None else None,
        )

    async def purge(self, now: datetime) -> None:
        """Remove expired downloads."""
        async with self._pool.connection() as conn:
            await conn.execute("DELETE FROM gateway.exports WHERE expires_at <= %s", (now,))


def expiry(now: datetime, ttl_seconds: int) -> datetime:
    """Expiry time for a new download."""
    return now + timedelta(seconds=ttl_seconds)
