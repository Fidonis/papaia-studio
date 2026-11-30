"""Page token handling and the bounded write overlay."""

from __future__ import annotations

import base64
import json
from decimal import Decimal

import pytest

from papaia_studio_demo_connector.data import CostCenter, build_dataset
from papaia_studio_demo_connector.store import (
    PageTokenError,
    PurchaseOverlay,
    decode_page_token,
    encode_page_token,
    paginate,
)


def test_page_token_round_trip() -> None:
    page_token = encode_page_token(40, ["q", 1])
    assert decode_page_token(page_token, ["q", 1]) == 40
    with pytest.raises(PageTokenError, match="different query"):
        decode_page_token(page_token, ["q", 2])


def _raw(payload: object) -> str:
    return base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")


@pytest.mark.parametrize(
    "page_token",
    [
        "x" * 201,
        "%%%",
        _raw([1]),
        _raw({"o": 1}),
        _raw({"o": -1, "q": "x"}),
        _raw({"o": True, "q": "x"}),
        _raw({"o": "1", "q": "x"}),
        base64.urlsafe_b64encode(b"\xff\xfe").decode(),
    ],
)
def test_malformed_page_tokens(page_token: str) -> None:
    with pytest.raises(PageTokenError):
        decode_page_token(page_token, "q")


def test_paginate() -> None:
    items = list(range(5))
    page, page_token = paginate(items, page_token=None, limit=2, query="q")
    assert page == [0, 1]
    assert page_token is not None
    page, page_token = paginate(items, page_token=page_token, limit=2, query="q")
    assert page == [2, 3]
    page, page_token = paginate(items, page_token=page_token, limit=2, query="q")
    assert page == [4]
    assert page_token is None


def test_overlay_is_bounded_and_keyed() -> None:
    dataset = build_dataset()
    overlay = PurchaseOverlay(dataset, capacity=3)
    for n in range(5):
        overlay.create(
            subject="alice",
            title=f"Item {n}",
            amount=Decimal("1.00"),
            cost_center=CostCenter.CC_100_SALES,
            justification="",
            client_reference=None,
        )
    created = overlay.all()[len(dataset.purchase_requests) :]
    assert [c.request.title for c in created] == ["Item 2", "Item 3", "Item 4"]  # type: ignore[union-attr]
    # Owner hashes are keyed per overlay: the same subject differs between processes.
    assert overlay.owner_hash("alice") != PurchaseOverlay(dataset).owner_hash("alice")
    assert "alice" not in repr(overlay.all()[-1])


def test_client_reference_is_scoped_to_caller() -> None:
    overlay = PurchaseOverlay(build_dataset())
    kwargs = {
        "title": "Pens",
        "amount": Decimal("2.00"),
        "cost_center": CostCenter.CC_500_IT,
        "justification": "",
        "client_reference": "same",
    }
    first, created_a = overlay.create(subject="alice", **kwargs)  # type: ignore[arg-type]
    second, created_b = overlay.create(subject="bob", **kwargs)  # type: ignore[arg-type]
    assert created_a and created_b
    assert first.request.request_id != second.request.request_id
