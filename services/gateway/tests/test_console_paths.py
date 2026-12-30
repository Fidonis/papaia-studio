"""Addresses of the console: old paths, named targets and object checks (S-25, PLT-74).

The old paths answer ``308`` to the new ones with the query kept; the named
targets of Studio's catalog entry resolve, and a target that names an object
answers ``200`` only when the object exists for the person, the kit's state
"Nicht gefunden oder nicht erlaubt" otherwise.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
import yaml
from gateway_testkit import Harness, build_harness, default_identity
from issuer_double import IssuerDouble
from papaia_kit.catalog import ServicesReader, content_hash, parse_services, resolve_from
from papaia_kit.ui.admin_map import load_admin_map
from test_console_frame import HTML, _frame
from test_console_nav import MANAGER_URL, _catalog
from test_data_handover import AUDIENCE, DATA, HandoverControlPlane
from test_flow_steps import FLOW, TASK_URL, TOKEN_ENDPOINT, _config, _task

from papaia_studio_core.qualification import QualificationLevel
from papaia_studio_gateway.assistant_auth import JwksSource
from papaia_studio_gateway.claims import ClaimMapping
from papaia_studio_gateway.console_nav import PAGES
from papaia_studio_gateway.console_paths import ADMIN_URL, MOVED, TARGETS, moved_to
from papaia_studio_gateway.controlplane import TokenExchangeConfig
from papaia_studio_gateway.routes_handover import DataHandover, HandoverAuth

REPO = Path(__file__).resolve().parents[3]
MANIFEST = REPO / "deploy" / "papaia-addon" / "papaia-app.yaml"
BUNDLE = "/assets/index-Bx1.js"
APP = "0b7c3a52-5f0e-4d43-9a43-3c1d6f3b9a10"
FOREIGN = "5d2f9b1e-2c4a-4f1b-8f3e-1a2b3c4d5e6f"
STUDIO_URL = "https://studio.example.test"

ADMIN = default_identity(roles=frozenset({"employee", "platform_admin"}))
USER = default_identity(roles=frozenset({"employee"}), qualification=QualificationLevel.Q1)


class TargetsControlPlane(HandoverControlPlane):
    """The control plane with its handover routes; ``foreign_apps`` answer ``404``."""


def _studio_catalog() -> dict[str, Any]:
    """The reference catalog with Studio's entry as the core renders it from the manifest."""
    catalog = _catalog()
    ui = _manifest_ui()
    for service in catalog["services"]:
        if service["id"] == "studio":
            entry = service["ui"][0]
            entry.pop("targets", None)
            entry["public_url"] = f"{STUDIO_URL}/"
            entry["targets"] = ui["targets"]
            entry["admin_url"] = ui["admin_url"]
            service["content_hash"] = content_hash(service)
    return catalog


def _manifest_ui() -> dict[str, Any]:
    manifest = yaml.safe_load(MANIFEST.read_text(encoding="utf-8"))
    (entry,) = [e for e in manifest["exposes"] if e.get("kind") == "ui"]
    (ui,) = entry["ui"]
    return dict(ui)


async def _close(h: Harness) -> None:
    await h.client.aclose()
    for closer in h.gateway.closers:
        await closer()


@pytest.fixture
def control_plane() -> TargetsControlPlane:
    plane = TargetsControlPlane()
    plane.foreign_apps.add(FOREIGN)
    return plane


@pytest.fixture
async def console(control_plane: TargetsControlPlane, tmp_path: Path) -> AsyncIterator[Harness]:
    folder = tmp_path / "platform"
    folder.mkdir()
    (folder / "services.json").write_text(json.dumps(_catalog()), encoding="utf-8")
    h = build_harness(
        control_plane, console=_frame(catalog=ServicesReader(folder / "services.json"))
    )
    yield h
    await _close(h)


# --- old paths --------------------------------------------------------------------------------

