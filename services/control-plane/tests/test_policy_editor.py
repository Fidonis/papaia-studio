"""Preset editor routes (C6) and the builder prompt pack (S3)."""

from __future__ import annotations

import time
from typing import Any

import yaml

from papaia_studio_control_plane.api.policy_editor import weakens
from papaia_studio_core.presets import load_preset

ADMIN = {"roles": ("platform_admin",)}


async def test_validate_and_diff(api: Any) -> None:
    preset = load_preset("midsize").model_dump(mode="json")
    good = await api.request(
        "POST",
        "/api/v1/presets:validate",
        "u-adm",
        claims=ADMIN,
        json={"yaml": yaml.safe_dump(preset)},
    )
    assert good.status_code == 200, good.text
    assert good.json()["valid"] is True and good.json()["errors"] == []
    assert good.json()["document"]["k_min"] == preset["k_min"]
    broken = {**preset, "k_min": 1}
    bad = await api.request(
        "POST",
        "/api/v1/presets:validate",
        "u-adm",
        claims=ADMIN,
        json={"yaml": yaml.safe_dump(broken)},
    )
    assert bad.json()["valid"] is False and bad.json()["errors"]
    assert bad.json()["errors"][0]["message_key"] == "preset.floor.k_min"
    # The parsed document comes back even below a floor, for the editor's form.
    assert bad.json()["document"]["k_min"] == 1
    garbage = await api.request(
        "POST", "/api/v1/presets:validate", "u-adm", claims=ADMIN, json={"yaml": "a: [1"}
    )
    assert garbage.json()["valid"] is False
    assert garbage.json()["document"] is None
    denied = await api.request(
        "POST", "/api/v1/presets:validate", "u-x", claims={}, json={"yaml": "x: 1"}
    )
    assert denied.status_code == 403

    weaker = {**preset, "name": "custom", "review_sample_rate": 0.05}
    proposed = await api.request(
        "POST",
        "/api/v1/policies",
        "u-adm",
        claims={**ADMIN, "auth_time": int(time.time())},
        json={"content": yaml.safe_dump(weaker)},
    )
    assert proposed.status_code == 201, proposed.text
    diff = await api.request(
        "GET", f"/api/v1/policies/{proposed.json()['id']}/diff", "u-adm", claims=ADMIN
    )
    assert diff.status_code == 200, diff.text
    changes = {c["field"]: c for c in diff.json()["changes"]}
    assert changes["review_sample_rate"]["weakens"] is True
    assert changes["name"]["weakens"] is False
    assert "-review_sample_rate" in diff.json()["unified_diff"]
    missing = await api.request(
        "GET", "/api/v1/policies/00000000-0000-0000-0000-000000000000/diff", "u-adm", claims=ADMIN
    )
    assert missing.status_code == 404


async def test_presets_answer_carries_editor_field_metadata(api: Any) -> None:
    response = await api.request("GET", "/api/v1/presets", "u-adm", claims=ADMIN)
    assert response.status_code == 200, response.text
    fields = {f["name"]: f for f in response.json()["fields"]}
    assert set(fields) == set(load_preset("midsize").model_dump())
    assert fields["k_min"]["floor_key"] == "preset.floor.k_min"
    assert fields["k_min"]["minimum"] == 5
    assert fields["offline_max_class"]["ceiling"] == "internal"
    assert fields["name"]["floor_key"] is None
    assert fields["max_tier"]["allowed"] == ["G", "T", "H", "K"]
    assert all(f["help_key"] == f"preset.help.{f['name']}" for f in fields.values())
    documents = response.json()["builtin_documents"]
    assert set(documents) == set(response.json()["builtin"])
    assert documents["small"]["name"] == "small"


