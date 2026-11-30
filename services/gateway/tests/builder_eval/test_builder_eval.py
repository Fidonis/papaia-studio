"""Builder evaluation: golden descriptions replayed through the screens pipeline.

Generic checks for every case: the result is schema-valid, uses only sources
the author may use, derives a valid manifest and carries a computed
governance. Each case adds its own expectations (views, tables, block types,
tier, notes, repair rounds, summary text).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from builder_eval.harness import (
    CASES,
    EvalRun,
    generic_problems,
    load_case,
    replay,
    run_case,
)


def _views(screens: dict[str, Any]) -> list[str]:
    return sorted(
        {str(s["view"]) for s in (screens.get("sources") or {}).values() if s.get("kind") == "view"}
    )


def _expectation_problems(case: dict[str, Any], run: EvalRun) -> list[str]:
    assert run.outcome is not None
    outcome = run.outcome
    expect = case.get("expect", {})
    problems: list[str] = []
    if "views" in expect and _views(outcome.screens) != sorted(expect["views"]):
        problems.append(f"views {_views(outcome.screens)} != {sorted(expect['views'])}")
    tables = [str(t["name"]) for t in outcome.screens.get("tables") or []]
    if "tables" in expect and tables != expect["tables"]:
        problems.append(f"tables {tables} != {expect['tables']}")
    types = {str(b["type"]) for s in outcome.screens["screens"] for b in s.get("blocks") or []}
    missing = set(expect.get("block_types", [])) - types
    if missing:
        problems.append(f"missing block types {sorted(missing)}")
    if "tier" in expect and outcome.governance["tier"] != expect["tier"]:
        problems.append(f"tier {outcome.governance['tier']} != {expect['tier']}")
    if "data_class" in expect and outcome.governance["data_class"] != expect["data_class"]:
        problems.append(f"class {outcome.governance['data_class']} != {expect['data_class']}")
    kinds = sorted({str(p["kind"]) for p in outcome.manifest_spec["permissions"]})
    if "permissions" in expect and kinds != sorted(expect["permissions"]):
        problems.append(f"permissions {kinds} != {sorted(expect['permissions'])}")
    if "notes" in expect and len(outcome.notes) != expect["notes"]:
        problems.append(f"notes {outcome.notes!r}")
    if "repair_rounds" in expect and outcome.repair_rounds != expect["repair_rounds"]:
        problems.append(f"repair rounds {outcome.repair_rounds}")
    if "summary_contains" in expect and expect["summary_contains"] not in outcome.summary:
        problems.append(f"summary {outcome.summary!r}")
    reasons = " ".join(outcome.governance["reasons"])
    if "reason_contains" in expect and expect["reason_contains"] not in reasons:
        problems.append(f"reasons {reasons!r}")
    return problems


def test_there_are_about_twenty_golden_cases_in_both_languages() -> None:
    cases = [load_case(p) for p in CASES]
    assert len(cases) >= 20  # noqa: PLR2004
    assert {c["locale"] for c in cases} == {"de", "en"}
    assert all(c.get("responses") for c in cases)


@pytest.mark.parametrize("path", CASES, ids=lambda p: p.stem)
async def test_golden_case(path: Path) -> None:
    case = load_case(path)
    seen: list[dict[str, Any]] = []
    handler = replay(case["responses"])

    def recording(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        response: httpx.Response = handler(request)
        return response

    async with httpx.AsyncClient(transport=httpx.MockTransport(recording)) as http:
        run = await run_case(case, http=http)
    problems = generic_problems(run)
    if not problems:
        problems = _expectation_problems(case, run)
    assert not problems, (case["id"], problems, run.outcome.summary if run.outcome else run.error)
    # The model was asked with the schema and never saw a view query or a source it may not use.
    first = seen[0]
    assert first["response_format"]["type"] == "json_schema"
    material = first["messages"][1]["content"]
    assert "salary-bands" not in material and "/orders" not in material
    if case.get("current") is not None:
        assert "current app.screens.json" in material
