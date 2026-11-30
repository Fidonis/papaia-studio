"""Query helpers over the immutable dataset plus a bounded write overlay.

Writes (``create_purchase_request``) go into an in-memory overlay that is
lost on restart. That is intended: the demo connector is a sandbox, and a
restart returns every training environment to the documented state.

The overlay is bounded (oldest entries are evicted) so that a looping app in
a preview cannot grow memory without limit. Callers are recorded only as a
keyed hash of their ``sub`` with a per-process random key: the overlay can
answer "was this created by the caller?" without holding real user ids,
and the hashes become meaningless when the process ends.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
from collections import OrderedDict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Final

from papaia_studio_demo_connector.data import (
    CostCenter,
    Dataset,
    PurchaseRequest,
    PurchaseStatus,
)

__all__ = [
    "MAX_CREATED_REQUESTS",
    "CreatedRequest",
    "PageTokenError",
    "PurchaseOverlay",
    "decode_page_token",
    "encode_page_token",
    "paginate",
]

MAX_CREATED_REQUESTS: Final = 500
_MAX_PAGE_TOKEN_LENGTH: Final = 200


class PageTokenError(ValueError):
    """The page token is malformed or belongs to a different query."""


def _fingerprint(query: object) -> str:
    raw = json.dumps(query, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def encode_page_token(offset: int, query: object) -> str:
    """Opaque page token bound to the query it was issued for.

    Binding prevents a client from reusing a page token with different filters
    and silently skipping or repeating records.
    """
    payload = json.dumps({"o": offset, "q": _fingerprint(query)}, separators=(",", ":"))
    return base64.urlsafe_b64encode(payload.encode("ascii")).decode("ascii").rstrip("=")


def decode_page_token(page_token: str, query: object) -> int:
    """Offset encoded in ``page_token``; raises :class:`PageTokenError` when invalid."""
    if len(page_token) > _MAX_PAGE_TOKEN_LENGTH:
        raise PageTokenError("page_token too long")
    try:
        padded = page_token + "=" * (-len(page_token) % 4)
        data = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")))
    except (ValueError, UnicodeError) as exc:
        raise PageTokenError("malformed page_token") from exc
    if not isinstance(data, dict) or set(data) != {"o", "q"}:
        raise PageTokenError("malformed page_token")
    offset = data["o"]
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise PageTokenError("malformed page_token")
    if data["q"] != _fingerprint(query):
        raise PageTokenError("page_token belongs to a different query")
    return offset


def paginate[T](
    items: Sequence[T], *, page_token: str | None, limit: int, query: object
) -> tuple[list[T], str | None]:
    """Slice ``items`` for one page and compute the next page token."""
    offset = decode_page_token(page_token, query) if page_token else 0
    page = list(items[offset : offset + limit])
    following = offset + limit
    next_page_token = encode_page_token(following, query) if following < len(items) else None
    return page, next_page_token


@dataclass(frozen=True, slots=True)
class CreatedRequest:
    """A request created through the write tool, with its owner hash."""

    request: PurchaseRequest
    owner: str
    client_reference: str | None


@dataclass
class PurchaseOverlay:
    """Purchase requests created during this process's lifetime."""

    dataset: Dataset
    capacity: int = MAX_CREATED_REQUESTS
    _key: bytes = field(default_factory=lambda: secrets.token_bytes(32), init=False, repr=False)
    _created: OrderedDict[str, CreatedRequest] = field(default_factory=OrderedDict, init=False)
    _counter: int = field(default=0, init=False)

    def owner_hash(self, subject: str) -> str:
        """Keyed, per-process hash of a subject id."""
        return hmac.new(self._key, subject.encode("utf-8"), hashlib.sha256).hexdigest()

    def all(self) -> list[CreatedRequest | PurchaseRequest]:
        """Seed records followed by created ones, oldest first."""
        return [*self.dataset.purchase_requests, *self._created.values()]

    def create(
        self,
        *,
        subject: str,
        title: str,
        amount: Decimal,
        cost_center: CostCenter,
        justification: str,
        client_reference: str | None,
        today: date | None = None,
    ) -> tuple[CreatedRequest, bool]:
        """Create a request; returns ``(record, created)``.

        A repeated ``client_reference`` from the same caller returns the
        existing record (idempotent retry) instead of creating a duplicate.
        """
        owner = self.owner_hash(subject)
        if client_reference is not None:
            for existing in self._created.values():
                if existing.owner == owner and existing.client_reference == client_reference:
                    return existing, False
        self._counter += 1
        request_id = f"PR-9{self._counter:05d}"
        record = CreatedRequest(
            request=PurchaseRequest(
                request_id=request_id,
                title=title,
                amount=amount,
                cost_center=cost_center,
                department="Sandbox",
                requester="Sandbox user",
                status=PurchaseStatus.SUBMITTED,
                created=today or date.today(),
                justification=justification,
            ),
            owner=owner,
            client_reference=client_reference,
        )
        self._created[request_id] = record
        while len(self._created) > self.capacity:
            self._created.popitem(last=False)
        return record, True