#: S-25: every old path and where it leads now.
OLD_TO_NEW = [
    ("/my-apps", "/apps"),
    ("/my-apps/new", "/apps/new"),
    (f"/my-apps/{APP}", f"/apps/{APP}"),
    (f"/my-apps/{APP}/versions", f"/apps/{APP}/versions"),
    ("/builder", "/build/new"),
    ("/builder/developers", "/build/developers"),
    (f"/builder/{APP}", f"/build/{APP}"),
    ("/inbox", "/tasks"),
    ("/admin/catalog", "/admin/integrations/catalog"),
    ("/admin/kill-switches", "/admin/emergency-stop"),
    ("/admin/kill-switches/k-1", "/admin/emergency-stop/k-1"),
    ("/admin/halt", "/admin/emergency-stop"),
    ("/admin/stop", "/admin/emergency-stop"),
    ("/admin/connections", "/admin/integrations"),
    ("/admin/connect", "/admin/integrations"),
    ("/admin/data-flows", "/admin/data-paths"),
    ("/review", "/reviews"),
]


@pytest.mark.parametrize(("old", "new"), OLD_TO_NEW)
async def test_each_old_path_answers_308_to_its_new_path(
    console: Harness, old: str, new: str
) -> None:
    await console.login(ADMIN)
    response = await console.client.get(old, headers=HTML, follow_redirects=False)
    assert response.status_code == 308, old
    assert response.headers["location"] == new
    assert response.headers["cache-control"] == "no-store"


@pytest.mark.parametrize(("old", "new"), OLD_TO_NEW)
def test_the_table_of_moves_names_every_old_path(old: str, new: str) -> None:
    assert moved_to(old) == new


async def test_the_query_is_kept_with_the_from_parameter(console: Harness) -> None:
    await console.login(ADMIN)
    query = "from=data%3Aanalysis%3Anach-region~3&tab=views"
    response = await console.client.get(
        f"/my-apps/{APP}?{query}", headers=HTML, follow_redirects=False
    )
    assert response.status_code == 308
    assert response.headers["location"] == f"/apps/{APP}?{query}"


async def test_an_old_path_moves_before_the_sign_in(console: Harness) -> None:
    # A saved address keeps working: the browser first learns the new one.
    response = await console.client.get("/inbox?x=1", headers=HTML, follow_redirects=False)
    assert response.status_code == 308
    assert response.headers["location"] == "/tasks?x=1"


@pytest.mark.parametrize(
    "path",
    [
        "/builder/mcp",
        "/builder/mcp/x",
        "/my-appsx",
        "/inbox/7",
        "/builder/../admin",
        "/my-apps//x",
        "/admin/halt/x",
    ],
)
def test_other_paths_do_not_move(path: str) -> None:
    assert moved_to(path) is None


def test_a_move_keeps_the_letter_case_of_the_rest_but_not_of_the_old_part() -> None:
    assert moved_to("/My-Apps/AbC") == "/apps/AbC"


def test_every_own_move_of_the_kit_admin_map_is_in_the_table() -> None:
    admin = load_admin_map()
    for old, (to, to_target) in admin.redirects.items():
        if to is not None:
            assert moved_to(old) == to, old
        else:
            assert to_target is not None
            assert moved_to(old) is None, old


async def test_the_old_audit_log_moves_to_the_manager(console: Harness) -> None:
    await console.login(ADMIN)
    response = await console.client.get("/admin/audit", headers=HTML, follow_redirects=False)
    assert response.status_code == 308
    assert response.headers["location"] == f"{MANAGER_URL}/audit?module=studio"


def test_no_new_path_is_an_old_path_again() -> None:
    for move in MOVED:
        assert moved_to(move.new) is None, move


def test_the_navigation_names_only_new_paths() -> None:
    for page in PAGES:
        if page.path is not None:
            assert moved_to(page.path) is None, page.path
    paths = {p.path for p in PAGES}
    assert {"/apps", "/build/new", "/tasks", "/admin/emergency-stop"} <= paths
    assert {"/admin/integrations", "/admin/data-paths"} <= paths


# --- named targets ----------------------------------------------------------------------------


def test_the_manifest_declares_the_targets_of_the_gateway() -> None:
    ui = _manifest_ui()
    declared = {name: dict(spec) for name, spec in ui["targets"].items()}
    expected: dict[str, dict[str, str]] = {}
    for target in TARGETS:
        spec = {"pattern": target.pattern}
        if target.after_done is not None:
            spec["after_done"] = target.after_done
        expected[target.name] = spec
    assert declared == expected
    assert ui["admin_url"] == ADMIN_URL == "/admin/emergency-stop"
    assert set(declared) == {"overview", "app", "app_run", "draft", "handover", "tasks", "task"}


