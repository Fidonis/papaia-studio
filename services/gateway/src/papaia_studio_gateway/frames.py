"""Frame sessions: the unit that carries an information-flow label (ADR-0020).

A *frame* is one running app instance: one user session, one app release,
one iframe. The shell asks for a frame when it creates the iframe
(``POST /gw/v1/frames``) and sends the opaque frame token with every RPC
call. The frame label starts at :data:`papaia_studio_gateway.ifc.BOTTOM`, because
the shell gives every frame a fresh iframe (PROTOCOL.md section 2), and rises
with everything the gateway hands to that frame.

Binding rules (checked on every call):

* the frame belongs to the calling session: a frame token copied to another
  user's browser (or replayed after logout) is refused and reported;
* the frame belongs to the resolved release: a frame of app A cannot be used
  to call as app B, so labels cannot be laundered across apps.

**Calls without a frame** (older shells) use an *implicit* frame keyed by
user and release instead of by iframe. The gateway cannot know how long such
an app instance has been holding data, so an implicit frame starts at the
app's ceiling label (every source it declares) instead of at bottom. This is
always safe and becomes precise once the shell sends frames;
``PAPAIA_STUDIO_IFC_REQUIRE_FRAMES`` refuses frame-less calls altogether.

Tokens are stored as SHA-256 digests, like session ids.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Protocol

from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool

from papaia_studio_gateway.ifc import Label

__all__ = [
    "Frame",
    "FrameStore",
    "MemoryFrameStore",
    "PostgresFrameStore",
    "implicit_frame_key",
]


def implicit_frame_key(tenant: str, user: str, app_id: str, release_id: str) -> bytes:
    """Key of the implicit frame of one user and release (``user`` is the pseudonym)."""
    material = "\x1f".join(("implicit", tenant, user, app_id, release_id))
    return hashlib.sha256(material.encode("utf-8")).digest()


@dataclass(frozen=True, slots=True)
class Frame:
    """One frame and its current label."""

    key: bytes
    tenant: str
    session_hash: bytes | None
    app_id: str
    release_id: str
    label: Label
    explicit: bool
    expires_at: datetime
    #: The Flow task this frame serves (S-18): set once when the shell opens
    #: the app for a task; the app can never point the frame at another one.
    task_id: str | None = None


class FrameStore(Protocol):
    """Persistence of frames (shared by all gateway replicas in production)."""

    async def create(self, frame: Frame) -> None:
        """Insert a frame."""
        ...

    async def get(self, key: bytes) -> Frame | None:
        """Load a frame by key."""
        ...

    async def raise_label(self, frame: Frame, label: Label, expires_at: datetime) -> Label:
        """Join ``label`` into the stored label (creating implicit frames); returns the result.

        Atomic: concurrent calls of the same frame never lose a raise.
        """
        ...

    async def delete_session(self, session_hash: bytes) -> None:
        """Drop the explicit frames of an ended session."""
        ...

    async def purge(self, now: datetime) -> int:
        """Remove expired frames."""
        ...


class MemoryFrameStore:
    """Process-local frames for tests and single-process development."""

    def __init__(self) -> None:
        self._rows: dict[bytes, Frame] = {}

    async def create(self, frame: Frame) -> None:
        """Insert a frame."""
        self._rows[frame.key] = frame

    async def get(self, key: bytes) -> Frame | None:
        """Load a frame."""
        return self._rows.get(key)

    async def raise_label(self, frame: Frame, label: Label, expires_at: datetime) -> Label:
        """Join the label in place."""
        current = self._rows.get(frame.key, frame)
        joined = current.label.join(label)
        self._rows[frame.key] = replace(
            current, label=joined, expires_at=max(current.expires_at, expires_at)
        )
        return joined

    async def delete_session(self, session_hash: bytes) -> None:
        """Drop explicit frames of a session."""
        for key in [k for k, v in self._rows.items() if v.session_hash == session_hash]:
            del self._rows[key]

    async def purge(self, now: datetime) -> int:
        """Remove expired frames."""
        expired = [k for k, v in self._rows.items() if v.expires_at <= now]
        for key in expired:
            del self._rows[key]
        return len(expired)


class PostgresFrameStore:
    """Frames in ``gateway.frames`` (migration 3; ``task_id`` since migration 7)."""

    def __init__(self, pool: AsyncConnectionPool[Any]) -> None:
        self._pool = pool

    async def create(self, frame: Frame) -> None:
        """Insert a frame."""
        async with self._pool.connection() as conn:
            await conn.execute(
                """
                INSERT INTO gateway.frames
                    (key_hash, tenant_id, session_hash, app_id, release_id, label, explicit,
                     created_at, expires_at, task_id)
                VALUES (%s, %s, %s, %s, %s, %s, %s, now(), %s, %s)
                ON CONFLICT (key_hash) DO NOTHING
                """,
                (
                    frame.key,
                    frame.tenant,
                    frame.session_hash,
                    frame.app_id,
                    frame.release_id,
                    Jsonb(frame.label.to_json()),
                    frame.explicit,
                    frame.expires_at,
                    frame.task_id,
                ),
            )

    async def get(self, key: bytes) -> Frame | None:
        """Load a frame."""
        async with self._pool.connection() as conn:
            result = await conn.execute(
                """
                SELECT tenant_id, session_hash, app_id, release_id, label, explicit, expires_at,
                       task_id
                FROM gateway.frames WHERE key_hash = %s
                """,
                (key,),
            )
            row = await result.fetchone()
        if row is None:
            return None
        tenant, session_hash, app_id, release_id, label, explicit, expires, task_id = row
        return Frame(
            key=key,
            tenant=tenant,
            session_hash=None if session_hash is None else bytes(session_hash),
            app_id=app_id,
            release_id=release_id,
            label=Label.from_json(label),
            explicit=bool(explicit),
            expires_at=expires,
            task_id=task_id,
        )

    async def raise_label(self, frame: Frame, label: Label, expires_at: datetime) -> Label:
        """Join under a row lock; implicit frames are created on first use."""
        async with self._pool.connection() as conn, conn.transaction():
            await conn.execute(
                """
                INSERT INTO gateway.frames
                    (key_hash, tenant_id, session_hash, app_id, release_id, label, explicit,
                     created_at, expires_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, now(), %s)
                ON CONFLICT (key_hash) DO NOTHING
                """,
                (
                    frame.key,
                    frame.tenant,
                    frame.session_hash,
                    frame.app_id,
                    frame.release_id,
                    Jsonb(frame.label.to_json()),
                    frame.explicit,
                    expires_at,
                ),
            )
            result = await conn.execute(
                "SELECT label, expires_at FROM gateway.frames WHERE key_hash = %s FOR UPDATE",
                (frame.key,),
            )
            row = await result.fetchone()
            current = Label.from_json(row[0]) if row is not None else frame.label
            joined = current.join(label)
            await conn.execute(
                """
                UPDATE gateway.frames SET label = %s, expires_at = greatest(expires_at, %s)
                WHERE key_hash = %s
                """,
                (Jsonb(joined.to_json()), expires_at, frame.key),
            )
        return joined

    async def delete_session(self, session_hash: bytes) -> None:
        """Drop explicit frames of a session."""
        async with self._pool.connection() as conn:
            await conn.execute(
                "DELETE FROM gateway.frames WHERE session_hash = %s AND explicit", (session_hash,)
            )

    async def purge(self, now: datetime) -> int:
        """Remove expired frames."""
        async with self._pool.connection() as conn:
            result = await conn.execute("DELETE FROM gateway.frames WHERE expires_at <= %s", (now,))
            return int(result.rowcount)
