"""The shell's confirmation of writes into connections (S-04 no. 3, STU-03-A3, PLT-72).

An app never writes into a connection on its own: a call of a writing
function first comes back as ``confirmation_required`` with what the shell
shows in its own dialog (connection, function, object, class) and a sealed
*confirmation token*. Only the shell holds the token: the bridge takes it out
of the answer before anything reaches the app, shows the dialog outside the
app frame and repeats the call with the token in the envelope, never in the
app's ``params``. Without that repeat nothing is sent to the source.

A token is bound to one session, app release, connector, function and the
exact arguments (``request_hash``), lives 60 seconds and is accepted once
(the shared once-only store of the gateway). An *undo token* is the same
thing issued with the receipt of a reversible write: bound to the reversing
function with the same arguments and valid for the kit's undo window (15 s).
"""

from __future__ import annotations

import hashlib
import json
import secrets
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Final, Literal

from papaia_studio_gateway.assistant_auth import JtiStore, MemoryJtiStore
from papaia_studio_gateway.crypto import CryptoError, SealedBox

__all__ = [
    "CONFIRM_TTL",
    "TOKEN_PATTERN",
    "UNDO_TTL",
    "ConfirmBinding",
    "ConfirmationError",
    "WriteConfirmations",
    "request_hash",
]

#: Validity of a confirmation token (spec S-04 no. 3).
CONFIRM_TTL: Final = 60
#: Undo window of the kit's patterns (``timing.undo_window_s``, at least 10 s).
UNDO_TTL: Final = 15
#: Envelope field ``confirm``: base64url of the sealed claims.
TOKEN_PATTERN: Final = r"^[A-Za-z0-9_-]{40,1024}$"  # noqa: S105 - a pattern, not a secret
_PURPOSE: Final = "papaia-studio/write-confirm/v1"

Kind = Literal["confirm", "undo"]


class ConfirmationError(Exception):
    """The token is unreadable, expired, used, or bound to another request."""


def request_hash(connector: str, tool: str, args: Mapping[str, Any]) -> str:
    """SHA-256 over the canonical JSON of what will be sent to the source."""
    canonical = json.dumps(
        {"connector": connector, "tool": tool, "args": args},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class ConfirmBinding:
    """Who confirms what: the session, the frame, the release and the exact request."""

    session_hash: str
    #: The dialog stands over one open page of the app; another one asks for itself.
    frame: str
    app_id: str
    release_id: str
    request: str


@dataclass(frozen=True, slots=True)
class Redeemed:
    """An accepted token."""

    kind: Kind


class WriteConfirmations:
    """Issues and redeems confirmation and undo tokens."""

    def __init__(
        self,
        sealed: SealedBox,
        once: JtiStore | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._sealed = sealed
        self._once: JtiStore = once if once is not None else MemoryJtiStore()
        self._clock = clock

    def issue(self, binding: ConfirmBinding, *, kind: Kind = "confirm") -> str:
        """A sealed, single-use token for exactly this request."""
        ttl = CONFIRM_TTL if kind == "confirm" else UNDO_TTL
        claims = {
            "k": kind,
            "jti": secrets.token_urlsafe(18),
            "exp": int((self._clock() + timedelta(seconds=ttl)).timestamp()),
            "sid": binding.session_hash,
            "frm": binding.frame,
            "app": binding.app_id,
            "rel": binding.release_id,
            "req": binding.request,
        }
        return self._sealed.seal_json(claims, purpose=_PURPOSE)

    async def redeem(self, token: str, binding: ConfirmBinding) -> Redeemed:
        """Accept ``token`` once for ``binding``; raise :class:`ConfirmationError` otherwise."""
        try:
            claims = self._sealed.open_json(token, purpose=_PURPOSE)
        except (CryptoError, ValueError) as exc:
            raise ConfirmationError("unreadable") from exc
        if not isinstance(claims, dict):
            raise ConfirmationError("unreadable")
        now = self._clock()
        exp = claims.get("exp")
        if not isinstance(exp, int) or exp <= int(now.timestamp()):
            raise ConfirmationError("expired")
        expected = {
            "sid": binding.session_hash,
            "frm": binding.frame,
            "app": binding.app_id,
            "rel": binding.release_id,
            "req": binding.request,
        }
        if any(claims.get(key) != value for key, value in expected.items()):
            raise ConfirmationError("other_request")
        kind = claims.get("k")
        jti = claims.get("jti")
        if kind not in ("confirm", "undo") or not isinstance(jti, str):
            raise ConfirmationError("unreadable")
        expires = datetime.fromtimestamp(exp, UTC)
        if not await self._once.remember_jti(f"write-confirm:{jti}", expires):
            raise ConfirmationError("used")
        return Redeemed(kind=kind)
