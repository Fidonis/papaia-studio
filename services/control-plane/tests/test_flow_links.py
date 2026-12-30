"""Links between apps and papaia Flow ("Prozesse"): derived per release, joined with targets."""

from __future__ import annotations

from typing import Any

import yaml

TEAM = "controlling"


def manifest_yaml(slug: str, *, permissions: list[dict[str, Any]]) -> str:
    """A team app like the fixtures' one, with the given permissions."""
    manifest = {
        "apiVersion": "papaia-studio/v1",
        "kind": "App",
        "metadata": {"slug": slug, "name": slug.title(), "team": TEAM, "purpose": "Leave"},
        "spec": {
            "runtime": "static",
            "entry": "index.html",
            "visibility": {"reach": "team", "groups": [TEAM]},
            "permissions": permissions,
        },
    }
    return yaml.safe_dump(manifest, sort_keys=False)


PADMIN = {"roles": ("platform_admin",), "person": "p-admin"}
PADMIN2 = {"roles": ("platform_admin",), "person": "p-admin2"}
STRANGER = {"groups": ("elsewhere",), "person": "p-zoe"}

PERMISSIONS: list[dict[str, Any]] = [
    {"kind": "view", "view": "open-orders"},
    {"kind": "egress", "channel": "flow", "targets": ["leave"]},
]

CODE = "<script type=module>await studio.task.complete({decision: 'approve'})</script>"


async def _app_in_review(flow: Any) -> tuple[str, dict[str, Any]]:
    await flow.register_view()
    app = await flow.create_app("leave-board")
    await flow.set_owners(app["id"])
    await flow.commit(
        app["id"],
        {
            "papaia-studio.yaml": manifest_yaml("leave-board", permissions=PERMISSIONS),
            "index.html": CODE,
        },
    )
    response = await flow.request_release(app["id"])
    assert response.status_code == 201, response.text
    return str(app["id"]), dict(response.json())


async def _enable(flow: Any) -> None:
    spec = {"channel": "flow", "target": "leave", "workflow": "leave-request", "mode": "start"}
    proposed = await flow.api.request(
        "PUT", "/api/v1/config/egress-targets/leave", "u-padm", claims=PADMIN, json={"spec": spec}
    )
    assert proposed.status_code == 202, proposed.text
    change = proposed.json()["change_id"]
    decided = await flow.api.request(
        "POST", f"/api/v1/config-changes/{change}:approve", "u-padm2", claims=PADMIN2
    )
    assert decided.status_code == 200, decided.text


async def test_the_release_under_review_shows_its_links(flow: Any) -> None:
    app_id, release = await _app_in_review(flow)
    path = f"/api/v1/apps/{app_id}/flow-links"
    owner = await flow.api.request(
        "GET", path, flow.AUTHOR, claims=flow.author_claims(), params={"release_id": release["id"]}
    )
    assert owner.status_code == 200, owner.text
    body = owner.json()
    assert body["release_id"] == release["id"]
    kinds = [(link["kind"], link["direction"], link["target"]) for link in body["links"]]
    assert kinds == [("start", "app_starts", "leave"), ("task", "flow_uses", None)]
    start = body["links"][0]
    assert (start["enabled"], start["workflow"], start["runs_as"]) == (False, None, "person")
    # Nothing in force yet: the app has no release in force.
    current = await flow.api.request("GET", path, flow.AUTHOR, claims=flow.author_claims())
    assert current.status_code == 200
    assert (current.json()["release_id"], current.json()["links"]) == (None, [])


async def test_a_target_in_force_names_the_workflow(flow: Any) -> None:
    app_id, release = await _app_in_review(flow)
    await _enable(flow)
    answer = await flow.api.request(
        "GET",
        f"/api/v1/apps/{app_id}/flow-links",
        "u-padm",
        claims=PADMIN,
        params={"release_id": release["id"]},
    )
    assert answer.status_code == 200, answer.text
    start = answer.json()["links"][0]
    assert (start["enabled"], start["workflow"], start["mode"]) == (True, "leave-request", "start")


async def test_people_who_may_not_see_the_app_learn_nothing(flow: Any) -> None:
    app_id, release = await _app_in_review(flow)
    stranger = await flow.api.request(
        "GET", f"/api/v1/apps/{app_id}/flow-links", "u-zoe", claims=STRANGER
    )
    assert stranger.status_code == 404
    other = await flow.api.request(
        "GET",
        f"/api/v1/apps/{app_id}/flow-links",
        flow.AUTHOR,
        claims=flow.author_claims(),
        params={"release_id": "00000000-0000-0000-0000-000000000000"},
    )
    assert other.status_code == 404


async def test_the_overview_lists_apps_with_links_only(flow: Any) -> None:
    await _app_in_review(flow)
    # Without a release in force the overview has nothing to say.
    empty = await flow.api.request("GET", "/api/v1/flow-links", "u-padm", claims=PADMIN)
    assert (empty.status_code, empty.json()) == (200, [])
