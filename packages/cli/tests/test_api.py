"""The control-plane client against the contract-checked fake, plus error mapping."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
import respx

from papaia_studio_cli.api import ApiClient, FileChange, Release, idempotency_key, problem_from
from papaia_studio_cli.errors import ApiError, CliError, error_json, plain_message_for
from papaia_studio_cli.messages import code_message, normalize_locale, status_message

API = "https://tools.example.com/api/v1"


@pytest.fixture
async def http() -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient() as client:
        yield client


@pytest.fixture
def api(http: httpx.AsyncClient, server: str) -> ApiClient:
    return ApiClient(server, "tok", http)


async def test_find_app_pages_and_sends_bearer(
    cp: Any, api: ApiClient, sample_files: dict[str, bytes]
) -> None:
    for slug in ("one-app", "two-app", "purchase-requests"):
        cp.add_app(slug, sample_files)
    found = await api.find_app("purchase-requests")
    assert found is not None
    assert found.slug == "purchase-requests"
    assert await api.find_app("missing-app") is None
    request = cp.router.calls[0].request
    assert request.headers["Authorization"] == "Bearer tok"
    assert request.url.params["mine"] == "true"
    assert any("page_token" in str(c.request.url) for c in cp.router.calls)


async def test_create_app_with_files_and_idempotency(cp: Any, api: ApiClient) -> None:
    created = await api.create_app(
        slug="new-app", name="New", team="purchasing", files={"a.txt": b"A"}, via="cli"
    )
    assert created.slug == "new-app"
    assert cp.head_files(cp.apps[created.id]) == {"a.txt": b"A"}
    headers = cp.router.calls[-1].request.headers
    assert len(headers["Idempotency-Key"]) == 64
    drafts = await api.list_drafts(created.id)
    assert [d.name for d in drafts] == ["main"]


async def test_drafts_commits_and_files(
    cp: Any, api: ApiClient, sample_files: dict[str, bytes]
) -> None:
    app = cp.add_app("purchase-requests", sample_files)
    main = await api.get_draft(app.id, "main")
    created = await api.create_draft(app.id, "layout")
    assert created.name == "layout"
    commit = await api.commit(
        app.id,
        draft="layout",
        parent=created.head_sha,
        message="Change",
        changes=[FileChange("app.js", b"x"), FileChange("index.html", None)],
        via="cli",
    )
    assert commit.via == "cli"
    assert commit.parent_sha == created.head_sha
    files = await api.list_files(app.id, commit.sha)
    assert files == {"papaia-studio.yaml": len(sample_files["papaia-studio.yaml"]), "app.js": 1}
    assert await api.read_file(app.id, commit.sha, "app.js") == b"x"
    snapshot = await api.snapshot(app.id, main.head_sha)
    assert snapshot == sample_files
    history = await api.list_commits(app.id, "layout")
    assert {c.draft for c in history} == {"layout"}
    with pytest.raises(CliError) as info:
        await api.get_draft(app.id, "nope")
    assert info.value.code == "draft_not_found"


async def test_stale_parent_is_a_conflict(
    cp: Any, api: ApiClient, sample_files: dict[str, bytes]
) -> None:
    app = cp.add_app("purchase-requests", sample_files)
    with pytest.raises(ApiError) as info:
        await api.commit(
            app.id,
            draft="main",
            parent="0" * 40,
            message="m",
            changes=[FileChange("a", b"1")],
            via="cli",
        )
    assert info.value.code == "draft_moved"
    assert "latest state" in plain_message_for(info.value)


async def test_read_file_rejects_traversal_before_any_request(
    cp: Any, api: ApiClient, sample_files: dict[str, bytes]
) -> None:
    app = cp.add_app("purchase-requests", sample_files)
    with pytest.raises(CliError, match="not valid"):
        await api.read_file(app.id, "a" * 40, "../secret")
    with pytest.raises(CliError, match="invalid"):
        await api.get_app("..")
    assert cp.calls == []


async def test_releases_and_detail(cp: Any, api: ApiClient, sample_files: dict[str, bytes]) -> None:
    app = cp.add_app("purchase-requests", sample_files)
    first = cp.add_release(app)
    cp.add_release(app)
    releases = await api.list_releases(app.id, app.current_release_id)
    assert [r.number for r in releases] == [2, 1]
    assert releases[0].current
    assert releases[0].to_dict()["version"] == 2
    detail = await api.get_release(app.id, first["id"])
    assert detail.manifest["metadata"]["slug"] == "purchase-requests"


async def test_catalog_calls(cp: Any, api: ApiClient) -> None:
    body = {"name": "erp", "url": "https://erp/mcp", "auth_mode": "gateway_sts", "audience": "erp"}
    await api.put_document("connectors", "erp", body)
    assert [c["name"] for c in await api.list_collection("connectors")] == ["erp"]
    pins = await api.put_tools("erp", [{"name": "orders", "data_class": "internal"}])
    assert pins[0]["name"] == "orders"
    assert (await api.list_tools("erp"))[0]["data_class"] == "internal"
    assert (await api.presets())["active_name"] == "midsize"
    await api.propose_policy("name: custom\n")
    assert cp.policies == ["name: custom\n"]
    assert (await api.me())["sub"] == "user-1"


@respx.mock
async def test_problem_details_are_mapped(api: ApiClient) -> None:
    respx.get(f"{API}/me").respond(
        403,
        json={"status": 403, "code": "forbidden", "reason_code": "user_forbidden"},
        headers={"Retry-After": "3"},
    )
    with pytest.raises(ApiError) as info:
        await api.me()
    assert info.value.effective_code == "user_forbidden"
    assert info.value.retry_after == 3
    assert "access to this data" in str(info.value)


def test_problem_from_validation_and_findings() -> None:
    response = httpx.Response(
        422,
        json={
            "code": "validation_failed",
            "errors": [{"loc": ["body", "team"], "msg": "x"}, "junk"],
            "findings": [{"code": "secret_detected"}, 1],
        },
    )
    error = problem_from(response)
    assert error.fields == ("body.team",)
    assert error.findings == ({"code": "secret_detected"},)
    assert "body.team" in plain_message_for(error)
    assert problem_from(httpx.Response(500, content=b"<html>")).code is None
    assert problem_from(httpx.Response(500, json=[1])).effective_code == "http_500"


@respx.mock
async def test_bad_answers_and_transport_errors(api: ApiClient) -> None:
    respx.get(f"{API}/me").respond(200, content=b"not json")
    with pytest.raises(CliError, match="unreadable"):
        await api.me()
    respx.get(f"{API}/me").respond(200, json=[1])
    with pytest.raises(CliError, match="unreadable"):
        await api.me()
    respx.get(f"{API}/connectors").respond(200, json={"items": []})
    with pytest.raises(CliError, match="unreadable"):
        await api.list_collection("connectors")
    respx.get(f"{API}/apps").respond(200, json={"items": "x"})
    with pytest.raises(CliError, match="unreadable"):
        await api.find_app("x")
    respx.get(f"{API}/apps").respond(200, json={"items": [{"id": 1}]})
    with pytest.raises(CliError, match="unexpected"):
        await api.find_app("x")
    respx.get(f"{API}/apps/a1").respond(204)
    with pytest.raises(CliError, match="unexpected"):
        await api.get_app("a1")
    respx.get(f"{API}/me").mock(side_effect=httpx.ConnectError("down"))
    with pytest.raises(CliError, match="Cannot reach") as info:
        await api.me()
    assert info.value.code == "unreachable"


@respx.mock
async def test_page_limit(api: ApiClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("papaia_studio_cli.api._MAX_PAGES", 2)
    respx.get(f"{API}/apps").respond(200, json={"items": [], "next_page_token": "again"})
    with pytest.raises(CliError, match="too many pages"):
        await api.find_app("x")


@respx.mock
async def test_list_files_and_release_shape_errors(api: ApiClient) -> None:
    respx.get(f"{API}/apps/a/commits/c/files").respond(200, json={"commit": "c", "files": []})
    with pytest.raises(CliError, match="unexpected"):
        await api.list_files("a", "c")
    with pytest.raises(ValueError, match="number"):
        Release.parse({"number": True})
    respx.put(f"{API}/connectors/x/tools").respond(200, json={"weird": True})
    assert await api.put_tools("x", [{"name": "t"}]) == []


def test_file_change_wire_form() -> None:
    assert FileChange("a", None).to_wire() == {"path": "a", "content_base64": None}
    assert FileChange("a", None).digest is None
    assert FileChange("a", b"x").to_wire()["content_base64"] == "eA=="


def test_idempotency_key_is_stable() -> None:
    assert idempotency_key({"b": 1, "a": 2}) == idempotency_key({"a": 2, "b": 1})
    assert idempotency_key("x") != idempotency_key("y")


# -- plain-language messages -----------------------------------------------------------
@pytest.mark.parametrize(
    ("error", "text"),
    [
        (ApiError(401), "papaia-studio login"),
        (ApiError(403), "not allowed"),
        (ApiError(404), "does not exist"),
        (ApiError(410), "does not exist"),
        (ApiError(409), "changed this"),
        (ApiError(409, code="draft_moved"), "this draft"),
        (ApiError(412), "changed this"),
        (ApiError(413), "too large"),
        (ApiError(422), "wrong form"),
        (ApiError(429, retry_after=7), "Wait 7 seconds"),
        (ApiError(429), "Wait a moment"),
        (ApiError(500), "server had a problem"),
        (ApiError(503), "server had a problem"),
        (ApiError(418), "could not be completed"),
        (ApiError(403, code="killed"), "switched off"),
        (ApiError(403, code="forbidden", reason_code="killed"), "switched off"),
        (ApiError(403, code="channel_forbidden"), "only possible in the papaia Studio console"),
        (ApiError(403, code="not-a-reason"), "not allowed"),
    ],
)
def test_plain_messages(error: ApiError, text: str) -> None:
    assert text in plain_message_for(error)


def test_plain_messages_follow_locale() -> None:
    assert "Organisation" in plain_message_for(ApiError(403, code="class_policy"), "de-DE")
    assert "Entwurf" in plain_message_for(ApiError(409, code="draft_moved"), "de_AT.UTF-8")
    assert "Sekunden" in plain_message_for(ApiError(429, retry_after=2), "de")
    assert "Felder" in plain_message_for(ApiError(422, fields=["body.x"]), "de")
    assert normalize_locale(None) == "en"
    assert normalize_locale("fr_FR") == "en"
    assert code_message(None, "en") is None
    assert code_message("unknown", "en") is None
    assert "Anfrage" in status_message(418, "de")


def test_error_json_shape() -> None:
    assert error_json("m", "c", 409) == {"error": {"message": "m", "code": "c", "status": 409}}
    assert error_json("m", None) == {"error": {"message": "m", "code": None}}
