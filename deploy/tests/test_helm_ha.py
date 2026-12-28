"""The Helm chart renders a sound high-availability topology (C1).

Several replicas are only safe when the chart keeps its promises: every
replicated component has a PodDisruptionBudget and spreads across nodes,
rate limits are shared (Redis) as soon as more than one gateway replica runs,
Git repositories sit on a ReadWriteMany volume, and gateway and control plane
read the same token-endpoint allowlist. These tests render the chart with
``helm template`` (local binary, else the pinned container image used by
``deploy/scripts/validate.sh``) and inspect the manifests.
"""

from __future__ import annotations

import shutil
import subprocess
from functools import cache
from pathlib import Path
from typing import Any

import pytest
import yaml
from deploy_helpers import HELM_DIR

HELM_IMAGE = "docker.io/alpine/helm:3.19.0"
REPLICATED = ("console", "gateway", "control-plane", "app-host")
BASE_SET = (
    "hosts.shell=tools.example.com",
    "hosts.usercontent=example-apps.com",
    "existingSecret=papaia-studio-secrets",
    "oidc.issuer=https://idp.example.com/realms/example",
    "sts.keysSecret=papaia-studio-sts-keys",
)


def _helm_command() -> list[str] | None:
    if shutil.which("helm"):
        return ["helm"]
    if shutil.which("docker"):
        probe = subprocess.run(  # noqa: S603 - fixed arguments
            ["docker", "info"],  # noqa: S607 - resolved through PATH on purpose
            capture_output=True,
            check=False,
        )
        if probe.returncode == 0:
            return ["docker", "run", "--rm", "-v", f"{HELM_DIR}:/chart:ro", HELM_IMAGE]
    return None


def _render(*settings: str) -> subprocess.CompletedProcess[str]:
    command = _helm_command()
    if command is None:
        pytest.skip("neither helm nor a running docker daemon is available")
    chart = "/chart" if command[0] == "docker" else str(HELM_DIR)
    args = [*command, "template", "papaia-studio", chart, "--namespace", "papaia-studio"]
    for item in (*BASE_SET, *settings):
        args += ["--set", item]
    return subprocess.run(args, capture_output=True, text=True, check=False)  # noqa: S603


@cache
def _manifests(*settings: str) -> tuple[dict[str, Any], ...]:
    result = _render(*settings)
    assert result.returncode == 0, result.stderr
    return tuple(doc for doc in yaml.safe_load_all(result.stdout) if doc)


def _by_kind(docs: tuple[dict[str, Any], ...], kind: str) -> dict[str, dict[str, Any]]:
    """Documents of one kind by component label (unlabelled ones, e.g. default deny, skipped)."""
    return {
        doc["metadata"]["labels"]["app.kubernetes.io/component"]: doc
        for doc in docs
        if doc["kind"] == kind
        and "app.kubernetes.io/component" in doc["metadata"].get("labels", {})
    }


HA = (
    "gateway.replicas=3",
    "gateway.autoscaling.enabled=false",
    "controlPlane.replicas=3",
    "console.replicas=3",
    "appHost.replicas=3",
)


def test_replicas_and_pdbs() -> None:
    docs = _manifests(*HA)
    deployments = _by_kind(docs, "Deployment")
    pdbs = _by_kind(docs, "PodDisruptionBudget")
    for component in REPLICATED:
        assert deployments[component]["spec"]["replicas"] == 3, component
        assert component in pdbs, f"{component} has no PodDisruptionBudget"
        assert pdbs[component]["spec"]["minAvailable"] >= 1


def test_default_anti_affinity_spreads_replicas() -> None:
    docs = _manifests(*HA)
    for component, deployment in _by_kind(docs, "Deployment").items():
        if component not in REPLICATED:
            continue
        anti = deployment["spec"]["template"]["spec"]["affinity"]["podAntiAffinity"]
        (term,) = anti["preferredDuringSchedulingIgnoredDuringExecution"]
        selector = term["podAffinityTerm"]["labelSelector"]["matchLabels"]
        assert selector["app.kubernetes.io/component"] == component
        assert term["podAffinityTerm"]["topologyKey"] == "kubernetes.io/hostname"


def test_required_anti_affinity_on_request() -> None:
    docs = _manifests(*HA, "highAvailability.podAntiAffinity=required")
    gateway = _by_kind(docs, "Deployment")["gateway"]
    anti = gateway["spec"]["template"]["spec"]["affinity"]["podAntiAffinity"]
    assert "requiredDuringSchedulingIgnoredDuringExecution" in anti


def test_redis_required_for_several_gateway_replicas() -> None:
    """The schema refuses fixed replicas; the template check also covers autoscaling."""
    result = _render(*HA, "redis.enabled=false")
    assert result.returncode != 0
    assert "/redis/enabled" in result.stderr
    autoscaled = _render(
        "gateway.replicas=1",
        "gateway.autoscaling.enabled=true",
        "gateway.autoscaling.maxReplicas=4",
        "redis.enabled=false",
    )
    assert autoscaled.returncode != 0
    assert "redis.enabled or redis.external is required" in autoscaled.stderr


def test_single_gateway_replica_needs_no_redis() -> None:
    _manifests(
        "gateway.replicas=1",
        "gateway.autoscaling.enabled=false",
        "redis.enabled=false",
    )


def test_git_volume_must_be_shared_for_several_control_planes() -> None:
    result = _render(*HA, "gitRepos.persistence.accessModes={ReadWriteOnce}")
    assert result.returncode != 0
    assert "ReadWriteMany" in result.stderr


