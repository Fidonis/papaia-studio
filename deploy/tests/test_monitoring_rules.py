"""The SLO rules are consistent: burn rates, windows, runbooks and metric names (ADR-0069)."""

from __future__ import annotations

import re
from typing import Any

import yaml
from deploy_helpers import ADDON_DIR, COMPOSE_DIR, DEPLOY_DIR, load_yaml

REPO = DEPLOY_DIR.parent
RULES = DEPLOY_DIR / "monitoring" / "prometheus-rules.yaml"
BUDGET = 0.0005  # 99.95 %
#: (long window, short window, burn factor) of the multi-window alerts.
EXPECTED = {
    "PapaiaStudioErrorBudgetBurnFast": ("1h", "5m", 14.4, "page"),
    "PapaiaStudioErrorBudgetBurnMedium": ("6h", "30m", 6.0, "page"),
    "PapaiaStudioErrorBudgetBurnSlow": ("1d", "2h", 3.0, "ticket"),
    "PapaiaStudioErrorBudgetBurnSteady": ("3d", "6h", 1.0, "ticket"),
}
#: Metrics the services expose (papaia_studio_core.metrics and the services).
EXPOSED = {
    "papaia_studio_http_requests_total",
    "papaia_studio_http_request_duration_seconds_bucket",
    "papaia_studio_overload_shed_total",
    "papaia_studio_trail_export_backlog_events",
    "papaia_studio_trail_export_last_success_timestamp_seconds",
}


def _rules() -> list[dict[str, Any]]:
    data = yaml.safe_load(RULES.read_text(encoding="utf-8"))
    return [rule for group in data["groups"] for rule in group["rules"]]


def test_burn_rate_alerts_match_the_objective() -> None:
    alerts = {r["alert"]: r for r in _rules() if "alert" in r}
    recorded = {r["record"] for r in _rules() if "record" in r}
    for name, (long, short, factor, severity) in EXPECTED.items():
        expr = alerts[name]["expr"]
        assert f"ratio_rate{long} >" in expr and f"ratio_rate{short} >" in expr
        thresholds = {float(a) * float(b) for a, b in re.findall(r"\(([\d.]+) \* ([\d.]+)\)", expr)}
        assert thresholds == {factor * BUDGET}, name
        assert alerts[name]["labels"]["severity"] == severity
        assert f"papaia_studio:gateway_errors:ratio_rate{long}" in recorded
        assert f"papaia_studio:gateway_errors:ratio_rate{short}" in recorded


def test_every_alert_has_an_existing_runbook() -> None:
    for rule in _rules():
        if "alert" in rule:
            runbook = REPO / rule["annotations"]["runbook_url"]
            assert runbook.is_file(), rule["alert"]


def test_rules_use_exposed_metrics_and_skip_probes() -> None:
    for rule in _rules():
        used = set(re.findall(r"\b(papaia_studio_[a-z_]+)\b", rule["expr"]))
        assert used <= EXPOSED, (rule.get("alert") or rule.get("record"), used - EXPOSED)
        if "papaia_studio_http_requests_total" in rule["expr"]:
            assert 'route!~"/healthz|/readyz|/metrics"' in rule["expr"]


def test_the_metrics_token_reaches_every_service_that_serves_metrics() -> None:
    """Without it the gateway answers 404 and no availability alert can ever fire."""
    prefixes = {COMPOSE_DIR: "", ADDON_DIR: "papaia-studio-"}
    for folder, prefix in prefixes.items():
        services = load_yaml(folder / "docker-compose.yml")["services"]
        for name in ("gateway", "app-host", "builder-mcp", "control-plane"):
            variable = f"PAPAIA_STUDIO_{'CP_' if name == 'control-plane' else ''}METRICS_TOKEN"
            environment = services[prefix + name]["environment"]
            assert environment[variable] == "${PAPAIA_STUDIO_METRICS_TOKEN:-}", (folder, name)
        example = (folder / ".env.example").read_text(encoding="utf-8")
        assert "\nPAPAIA_STUDIO_METRICS_TOKEN=\n" in example, folder


def test_guides_name_only_metrics_that_exist() -> None:
    sources = "".join(
        path.read_text(encoding="utf-8")
        for folder in ("services", "packages")
        for path in (REPO / folder).glob("*/src/**/*.py")
    )
    for guide in (REPO / "docs" / "operations").rglob("*.md"):
        for name in re.findall(r"`(papaia_studio_[a-z_]+)`", guide.read_text(encoding="utf-8")):
            assert name in sources, (guide.name, name)
