"""Flow egress targets (ADR-0071): complete, validated and carried in the policy bundle."""

from __future__ import annotations

from typing import Any

import pytest

PADMIN = {"roles": ("platform_admin",), "person": "p-admin"}
PADMIN2 = {"roles": ("platform_admin",), "person": "p-admin2"}
INTERNAL = {"Authorization": "Bearer " + "i" * 40}
FLOW = {
    "channel": "flow",
    "target": "leave",
    "url": "http://papaia-flow-api:8080",
    "connector": "flow",
    "workflow": "leave-request",
    "mode": "start",
    "max_class": "personal",
}


async def _put(api: Any, name: str, spec: dict[str, Any]) -> Any:
    return await api.request(
        "PUT",
        f"/api/v1/config/egress-targets/{name}",
        "u-padm",
        claims=PADMIN,
        json={
            "apiVersion": "papaia-studio/v1",
            "kind": "EgressTarget",
            "metadata": {"name": name},
            "spec": spec,
        },
    )


@pytest.mark.parametrize(
    ("spec", "code"),
    [
        ({**FLOW, "workflow": None}, "egress_flow_incomplete"),
        ({**FLOW, "connector": None}, "egress_flow_incomplete"),
        ({**FLOW, "mode": "signal"}, "egress_flow_signal"),
        ({**FLOW, "signal": "approved"}, "egress_flow_signal"),
        (
            {"channel": "workflow", "target": "hook", "url": "https://h.example", "mode": "start"},
            "egress_flow_fields",
        ),
        ({"channel": "workflow", "target": "hook", "url": "http://h.example"}, "egress_url_https"),
    ],
)
async def test_incomplete_or_mixed_targets_are_refused(
    api: Any, spec: dict[str, Any], code: str
) -> None:
    response = await _put(api, "bad", spec)
    assert response.status_code == 422, response.text
    assert response.json()["code"] == code


async def test_flow_targets_reach_the_bundle(api: Any) -> None:
    signal = {**FLOW, "target": "approve", "mode": "signal", "signal": "approved"}
    for name, spec in (("leave", FLOW), ("approve", signal)):
        proposed = await _put(api, name, spec)
        assert proposed.status_code in {200, 202}, proposed.text
        change = proposed.json().get("change_id")
        if change:
            decided = await api.request(
                "POST", f"/api/v1/config-changes/{change}:approve", "u-padm2", claims=PADMIN2
            )
            assert decided.status_code == 200, decided.text
    bundle = await api.client.get(
        "/internal/v1/policy-bundle", params={"tenant": "acme"}, headers=INTERNAL
    )
    targets = {t["target"]: t for t in bundle.json()["egress_targets"]}
    assert targets["leave"] == FLOW
    assert targets["approve"]["mode"] == "signal"
    assert targets["approve"]["signal"] == "approved"