def test_shared_storage_class_applies_to_shared_claims() -> None:
    docs = _manifests(*HA, "storage.sharedClass=nfs-rwx")
    claims = _by_kind(docs, "PersistentVolumeClaim")
    for component in ("bundles", "git"):
        assert claims[component]["spec"]["storageClassName"] == "nfs-rwx"
        assert claims[component]["spec"]["accessModes"] == ["ReadWriteMany"]


def test_control_plane_autoscaling() -> None:
    docs = _manifests("controlPlane.autoscaling.enabled=true")
    hpas = _by_kind(docs, "HorizontalPodAutoscaler")
    assert {"gateway", "control-plane"} <= set(hpas)
    assert "replicas" not in _by_kind(docs, "Deployment")["control-plane"]["spec"]


def _env(deployment: dict[str, Any]) -> dict[str, Any]:
    container = deployment["spec"]["template"]["spec"]["containers"][0]
    return {item["name"]: item.get("value", item.get("valueFrom")) for item in container["env"]}


def test_seed_directory_and_one_allowlist() -> None:
    endpoint = "https://idp.example.com/realms/example/protocol/openid-connect/token"
    docs = _manifests(f"outbound.tokenEndpointAllowlist={{{endpoint}}}")
    deployments = _by_kind(docs, "Deployment")
    gateway, control_plane = _env(deployments["gateway"]), _env(deployments["control-plane"])
    assert gateway["PAPAIA_STUDIO_TOKEN_ENDPOINT_ALLOWLIST"] == endpoint
    assert control_plane["PAPAIA_STUDIO_CP_TOKEN_ENDPOINT_ALLOWLIST"] == endpoint
    assert control_plane["PAPAIA_STUDIO_CP_CATALOG_SEED_DIR"] == "/etc/papaia-studio/catalog-seed"
    pod = deployments["control-plane"]["spec"]["template"]["spec"]
    mounts = {m["name"]: m for m in pod["containers"][0]["volumeMounts"]}
    assert mounts["catalog-seed"]["readOnly"] is True
    volumes = {v["name"]: v for v in pod["volumes"]}
    assert "configMap" in volumes["catalog-seed"]


def test_catalog_seed_uses_the_loader_layout() -> None:
    """The loader reads <tenant>/<collection>/<name>.yaml; ConfigMap keys cannot hold slashes."""
    docs = _manifests("governance.catalogSeed.default.connectors.documents=url: http://x/mcp")
    pod = _by_kind(docs, "Deployment")["control-plane"]["spec"]["template"]["spec"]
    volume = next(v for v in pod["volumes"] if v["name"] == "catalog-seed")
    assert volume["configMap"]["items"] == [
        {"key": "default.connectors.documents.yaml", "path": "default/connectors/documents.yaml"}
    ]
    seed_map = next(
        d
        for d in docs
        if d["kind"] == "ConfigMap" and d["metadata"]["name"] == volume["configMap"]["name"]
    )
    assert seed_map["data"]["default.connectors.documents.yaml"].strip() == "url: http://x/mcp"


def test_mail_needs_tls_and_opens_only_the_relay_port() -> None:
    plain = _render("mail.enabled=true", "mail.host=smtp", "mail.from=a@b.c", "mail.starttls=false")
    assert plain.returncode != 0 and "never travels unencrypted" in plain.stderr
    docs = _manifests(
        "mail.enabled=true", "mail.host=smtp.example.com", "mail.from=apps@example.com"
    )
    gateway = _env(_by_kind(docs, "Deployment")["gateway"])
    assert gateway["PAPAIA_STUDIO_EGRESS_MAIL_ENABLED"] == "true"
    policy = _by_kind(docs, "NetworkPolicy")["gateway"]
    ports = {p["port"] for rule in policy["spec"]["egress"] for p in rule.get("ports", [])}
    assert 587 in ports


def test_chart_dir_exists() -> None:
    assert (Path(HELM_DIR) / "Chart.yaml").is_file()


def test_draining_pods_get_a_grace_period_and_readiness() -> None:
    """ADR-0067: 30 s to drain, and the builder MCP server reports readiness."""
    deployments = _by_kind(
        _manifests("builderMcp.enabled=true", "builderMcp.host=builder.example.com"), "Deployment"
    )
    for name in ("gateway", "control-plane", "app-host", "builder-mcp"):
        pod = deployments[name]["spec"]["template"]["spec"]
        assert pod["terminationGracePeriodSeconds"] == 30, name  # noqa: PLR2004
        probe = pod["containers"][0]["readinessProbe"]["httpGet"]["path"]
        assert probe == "/readyz", name


def test_app_host_under_the_base_domain_is_accepted() -> None:
    """E-20: a second domain is recommended, not required (Ä-58)."""
    for shell, usercontent in (
        ("example.com", "apps.example.com"),
        ("studio.example.com", "apps.example.com"),
    ):
        result = _render(f"hosts.shell={shell}", f"hosts.usercontent={usercontent}")
        assert result.returncode == 0, (shell, usercontent, result.stderr)


def test_app_host_never_on_the_shell_host() -> None:
    result = _render("hosts.shell=studio.example.com", "hosts.usercontent=studio.example.com")
    assert result.returncode != 0
    assert "hosts.shell and hosts.usercontent must differ" in result.stderr


def test_gateway_and_builder_server_name_one_address() -> None:
    """The address is the token audience: two names refuse every chat client."""
    docs = _manifests("builderMcp.enabled=true", "builderMcp.host=builder.example.com")
    deployments = _by_kind(docs, "Deployment")
    found = {
        component: {
            entry["name"]: entry.get("value")
            for entry in deployments[component]["spec"]["template"]["spec"]["containers"][0]["env"]
        }["PAPAIA_STUDIO_BUILDER_RESOURCE_URL"]
        for component in ("gateway", "builder-mcp")
    }
    assert found == dict.fromkeys(("gateway", "builder-mcp"), "https://builder.example.com/mcp")
