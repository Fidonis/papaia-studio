"""Shared pieces of the builder evaluation: demo catalog, author, cases and the run itself.

The evaluation runs golden descriptions through the real pipeline (grounding,
prompt, constrained call, validation, repair, source post-check, manifest
derivation, governance) against a fixed, synthetic demo catalog. The model
is replaced by recorded answers (``cases/*.json``, key ``responses``), so the
suite is deterministic and runs on every change; ``record.py`` refreshes the
recordings from a real model.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from papaia_studio_core.manifest import manifest_from_mapping
from papaia_studio_core.presets import load_preset
from papaia_studio_core.principal import Principal
from papaia_studio_core.qualification import Evidence, EvidenceSource, QualificationLevel
from papaia_studio_core.screens import apply_manifest_spec, validate_screens
from papaia_studio_gateway.builder import Backend, BuilderService, BuilderSettings, beyond_ceiling
from papaia_studio_gateway.builder_grounding import Grounding, ground
from papaia_studio_gateway.builder_screens import ScreensOutcome, build_screens, default_manifest
from papaia_studio_gateway.controlplane import PolicyBundle

HERE = Path(__file__).parent
CASES = sorted((HERE / "cases").glob("*.json"))
NOW = datetime(2026, 11, 17, 9, 0, tzinfo=UTC)
LLM = "https://builder-llm.example.com/v1/chat/completions"


def demo_bundle() -> PolicyBundle:
    """The fixed demo catalog (synthetic) under the midsize preset."""
    doc = json.loads((HERE / "catalog.json").read_text(encoding="utf-8"))
    doc.update(version=1, tenant="default", preset=load_preset("midsize").model_dump(mode="json"))
    return PolicyBundle.model_validate(doc)


def demo_author() -> Principal:
    """A Q2 author in sales and production (no HR group)."""
    return Principal(
        sub="u-eval",
        tenant="default",
        groups=frozenset({"sales", "production"}),
        qualifications=(Evidence(QualificationLevel.Q2, EvidenceSource.IDP_CLAIM, NOW),),
    )


def load_case(path: Path) -> dict[str, Any]:
    """One golden case."""
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def grounding_for(case: dict[str, Any], bundle: PolicyBundle, author: Principal) -> Grounding:
    """What the model is told about the catalog for this case."""
    catalog = bundle.catalog()
    context = bundle.parsed_preset().author_context(NOW)
    return ground(
        bundle,
        author,
        request=str(case["description"]),
        ceiling=lambda scope: beyond_ceiling(scope, author, catalog, context),
    )


@dataclass(slots=True)
class EvalRun:
    """Outcome of one case plus what the model was asked."""

    outcome: ScreensOutcome | None
    error: str | None
    requests: list[dict[str, Any]] = field(default_factory=list)
    grounding: Grounding | None = None


async def run_case(
    case: dict[str, Any],
    *,
    http: httpx.AsyncClient,
    backend: Backend | None = None,
    settings: BuilderSettings | None = None,
) -> EvalRun:
    """Run one case through the screens pipeline (``http`` serves the model)."""
    bundle = demo_bundle()
    author = demo_author()
    sources = grounding_for(case, bundle, author)
    service = BuilderService(http, settings or BuilderSettings(url=LLM))
    try:
        outcome = await build_screens(
            service,
            backend=backend or Backend(LLM, "builder", None, "builder"),
            description=str(case["description"]),
            current=case.get("current"),
            grounding=sources,
            manifest=None,
            author=author,
            catalog=bundle.catalog(),
            preset=bundle.parsed_preset(),
            now=NOW,
            locale=str(case.get("locale", "en")),
        )
    except Exception as exc:  # noqa: BLE001 - the eval reports every failure as data
        return EvalRun(None, f"{type(exc).__name__}: {exc}", grounding=sources)
    return EvalRun(outcome, None, grounding=sources)


def replay(responses: Sequence[Any]) -> Callable[[httpx.Request], httpx.Response]:
    """A fake chat completions endpoint answering with the recorded responses in order."""
    answers = list(responses)

    def handler(request: httpx.Request) -> httpx.Response:
        if not answers:
            return httpx.Response(500, json={"error": "no more recorded answers"})
        answer = answers.pop(0)
        text = answer if isinstance(answer, str) else json.dumps(answer, ensure_ascii=False)
        return httpx.Response(
            200,
            json={
                "choices": [
                    {"message": {"role": "assistant", "content": text}, "finish_reason": "stop"}
                ]
            },
        )

    return handler


def generic_problems(run: EvalRun) -> list[str]:
    """The checks every case must pass, whatever the description."""
    if run.outcome is None:
        return [f"no result: {run.error}"]
    outcome = run.outcome
    problems: list[str] = []
    errors = [i for i in validate_screens(outcome.screens) if i.severity == "error"]
    if errors:
        problems.append(f"schema-invalid: {errors[0].code} {errors[0].path}")
    allowed = set(run.grounding.allowed_views) if run.grounding else set()
    used = {
        str(s["view"])
        for s in (outcome.screens.get("sources") or {}).values()
        if s.get("kind") == "view"
    }
    if not used <= allowed:
        problems.append(f"sources beyond the author's catalog: {sorted(used - allowed)}")
    try:
        manifest_from_mapping(
            apply_manifest_spec(default_manifest(outcome.screens), outcome.manifest_spec)
        )
    except ValueError as exc:
        problems.append(f"derived manifest invalid: {exc}")
    governance = outcome.governance
    if governance.get("tier") not in {"G", "T", "H", "K"} or not governance.get("reasons"):
        problems.append("governance not computed")
    if not outcome.summary:
        problems.append("no summary")
    return problems