async def test_preview_diff_of_an_unsaved_preset_marks_weakening_changes(api: Any) -> None:
    active = await api.request("GET", "/api/v1/presets", "u-adm", claims=ADMIN)
    preset = active.json()["active"]
    weaker = {**preset, "name": "draft", "k_min": preset["k_min"] + 5}
    weaker["review_sample_rate"] = 0.0
    preview = await api.request(
        "POST", "/api/v1/presets:diff", "u-adm", claims=ADMIN, json={"yaml": yaml.safe_dump(weaker)}
    )
    assert preview.status_code == 200, preview.text
    changes = {c["field"]: c for c in preview.json()["changes"]}
    assert changes["review_sample_rate"]["weakens"] is True
    assert changes["k_min"]["weakens"] is False
    assert "+k_min" in preview.json()["unified_diff"]
    # Nothing was proposed by previewing.
    listed = await api.request("GET", "/api/v1/policies", "u-adm", claims=ADMIN)
    assert all(p["name"] != "draft" for p in listed.json()["items"])


async def test_open_proposals_are_listed_beyond_the_first_page(api: Any) -> None:
    """The console's pending list asks ``status=proposed``; a full first page must not hide them."""
    preset = (await api.request("GET", "/api/v1/presets", "u-adm", claims=ADMIN)).json()["active"]
    for index in range(3):
        rejected = await api.request(
            "POST",
            "/api/v1/policies",
            "u-adm",
            claims=ADMIN,
            json={"content": yaml.safe_dump({**preset, "name": f"old-{index}"})},
        )
        assert rejected.status_code < 300, rejected.text
        decided = await api.request(
            "POST",
            f"/api/v1/policies/{rejected.json()['id']}:reject",
            "u-adm2",
            claims=ADMIN,
            json={"reason": "superseded in this test"},
        )
        assert decided.status_code < 300, decided.text
    proposed = await api.request(
        "POST",
        "/api/v1/policies",
        "u-adm",
        claims=ADMIN,
        json={"content": yaml.safe_dump({**preset, "name": "newest"})},
    )
    assert proposed.status_code < 300, proposed.text

    first_page = await api.request("GET", "/api/v1/policies?limit=2", "u-adm", claims=ADMIN)
    assert all(p["name"] != "newest" for p in first_page.json()["items"])
    open_ones = await api.request(
        "GET", "/api/v1/policies?status=proposed&limit=2", "u-adm", claims=ADMIN
    )
    assert open_ones.status_code == 200, open_ones.text
    assert [p["name"] for p in open_ones.json()["items"]] == ["newest"]
    bad = await api.request("GET", "/api/v1/policies?status=nonsense", "u-adm", claims=ADMIN)
    assert bad.status_code == 422


async def test_preview_diff_refuses_an_invalid_preset_and_outsiders(api: Any) -> None:
    preset = load_preset("midsize").model_dump(mode="json")
    below_floor = await api.request(
        "POST",
        "/api/v1/presets:diff",
        "u-adm",
        claims=ADMIN,
        json={"yaml": yaml.safe_dump({**preset, "k_min": 2})},
    )
    assert below_floor.status_code == 422
    assert below_floor.json()["code"] == "invalid_preset"
    outsider = await api.request(
        "POST", "/api/v1/presets:diff", "u-x", claims={}, json={"yaml": yaml.safe_dump(preset)}
    )
    assert outsider.status_code == 403


def test_weakening_rules() -> None:
    assert weakens("works_council.enabled", True, False)
    assert weakens("post_review.enabled", False, True)
    assert weakens("service_view_max_class", "internal", "confidential")
    assert not weakens("service_view_max_class", "confidential", "internal")
    assert weakens("k_min", 10, 5) and not weakens("k_min", 5, 10)
    assert not weakens("max_rows", 10, 5)
    assert weakens("review.T.approvers", ["team_reviewer", "iso"], ["team_reviewer"])
    assert weakens("works_council.allowed", [], ["x"])
    assert not weakens("other", [1], [2])
    assert weakens("escalation", "a", None)


async def test_prompt_pack(api: Any) -> None:
    for locale in ("de", "en"):
        response = await api.request(
            "GET", "/api/v1/builder/prompt-pack", "u-any", params={"locale": locale}
        )
        assert response.status_code == 200, response.text
        assert response.json()["locale"] == locale
        assert response.json()["markdown"]
        assert isinstance(response.json()["libraries"], list)
