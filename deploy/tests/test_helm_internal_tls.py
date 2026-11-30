"""Internal TLS in the Helm chart: certificates from the suite PKI as Secrets (ADR-0073)."""

from __future__ import annotations

from typing import Any

from test_helm_ha import _by_kind, _manifests

TLS = (
    "internalTls.enabled=true",
    "internalTls.secrets.gateway=pki-gateway",
    "internalTls.secrets.controlPlane=pki-control-plane",
    "internalTls.secrets.appHost=pki-app-host",
)
MOUNT = "/etc/papaia-studio/tls"


def _container(doc: dict[str, Any]) -> dict[str, Any]:
    container: dict[str, Any] = doc["spec"]["template"]["spec"]["containers"][0]
    return container


def _env(doc: dict[str, Any]) -> dict[str, str]:
    return {e["name"]: e.get("value", "") for e in _container(doc)["env"]}


def _tls_secret(doc: dict[str, Any]) -> str | None:
    for volume in doc["spec"]["template"]["spec"]["volumes"]:
        if volume["name"] == "internal-tls":
            secret: dict[str, Any] = volume["secret"]
            assert secret["defaultMode"] == 0o400
            return str(secret["secretName"])
    return None


def test_disabled_by_default() -> None:
    deployments = _by_kind(_manifests(), "Deployment")
    for component in ("gateway", "control-plane", "app-host"):
        assert _tls_secret(deployments[component]) is None, component
    assert _env(deployments["gateway"])["PAPAIA_STUDIO_CONTROL_PLANE_URL"].startswith("http://")


def test_each_service_mounts_its_own_secret_read_only() -> None:
    docs = _manifests(*TLS)
    deployments = _by_kind(docs, "Deployment")
    expected = {
        "gateway": "pki-gateway",
        "control-plane": "pki-control-plane",
        "app-host": "pki-app-host",
    }
    for component, secret in expected.items():
        doc = deployments[component]
        assert _tls_secret(doc) == secret, component
        mounts = {m["name"]: m for m in _container(doc)["volumeMounts"]}
        assert mounts["internal-tls"] == {
            "name": "internal-tls",
            "mountPath": MOUNT,
            "readOnly": True,
        }
    for component in ("console", "builder-mcp", "demo-connector"):
        if component in deployments:
            assert _tls_secret(deployments[component]) is None, component
    migrate = next(d for d in docs if d["kind"] == "Job")
    assert _tls_secret(migrate) == "pki-control-plane"


def test_links_switch_to_tls_and_client_certificates() -> None:
    docs = _manifests(*TLS)
    deployments = _by_kind(docs, "Deployment")
    gateway, cp = _env(deployments["gateway"]), _env(deployments["control-plane"])
    app_host = _env(deployments["app-host"])
    assert gateway["PAPAIA_STUDIO_CONTROL_PLANE_URL"].startswith("https://")
    assert app_host["PAPAIA_STUDIO_CONTROL_PLANE_URL"].startswith("https://")
    assert gateway["PAPAIA_STUDIO_INTERNAL_MTLS_CERT"] == f"{MOUNT}/client.crt"
    assert app_host["PAPAIA_STUDIO_INTERNAL_MTLS_CERT"] == f"{MOUNT}/client.crt"
    assert gateway["PAPAIA_STUDIO_INTERNAL_LISTENER_PORT"] == "8081"
    assert cp["PAPAIA_STUDIO_CP_INTERNAL_AUTH_MODE"] == "mtls"
    assert cp["PAPAIA_STUDIO_CP_PRINCIPAL_JWKS_URL"].startswith("https://")
    assert ":8081/" in cp["PAPAIA_STUDIO_CP_PRINCIPAL_JWKS_URL"]
    assert cp["PGSSLROOTCERT"] == f"{MOUNT}/ca.crt"
    probe = _container(deployments["control-plane"])["readinessProbe"]["httpGet"]
    assert probe["scheme"] == "HTTPS"
    services = _by_kind(docs, "Service")
    assert {p["port"] for p in services["gateway"]["spec"]["ports"]} == {8080, 8081}
    policies = _by_kind(docs, "NetworkPolicy")
    gateway_in = [
        p["port"] for rule in policies["gateway"]["spec"]["ingress"] for p in rule["ports"]
    ]
    cp_out = [
        p["port"] for rule in policies["control-plane"]["spec"]["egress"] for p in rule["ports"]
    ]
    assert 8081 in gateway_in and 8081 in cp_out