@pytest.mark.parametrize(
    ("target", "key", "path"),
    [
        ("overview", "-", "/"),
        ("app", APP, f"/apps/{APP}"),
        ("app_run", APP, f"/run/{APP}"),
        ("draft", APP, f"/build/{APP}"),
        ("handover", APP, f"/handover/{APP}"),
        ("tasks", "-", "/tasks"),
        ("task", "7", "/tasks/7"),
        ("admin", "-", "/admin/emergency-stop"),
    ],
)
def test_every_target_resolves_in_the_catalog(target: str, key: str, path: str) -> None:
    catalog = parse_services(json.dumps(_studio_catalog()).encode())
    found = resolve_from(catalog, f"studio:{target}:{key}")
    assert found is not None, target
    assert found.url == f"{STUDIO_URL}{path}"
    # The kit vectors refuse foreign return values; they never become an address.
    for value in ("https://example.org", "//example.org", "unbekannt:x:1"):
        assert resolve_from(catalog, value) is None


async def test_lists_and_the_emergency_stop_open_for_the_persons_of_their_rule(
    console: Harness,
) -> None:
    await console.login(USER)
    assert (await console.client.get("/tasks", headers=HTML)).status_code == 200
    refused = await console.client.get(f"{ADMIN_URL}", headers=HTML)
    assert refused.status_code == 403
    assert 'data-pk-state="not_found"' in refused.text
    await console.login(ADMIN)
    assert (await console.client.get(ADMIN_URL, headers=HTML)).status_code == 200


@pytest.mark.parametrize("path", [f"/apps/{APP}", f"/run/{APP}", f"/apps/{APP}/versions"])
async def test_an_app_target_opens_for_a_person_who_may_see_the_app(
    console: Harness, control_plane: TargetsControlPlane, path: str
) -> None:
    await console.login(USER)
    response = await console.client.get(path, headers=HTML)
    assert response.status_code == 200, path
    assert BUNDLE in response.text
    assert f"/api/v1/apps/{APP}" in control_plane.seen_paths


@pytest.mark.parametrize(
    "path",
    [f"/apps/{FOREIGN}", f"/run/{FOREIGN}", f"/build/{FOREIGN}", f"/apps/{FOREIGN}/versions"],
)
async def test_an_app_the_person_may_not_see_is_forbidden_or_not_found(
    console: Harness, path: str
) -> None:
    await console.login(USER)
    response = await console.client.get(path, headers=HTML)
    assert response.status_code == 403, path
    assert 'data-pk-state="not_found"' in response.text
    assert "Nicht gefunden oder nicht erlaubt" in response.text
    assert BUNDLE not in response.text
    # The address of the refused object is not repeated on the page.
    assert FOREIGN not in response.text.split('data-pk-zone="nav"', 1)[-1].split("</nav>", 1)[-1]


@pytest.mark.parametrize("value", ["x", "1;drop", APP.upper() + "0", "%2e%2e"])
async def test_a_malformed_object_id_is_refused_without_asking(
    console: Harness, control_plane: TargetsControlPlane, value: str
) -> None:
    await console.login(USER)
    before = len(control_plane.seen_paths)
    response = await console.client.get(f"/apps/{value}", headers=HTML)
    assert response.status_code == 403
    assert not [p for p in control_plane.seen_paths[before:] if p.startswith("/api/v1/apps/")]


async def test_a_draft_opens_for_its_author(
    console: Harness, control_plane: TargetsControlPlane
) -> None:
    await console.login(USER)
    response = await console.client.get(f"/build/{APP}", headers=HTML)
    assert response.status_code == 200
    assert f"/api/v1/apps/{APP}/drafts" in control_plane.seen_paths


@pytest.mark.parametrize("path", ["/build/new", "/build/developers", "/build/catalog", "/apps/new"])
async def test_own_pages_beside_an_object_are_no_object(
    console: Harness, control_plane: TargetsControlPlane, path: str
) -> None:
    await console.login(USER)
    before = len(control_plane.seen_paths)
    assert (await console.client.get(path, headers=HTML)).status_code == 200
    assert not [p for p in control_plane.seen_paths[before:] if p.startswith("/api/v1/apps/")]


