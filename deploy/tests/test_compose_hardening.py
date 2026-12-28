"""Security invariants of the Compose deployments (spec sections 3 and 13).

These checks pin the hardening baseline so that a later edit cannot silently
drop it: read-only root filesystems, no capabilities, no privilege
escalation, non-root users, healthchecks, resource limits and the network
segmentation that keeps the app-host without egress and the demo connector
reachable from the gateway only.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
from deploy_helpers import ADDON_DIR, COMPOSE_DIR, iter_services, load_yaml

# Development-only service that rebuilds itself into the image directory.
WRITABLE_ROOT_EXCEPTIONS = {"keycloak"}
# The only capability added anywhere, for a test-only service: SQL Server's
# binary carries the file capability cap_net_bind_service, and the kernel
# refuses to execute it when that capability is not in the bounding set
# (ADR-0054).
CAP_ADD_EXCEPTIONS = {"mssql": ["NET_BIND_SERVICE"]}
# The services of the add-on that start as root, one-shots without network.
# papaia-studio-erasure-key copies the core's installation key erasure-hmac
# (mode 0600 for the owner of the config directory) and hands it and the control
# plane's volumes to the account the control plane runs as. It reads that file
# and the volumes (DAC_READ_SEARCH) and gives them away (CHOWN); it cannot write
# anywhere else. papaia-studio-audit-init copies the core's audit client
# certificate of papaia-studio (the key mode 0600 for root or that owner) for the
# gateway: DAC_OVERRIDE reads the key whoever owns it, CHOWN hands the copy over;
# never DAC_READ_SEARCH, which opens open_by_handle_at.
ROOT_ONE_SHOT = {
    "papaia-studio-erasure-key": ["CHOWN", "DAC_READ_SEARCH"],
    "papaia-studio-audit-init": ["CHOWN", "DAC_OVERRIDE"],
}
# The writer of the erasure journal the core binds in runs as the account of the
# core's configuration directory, the owner of that file (ADR-0087).
OWNER_USER = "${UID:-1000}:${GID:-1000}"
JOURNAL_WRITERS = {"papaia-studio-control-plane"}
# Services that run as the account of the core's configuration directory: the
# journal writer, and migrate, which reads the CA bundle in the control plane's
# PKI folder that the core writes for that account (mode 0700).
CONFIG_ACCOUNT = JOURNAL_WRITERS | {"papaia-studio-migrate"}
# One-shot jobs that exit after their work and need no healthcheck.
ONE_SHOT = {
    "migrate",
    "papaia-studio-migrate",
    "mssql-seed",
    "postgres-image",
    "papaia-studio-doctor",
    *ROOT_ONE_SHOT,
}

COMPOSE_FILES = [COMPOSE_DIR / "docker-compose.yml", ADDON_DIR / "docker-compose.yml"]


def _services(path: Path) -> list[tuple[str, dict[str, Any]]]:
    return list(iter_services(load_yaml(path)))


def _all_services() -> list[tuple[str, str, dict[str, Any]]]:
    return [
        (path.parent.name, name, svc) for path in COMPOSE_FILES for name, svc in _services(path)
    ]


SERVICE_IDS = [f"{origin}:{name}" for origin, name, _ in _all_services()]


@pytest.mark.parametrize(("origin", "name", "service"), _all_services(), ids=SERVICE_IDS)
def test_service_hardening(origin: str, name: str, service: dict[str, Any]) -> None:
    """Every service drops all capabilities and cannot gain privileges."""
    assert service.get("cap_drop") == ["ALL"], f"{origin}:{name} must drop ALL capabilities"
    assert "no-new-privileges:true" in service.get("security_opt", []), name
    if origin == "compose" and name in CAP_ADD_EXCEPTIONS:
        assert service.get("cap_add") == CAP_ADD_EXCEPTIONS[name], name
        assert service.get("profiles") == ["mssql-test"], f"{name} must stay test-only"
    elif origin == "papaia-addon" and name in ROOT_ONE_SHOT:
        assert service.get("cap_add") == ROOT_ONE_SHOT[name], name
        assert service.get("network_mode") == "none", name
        assert service.get("restart") == "no", name
    else:
        assert "cap_add" not in service, f"{origin}:{name} must not add capabilities"
    assert not service.get("privileged", False), name
    if name not in WRITABLE_ROOT_EXCEPTIONS:
        assert service.get("read_only") is True, (
            f"{origin}:{name} needs a read-only root filesystem"
        )


@pytest.mark.parametrize(("origin", "name", "service"), _all_services(), ids=SERVICE_IDS)
def test_service_runs_as_numeric_non_root_user(
    origin: str, name: str, service: dict[str, Any]
) -> None:
    """Numeric non-zero uid, so runAsNonRoot-style checks hold without image metadata.

    The journal writer of the add-on runs as the account of the core's
    configuration directory, which owns the journal file the core binds in;
    migrate runs as that account to read the control plane's PKI folder.
    """
    user = str(service.get("user", ""))
    if origin == "papaia-addon" and name in CONFIG_ACCOUNT:
        assert user == OWNER_USER, name
        return
    match = re.fullmatch(r"(\d+)(?::(\d+))?", user)
    assert match is not None, f"{origin}:{name} must set a numeric user"
    if origin == "papaia-addon" and name in ROOT_ONE_SHOT:
        assert user == "0:0", name
        return
    assert int(match.group(1)) != 0, f"{origin}:{name} must not run as root"


@pytest.mark.parametrize(("origin", "name", "service"), _all_services(), ids=SERVICE_IDS)
def test_service_health_and_limits(origin: str, name: str, service: dict[str, Any]) -> None:
    """Long-running services have a healthcheck and a memory limit."""
    healthcheck = service.get("healthcheck", {})
    if name in ONE_SHOT:
        assert service.get("restart") == "no", name
    else:
        assert healthcheck.get("test"), f"{origin}:{name} needs a healthcheck"
        assert not healthcheck.get("disable", False), name
    limits = service.get("deploy", {}).get("resources", {}).get("limits", {})
    assert limits.get("memory"), f"{origin}:{name} needs a memory limit"


@pytest.mark.parametrize("path", COMPOSE_FILES, ids=lambda p: p.parent.name)
def test_images_are_pinned(path: Path) -> None:
    """Every image has an explicit tag, never `latest` or none."""
    for name, service in _services(path):
        image = str(service["image"])
        reference = image.rsplit("}", 1)[0].split(":-", 1)[-1] if image.startswith("${") else image
        assert ":" in reference.split("/")[-1], f"{name}: image {image!r} has no tag"
        assert not reference.endswith(":latest"), f"{name}: image {image!r} floats"


def _networks_of(service: dict[str, Any]) -> set[str]:
    networks = service.get("networks", [])
    return set(networks) if isinstance(networks, list) else set(networks.keys())


def _members(compose: dict[str, Any], network: str) -> set[str]:
    return {name for name, svc in iter_services(compose) if network in _networks_of(svc)}


def test_standalone_segmentation(standalone_compose: dict[str, Any]) -> None:
    """App-host without egress; demo connector and backend reachable only as designed."""
    networks = standalone_compose["networks"]
    for name in ("shell", "usercontent", "killlist", "backend", "connectors"):
        assert networks[name].get("internal") is True, f"network {name} must be internal"

    services = dict(iter_services(standalone_compose))
    assert _networks_of(services["app-host"]) == {"usercontent", "killlist"}
    assert _members(standalone_compose, "usercontent") == {"caddy", "app-host"}
    # Kill list (ADR-0012): the app-host shares exactly one network with the control plane.
    assert _members(standalone_compose, "killlist") == {"app-host", "control-plane"}
    assert _members(standalone_compose, "connectors") == {
        "gateway",
        "demo-connector",
        "identity-probe",
        "mailpit",
        "mssql",
        "mssql-seed",
    }
    # Test-only services: profile-gated, never part of a default deployment.
    # The two with a host port also join `testhost`: Docker publishes no port
    # of a container that is only on internal networks (ADR-0054).
    for name, profile, nets in (
        ("mailpit", ["dev"], {"connectors", "testhost"}),
        ("mssql", ["mssql-test"], {"connectors", "testhost"}),
        ("mssql-seed", ["mssql-test"], {"connectors"}),
    ):
        assert services[name].get("profiles") == profile, name
        assert _networks_of(services[name]) == nets, name
    assert _members(standalone_compose, "testhost") == {"mailpit", "mssql"}
    assert _networks_of(services["demo-connector"]) == {"connectors"}
    # Development-only test server: reaches the dev IdP for its signing keys.
    assert services["identity-probe"].get("profiles") == ["dev"]
    assert _networks_of(services["identity-probe"]) == {"connectors", "egress"}
    assert _networks_of(services["control-plane"]) == {"backend", "killlist"}
    assert _networks_of(services["postgres"]) == {"backend"}

    external = {name for name, net in networks.items() if not (net or {}).get("internal")}
    exposed = {name for net in external for name in _members(standalone_compose, net)}
    assert exposed == {"caddy", "gateway", "keycloak", "identity-probe", "mailpit", "mssql"}, (
        "only proxy, gateway and the dev- and test-only IdP, identity probe, mail sink and "
        "MS SQL test server leave the host"
    )

    published = {name for name, svc in services.items() if svc.get("ports")}
    # Mailpit's API and the MS SQL test server are read by tests on the host.
    assert published == {"caddy", "keycloak", "mailpit", "mssql"}
    assert services["keycloak"].get("profiles") == ["dev"]


def test_standalone_ports_bind_to_configurable_address(standalone_compose: dict[str, Any]) -> None:
    """Published ports carry an explicit bind address (default loopback)."""
    for name, service in iter_services(standalone_compose):
        for port in service.get("ports", []):
            assert str(port).startswith("${PAPAIA_STUDIO_BIND_ADDRESS:-127.0.0.1}:"), name


def test_addon_segmentation(addon_compose: dict[str, Any]) -> None:
    """In the add-on, no service joins a foreign network; the app-host stays on two."""
    networks = addon_compose["networks"]
    for name in (
        "papaia-studio-net",
        "papaia-studio-backend",
        "papaia-studio-killlist",
        "papaia-studio-connectors",
    ):
        assert networks[name].get("internal") is True, f"network {name} must be internal"
    assert not {name for name, net in networks.items() if net.get("external")}

    services = dict(iter_services(addon_compose))
    assert _networks_of(services["papaia-studio-app-host"]) == {
        "papaia-studio-net",
        "papaia-studio-killlist",
    }
    assert _members(addon_compose, "papaia-studio-killlist") == {
        "papaia-studio-app-host",
        "papaia-studio-control-plane",
    }
    assert _networks_of(services["papaia-studio-control-plane"]) == {
        "papaia-studio-backend",
        "papaia-studio-killlist",
    }
    assert _networks_of(services["papaia-studio-postgres"]) == {"papaia-studio-backend"}
    assert _members(addon_compose, "papaia-studio-connectors") == {
        "papaia-studio-gateway",
        "papaia-studio-demo-connector",
    }


def test_migrations_run_once_before_control_plane(
    standalone_compose: dict[str, Any], addon_compose: dict[str, Any]
) -> None:
    """Replicas never migrate concurrently: a one-shot job runs first."""
    for compose, cp, job in (
        (standalone_compose, "control-plane", "migrate"),
        (addon_compose, "papaia-studio-control-plane", "papaia-studio-migrate"),
    ):
        services = dict(iter_services(compose))
        depends = services[cp]["depends_on"]
        assert depends[job]["condition"] == "service_completed_successfully"
        assert services[cp]["environment"]["PAPAIA_STUDIO_CP_RUN_MIGRATIONS"] == "false"


def test_app_host_mounts_bundles_read_only(
    standalone_compose: dict[str, Any], addon_compose: dict[str, Any]
) -> None:
    """The app-host can only read the immutable bundle store."""
    for compose, name in (
        (standalone_compose, "app-host"),
        (addon_compose, "papaia-studio-app-host"),
    ):
        volumes = dict(iter_services(compose))[name]["volumes"]
        assert volumes and all(str(v).endswith(":ro") for v in volumes), volumes


def test_postgres_init_script_is_shared_verbatim() -> None:
    """The add-on bundle carries its own copy; it must not drift from the standalone one."""
    name = "10-papaia-studio-schemas.sh"
    standalone = (COMPOSE_DIR / "postgres" / "initdb" / name).read_bytes()
    addon = (ADDON_DIR / "postgres" / "initdb" / name).read_bytes()
    assert standalone == addon


# Services that drain on SIGTERM (ADR-0067): drain delay 5 s + in-flight 20 s.
DRAINING = {
    "gateway",
    "control-plane",
    "app-host",
    "builder-mcp",
    "papaia-studio-gateway",
    "papaia-studio-control-plane",
    "papaia-studio-app-host",
    "papaia-studio-builder-mcp",
}


@pytest.mark.parametrize(("origin", "name", "service"), _all_services(), ids=SERVICE_IDS)
def test_draining_services_get_a_grace_period(
    origin: str, name: str, service: dict[str, Any]
) -> None:
    """The orchestrator waits long enough for the drain before it kills the process."""
    if name not in DRAINING:
        return
    assert service.get("stop_grace_period") == "30s", f"{origin}:{name} needs 30s to drain"
    probe = " ".join(str(part) for part in service["healthcheck"]["test"])
    assert "/readyz" in probe, f"{origin}:{name} must report readiness, not only liveness"


def test_security_txt_reaches_the_gateway_on_every_front_door() -> None:
    from deploy_helpers import COMPOSE_DIR, DEPLOY_DIR, HELM_DIR  # noqa: PLC0415

    # The add-on's studio host: the console passes the path on to the gateway.
    console_routes = DEPLOY_DIR.parent / "apps" / "console" / "nginx" / "routes.conf.template"

    caddy = (COMPOSE_DIR / "caddy" / "Caddyfile").read_text(encoding="utf-8")
    assert "handle /.well-known/security.txt {\n\t\treverse_proxy gateway:8080" in caddy
    routes = console_routes.read_text(encoding="utf-8")
    location = "location = /.well-known/security.txt {\n        proxy_pass $papaia_studio_gateway;"
    assert location in routes
    # The gateway's upstream is set in console.conf, before routes.conf is included.
    console = (console_routes.parent / "console.conf.template").read_text(encoding="utf-8")
    assert "set $papaia_studio_gateway http://${PAPAIA_STUDIO_GATEWAY_UPSTREAM};" in console
    ingress = (HELM_DIR / "templates" / "ingress.yaml").read_text(encoding="utf-8")
    assert "- path: /.well-known/security.txt" in ingress


#: Every place the add-on writes state to; nothing else survives a restart (BE-12, STU-35-A4).
#: The first four are backed up; the local copy of the erasure journal, the
#: copy of the installation key and the copy of the audit client certificate are
#: kept but never backed up (STU-37).
_ADDON_STATE = {
    "papaia-studio-pgdata",
    "papaia-studio-bundles",
    "papaia-studio-git",
    "papaia-studio-sts-keys",
    "papaia-erasure",
    "papaia-studio-erasure-key",
    "papaia-studio-audit-client",
}


def _mount(mount: Any) -> tuple[str, str, str, bool]:
    """Return type, source, target and read-only flag of a short or long mount."""
    if isinstance(mount, dict):
        source = str(mount.get("source", ""))
        kind = str(mount.get("type", "volume"))
        return kind, source, str(mount.get("target", "")), bool(mount.get("read_only", False))
    source, _, rest = str(mount).partition(":")
    target = rest.removesuffix(":ro")
    kind = "volume" if source in _ADDON_STATE else "bind"
    return kind, source, target, rest.endswith(":ro")


def test_the_builder_server_reaches_the_gateway_inside_the_stack() -> None:
    """The proxy answers on 8443 inside the networks, never on the port of the public URL."""
    compose = load_yaml(COMPOSE_DIR / "docker-compose.yml")
    services = dict(iter_services(compose))
    origin = services["builder-mcp"]["environment"]["PAPAIA_STUDIO_BUILDER_GATEWAY_ORIGIN"]
    assert origin.endswith(":-http://gateway:8080}")
    shared = set(services["builder-mcp"]["networks"]) & set(services["gateway"]["networks"])
    assert shared == {"shell"}


def test_addon_state_lives_only_in_named_volumes(addon_compose: dict[str, Any]) -> None:
    """Writable mounts are the named volumes; bind mounts are read-only configuration.

    An upgrade or an uninstall without purge keeps exactly these volumes, so they
    must hold all of Studio's data: a writable bind mount would not move with the
    core and would be lost or orphaned. The only exception is the journal folder
    of the backup target, which belongs to the core.
    """
    assert set(addon_compose["volumes"]) == _ADDON_STATE
    writable: set[str] = set()
    for name, service in iter_services(addon_compose):
        for mount in service.get("volumes", []):
            kind, source, target, read_only = _mount(mount)
            if kind == "volume":
                assert source in _ADDON_STATE, f"{name}: unknown volume {source!r}"
                if not read_only:
                    writable.add(source)
                continue
            assert read_only, f"{name}: bind mount {mount!r} must be read-only"
    assert writable == _ADDON_STATE
