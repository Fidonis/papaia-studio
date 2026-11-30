"""Keyset pagination: both orders walk every row exactly once, tokens stay positional."""

from __future__ import annotations

from typing import Any

import pytest

from papaia_studio_control_plane.errors import ProblemError
from papaia_studio_control_plane.pagination import decode_token, page_params

OWNER = "u-owner"


async def _register(api: Any, count: int) -> list[str]:
    await api.request("GET", "/api/v1/me", OWNER)
    names = []
    for index in range(count):
        name = f"Tool {index:02d}"
        created = await api.request(
            "POST",
            "/api/v1/legacy-tools",
            OWNER,
            json={
                "name": name,
                "kind": "spreadsheet",
                "location": f"share://finance/{index}",
                "team": "finance",
                "accountable": OWNER,
                "data_class": "internal",
            },
        )
        assert created.status_code == 201, created.text
        names.append(name)
    return names


async def _walk(api: Any, **params: Any) -> tuple[list[str], int]:
    """All names over every page, and the number of pages."""
    names: list[str] = []
    pages = 0
    token: str | None = None
    while True:
        query = {**params, **({} if token is None else {"page_token": token})}
        response = await api.request("GET", "/api/v1/legacy-tools", OWNER, params=query)
        assert response.status_code == 200, response.text
        body = response.json()
        names.extend(item["name"] for item in body["items"])
        pages += 1
        token = body["next_page_token"]
        if token is None:
            return names, pages


async def test_both_orders_walk_every_row_once(api: Any) -> None:
    created = await _register(api, 5)

    oldest_first, pages = await _walk(api, limit=2)
    assert oldest_first == created
    assert pages == 3

    # The default is unchanged: oldest first.
    explicit, _ = await _walk(api, limit=2, order="asc")
    assert explicit == created

    newest_first, pages = await _walk(api, limit=2, order="desc")
    assert newest_first == list(reversed(created))
    assert pages == 3

    single = await api.request(
        "GET", "/api/v1/legacy-tools", OWNER, params={"limit": 50, "order": "desc"}
    )
    assert [item["name"] for item in single.json()["items"]] == list(reversed(created))
    assert single.json()["next_page_token"] is None


async def test_unknown_order_is_rejected(api: Any) -> None:
    await api.request("GET", "/api/v1/me", OWNER)
    response = await api.request("GET", "/api/v1/legacy-tools", OWNER, params={"order": "newest"})
    assert response.status_code == 422


def test_page_params_carry_the_order() -> None:
    assert page_params(limit=10, page_token=None, order="desc").order == "desc"
    assert page_params(limit=10, page_token=None, order="asc").after is None


def test_malformed_token_is_a_problem() -> None:
    with pytest.raises(ProblemError):
        decode_token("not-a-token")