async def test_an_unreachable_control_plane_leaves_the_page_to_its_error_state(
    console: Harness, control_plane: TargetsControlPlane
) -> None:
    await console.login(USER)
    control_plane.fail = True
    response = await console.client.get(f"/apps/{APP}", headers=HTML)
    # Not a refusal: the page loads and shows the error with "Erneut versuchen".
    assert response.status_code == 200
    assert BUNDLE in response.text


# --- handover ---------------------------------------------------------------------------------


def _with_data(h: Harness) -> None:
    h.gateway.data_handover = DataHandover(
        auth=HandoverAuth(
            issuer="https://idp.example.com/realms/papaia",
            audience=AUDIENCE,
            parties=frozenset({"papaia-data-ui"}),
            token_keys=JwksSource(None, document={"keys": []}),
            claims=ClaimMapping(),
        ),
        data_url=DATA,
        exchange=TokenExchangeConfig.model_validate(
            {
                "kind": "rfc8693",
                "token_endpoint": TOKEN_ENDPOINT,
                "client_id": "papaia-studio-gateway",
                "client_secret_ref": "env:PAPAIA_STUDIO_SECRET_DATA",
                "audience": "papaia-data",
            }
        ),
    )


def _handover(plane: TargetsControlPlane, sub: str) -> str:
    handover_id = str(uuid.uuid4())
    plane.handovers[handover_id] = {
        "id": handover_id,
        "sub": sub,
        "state": "received",
        "draft_id": str(uuid.uuid4()),
        "object": {},
        "refusal_code": None,
    }
    return handover_id


async def test_a_handover_opens_only_for_the_person_it_was_made_for(
    console: Harness, control_plane: TargetsControlPlane
) -> None:
    _with_data(console)
    await console.login(USER)
    own = _handover(control_plane, USER.sub)
    other = _handover(control_plane, "u-someone-else")
    assert (await console.client.get(f"/handover/{own}", headers=HTML)).status_code == 200
    refused = await console.client.get(f"/handover/{other}", headers=HTML)
    assert refused.status_code == 403
    assert 'data-pk-state="not_found"' in refused.text
    # Reading the landing changes nothing at the handover.
    assert control_plane.handovers[own]["state"] == "received"


async def test_without_data_there_is_no_handover(console: Harness) -> None:
    await console.login(USER)
    response = await console.client.get(f"/handover/{APP}", headers=HTML)
    assert response.status_code == 403


# --- task -------------------------------------------------------------------------------------


@pytest.fixture
async def with_flow(control_plane: TargetsControlPlane, tmp_path: Path) -> AsyncIterator[Harness]:
    h = build_harness(control_plane, flow=_config(), console=_frame())
    h.gateway.rpc._secrets = type(h.gateway.rpc._secrets)(  # noqa: SLF001
        {"PAPAIA_STUDIO_SECRET_FLOW": "s"}
    )
    await h.gateway.state.poll_once()
    yield h
    await _close(h)


@pytest.mark.parametrize(
    ("answer", "status"),
    [
        (httpx.Response(200, json=_task()), 200),
        (httpx.Response(403, json={"code": "FLOW-APPROVAL-NOT-ASSIGNED"}), 403),
        (httpx.Response(404, json={"code": "FLOW-TASK-NOT-FOUND"}), 403),
    ],
)
async def test_a_task_opens_only_for_its_assignee(
    with_flow: Harness, answer: httpx.Response, status: int
) -> None:
    await with_flow.login(USER)
    with respx.mock() as router:
        router.post(TOKEN_ENDPOINT).mock(side_effect=IssuerDouble())
        flow = router.get(TASK_URL).mock(return_value=answer)
        response = await with_flow.client.get("/tasks/7", headers=HTML)
    assert response.status_code == status
    assert flow.called
    if status == 403:
        assert 'data-pk-state="not_found"' in response.text


async def test_a_malformed_task_id_never_reaches_flow(with_flow: Harness) -> None:
    await with_flow.login(USER)
    with respx.mock(assert_all_called=False) as router:
        flow = router.get(url__startswith=FLOW)
        response = await with_flow.client.get("/tasks/x7", headers=HTML)
    assert response.status_code == 403
    assert not flow.called
