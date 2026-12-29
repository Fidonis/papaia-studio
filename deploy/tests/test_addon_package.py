"""The add-on package is complete for the platform core (S-01, STU-26, PLT-31, PLT-33).

Generation 12 of the add-on contract publishes the add-on's web interfaces through
`integration.nginx` (the core creates the proxy hosts), no service publishes a port
on the host, the relay containers are gone, Data is an optional neighbour, and the
app host runs either on a second domain (recommended) or under the base domain
(E-20): every check that refused a single domain is gone, only the app host on the
shell origin itself stays refused.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from deploy_helpers import ADDON_DIR, DEPLOY_DIR, iter_services, load_yaml

from papaia_studio_core.app_origin import AppOriginError, derive_app_origin

MANIFEST = ADDON_DIR / "papaia-app.yaml"
COMPOSE = ADDON_DIR / "docker-compose.yml"
ENV_EXAMPLE = ADDON_DIR / ".env.example"
CONSOLE_DIR = DEPLOY_DIR.parent / "apps" / "console"
ORIGIN_SCRIPT = CONSOLE_DIR / "usercontent-origin.sh"
APP_NETWORK = "papaia-studio-net"
DROP_FOLDER = "addon-data/papaia-studio/file-sources"
DROP_TARGET = "/var/lib/papaia-studio/file-sources"
# PAPAIA_WORKSPACE_DIR as the core's .env.example ships it.
WORKSPACE_PLACEHOLDER = "/srv/papaia/workspace"
INGRESS_KEYS = {"host_key", "service", "port", "websocket", "max_body"}


@pytest.fixture(scope="module")
def manifest() -> dict[str, Any]:
    data: dict[str, Any] = load_yaml(MANIFEST)
    return data


@pytest.fixture(scope="module")
def compose() -> dict[str, Any]:
    data: dict[str, Any] = load_yaml(COMPOSE)
    return data


def _networks_of(service: dict[str, Any]) -> set[str]:
    networks = service.get("networks", [])
    return set(networks) if isinstance(networks, list) else set(networks.keys())


# --- manifest ----------------------------------------------------------------


def test_manifest_requires_generation_32(manifest: dict[str, Any]) -> None:
    """A core with an older generation refuses the install instead of ignoring sections.

    20 includes 12 (ingress), 13 (`volumes`, the backup declaration), 14 (the
    reserved restore action `erasure-replay`) and the audit client certificate
    the core issues for papaia-studio before the add-on starts (20), the optional
    join of Flow's network (22), and with kit 0.4 the widgets in the catalog and
    the roles in an exchanged token (24, ADR-0091), and the neutral name of the
    model gateway (32).
    """
    assert manifest["requires"]["addon_api"] == [32]
    assert manifest["papaia_compat"] == ">=1.16.0"


def test_data_and_flow_are_optional_neighbours(manifest: dict[str, Any]) -> None:
    """Studio runs without them; `upgrade` orders them before Studio (RE-42)."""
    assert manifest["requires"]["addons"] == [
        {"id": "papaia-data", "optional": True},
        {"id": "papaia-flow", "optional": True},
    ]
    # Every join is optional too, so a missing neighbour never stops the start.
    assert all(join["optional"] is True for join in manifest["networks"]["join_addons"])


def test_no_undecided_marker() -> None:
    for path in (MANIFEST, ADDON_DIR / "README.md"):
        assert "@UNDECIDED@" not in path.read_text(encoding="utf-8"), path.name


def test_ingress_declares_both_hosts(manifest: dict[str, Any], compose: dict[str, Any]) -> None:
    """The core creates the proxy hosts; the manifest never names a host name."""
    entries = manifest["integration"]["nginx"]
    assert isinstance(entries, list)
    for entry in entries:
        assert set(entry) <= INGRESS_KEYS, entry
        assert {"host_key", "service", "port"} <= set(entry), entry
    by_key = {entry["host_key"]: entry for entry in entries}
    assert set(by_key) == {"studio", "apps"}
    assert (by_key["studio"]["service"], by_key["studio"]["port"]) == (
        "papaia-studio-console",
        8080,
    )
    assert (by_key["apps"]["service"], by_key["apps"]["port"]) == ("papaia-studio-app-host", 8080)
    services = dict(iter_services(compose))
    for entry in entries:
        # The core attaches the proxy to the app network only.
        assert APP_NETWORK in _networks_of(services[entry["service"]]), entry["service"]
    assert not (ADDON_DIR / "integration" / "infra" / "nginx").exists()


def test_studio_url_comes_from_the_core(manifest: dict[str, Any]) -> None:
    """The core names the host `studio` itself; a non-interactive install takes that address."""
    assert "studio" in {entry["host_key"] for entry in manifest["integration"]["nginx"]}
    prompt = manifest["env_prompts"]["PAPAIA_STUDIO_PUBLIC_URL"]
    assert prompt["default_from_core"] == "STUDIO_HOST"
    assert re.fullmatch(prompt["pattern"], "https://studio.itest.papaia.localhost:57143")
    assert re.search(
        r"^PAPAIA_STUDIO_PUBLIC_URL=CHANGE_ME$", ENV_EXAMPLE.read_text(encoding="utf-8"), re.M
    )


def test_no_relay_containers(manifest: dict[str, Any], compose: dict[str, Any]) -> None:
    names = [name for name, _ in iter_services(compose)]
    assert not [name for name in names if name.startswith("papaia-studio-link-")]
    assert "socat" not in {component["id"] for component in manifest["components"]}
    assert "COMPOSE_PROFILES" not in manifest["env_prompts"]
    assert not [n for n, net in compose["networks"].items() if net.get("external")]
    env = ENV_EXAMPLE.read_text(encoding="utf-8")
    assert "LINK_IMAGE" not in env
    assert "MCP_TARGET" not in env


def test_install_notes_need_no_hand_made_proxy_host(manifest: dict[str, Any]) -> None:
    notes = " ".join(manifest["install_notes"]).lower()
    assert "nginx-proxy-manager" not in notes
    assert "compose_profiles" not in notes


# --- one front door for the studio host -------------------------------------

ROUTES = CONSOLE_DIR / "nginx" / "routes.conf.template"
GATEWAY_PATHS = (
    "/gw/",
    "/api/",
    "/scim/v2/",
    "= /.well-known/jwks.json",
    "= /.well-known/security.txt",
    "= /.well-known/oauth-authorization-server",
)
BUILDER_PATHS = ("= /.well-known/oauth-protected-resource/builder/mcp", "/builder/mcp")


def _locations(text: str) -> dict[str, str]:
    blocks: dict[str, str] = {}
    for match in re.finditer(r"location\s+((?:=\s+)?\S+)\s*\{(.*?)\n    \}", text, re.S):
        blocks[match.group(1)] = match.group(2)
    return blocks


def test_studio_host_routes_every_path_of_the_former_proxy_host() -> None:
    """The core serves one upstream per host; the console's nginx routes the paths."""
    blocks = _locations(ROUTES.read_text(encoding="utf-8"))
    assert set(blocks) == {*GATEWAY_PATHS, *BUILDER_PATHS}
    for path in GATEWAY_PATHS:
        assert "proxy_pass $papaia_studio_gateway;" in blocks[path], path
    assert "proxy_pass $papaia_studio_builder_mcp;" in blocks[BUILDER_PATHS[0]]
    # The public resource /builder/mcp is served at /mcp of the builder MCP server.
    assert "rewrite ^/builder/mcp(.*)$ /mcp$1 break;" in blocks["/builder/mcp"]
    assert "proxy_pass $papaia_studio_builder_mcp;" in blocks["/builder/mcp"]
    for path, block in blocks.items():
        assert "include /etc/papaia-studio/proxy-headers.conf;" in block, path
    headers = (CONSOLE_DIR / "nginx" / "proxy-headers.conf").read_text(encoding="utf-8")
    # Identity is established by the gateway only.
    assert 'proxy_set_header X-Papaia-Studio-Principal "";' in headers
    assert "proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;" in headers
    assert "proxy_buffering off;" in blocks["/gw/"]
    assert "proxy_buffering off;" in blocks["/builder/mcp"]


def _rendered_routes() -> str:
    """console.conf (resolver, gateway, documents) and routes.conf as the add-on renders them."""
    console = (CONSOLE_DIR / "nginx" / "console.conf.template").read_text(encoding="utf-8")
    text = console + "\n" + ROUTES.read_text(encoding="utf-8")
    return (
        text.replace("${PAPAIA_STUDIO_GATEWAY_UPSTREAM}", "papaia-studio-gateway:8080")
        .replace("${PAPAIA_STUDIO_BUILDER_MCP_UPSTREAM}", "papaia-studio-builder-mcp:8090")
        .replace("${PAPAIA_STUDIO_RESOLVER}", "127.0.0.11")
    )


def test_upstreams_resolve_per_request_not_at_start() -> None:
    """The console starts before the gateway and the builder MCP server exist and
    follows their new address after a recreate: no upstream name is resolved when
    nginx loads its configuration (STU-26-A1, A3)."""
    text = _rendered_routes()
    code = "\n".join(line.split("#", 1)[0].rstrip() for line in text.splitlines())
    # The container's own DNS (Docker's embedded DNS here), asked again every 10 seconds.
    assert re.search(r"^\s*resolver 127\.0\.0\.11 valid=10s ipv6=off;$", code, re.M)
    script = (CONSOLE_DIR / "docker-entrypoint.sh").read_text(encoding="utf-8")
    assert "/etc/resolv.conf" in script
    assert re.search(
        r"^\s*set \$papaia_studio_gateway http://papaia-studio-gateway:8080;$", code, re.M
    )
    assert re.search(
        r"^\s*set \$papaia_studio_builder_mcp http://papaia-studio-builder-mcp:8090;$",
        code,
        re.M,
    )
    passes = re.findall(r"proxy_pass\s+([^;]+);", code)
    assert passes
    # Only variables: a literal host name in proxy_pass is resolved once at load.
    assert all(target.startswith("$papaia_studio_") for target in passes), passes


def test_console_routes_only_when_the_builder_upstream_is_set(compose: dict[str, Any]) -> None:
    script = (CONSOLE_DIR / "docker-entrypoint.sh").read_text(encoding="utf-8")
    assert "routes.conf.template" in script
    # The gateway takes every document in every edition; the builder MCP server's
    # paths only in the add-on (ADR-0084).
    assert "${PAPAIA_STUDIO_GATEWAY_UPSTREAM} ${PAPAIA_STUDIO_RESOLVER}" in script
    assert "envsubst '${PAPAIA_STUDIO_BUILDER_MCP_UPSTREAM}'" in script
    console = dict(iter_services(compose))["papaia-studio-console"]["environment"]
    assert console["PAPAIA_STUDIO_GATEWAY_UPSTREAM"] == "papaia-studio-gateway:8080"
    assert console["PAPAIA_STUDIO_BUILDER_MCP_UPSTREAM"] == "papaia-studio-builder-mcp:8090"
    conf = (CONSOLE_DIR / "nginx" / "console.conf.template").read_text(encoding="utf-8")
    assert "include /tmp/papaia-studio/routes.conf;" in conf


# --- ports and forwarding ----------------------------------------------------


def test_no_service_publishes_a_port(compose: dict[str, Any]) -> None:
    for name, service in iter_services(compose):
        assert "ports" not in service, name


def test_the_drop_folder_lies_apart_from_the_shipped_files(compose: dict[str, Any]) -> None:
    """An upgrade brings a new folder, so operator data keeps out of the folder of the add-on."""
    variable = "PAPAIA_STUDIO_FILE_SOURCES_HOST_DIR"
    default = f"${{PAPAIA_WORKSPACE_DIR:-{WORKSPACE_PLACEHOLDER}}}/{DROP_FOLDER}"
    mounts = [
        volume
        for _, service in iter_services(compose)
        for volume in service.get("volumes", [])
        if isinstance(volume, str) and variable in volume
    ]
    assert mounts == [f"${{{variable}:-{default}}}:{DROP_TARGET}:ro"]
    example = ENV_EXAMPLE.read_text(encoding="utf-8")
    assert f"\n{variable}=\n" in example
    # Seeded into the add-on's .env, this key would win over the core's value.
    assert not re.search(r"^PAPAIA_WORKSPACE_DIR=", example, re.MULTILINE)


def test_forwarded_headers_are_believed_only_from_the_app_network(
    compose: dict[str, Any],
) -> None:
    """`FORWARDED_ALLOW_IPS` is the CIDR of the proxy's network, never `*` (STU-26-A6)."""
    (pool,) = compose["networks"][APP_NETWORK]["ipam"]["config"]
    subnet = pool["subnet"]
    assert subnet.startswith("${PAPAIA_STUDIO_NET_SUBNET:-")
    services = dict(iter_services(compose))
    assert (
        services["papaia-studio-gateway"]["environment"]["PAPAIA_STUDIO_FORWARDED_ALLOW_IPS"]
        == subnet
    )
    builder = services["papaia-studio-builder-mcp"]["environment"]
    assert builder["PAPAIA_STUDIO_BUILDER_FORWARDED_ALLOW_IPS"] == subnet
    assert not re.search(r"FORWARDED_ALLOW_IPS=", ENV_EXAMPLE.read_text(encoding="utf-8"))


def _dummy_env(tmp_path: Path, **overrides: str) -> Path:
    lines = []
    for line in ENV_EXAMPLE.read_text(encoding="utf-8").splitlines():
        key, sep, value = line.partition("=")
        if not sep or line.startswith("#"):
            continue
        if key in overrides:
            value = overrides.pop(key)
        elif value in ("CHANGE_ME", "GENERATE_SECRET"):
            value = "validate-only"
        lines.append(f"{key}={value}")
    lines += [f"{key}={value}" for key, value in overrides.items()]
    path = tmp_path / "addon.env"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _render(tmp_path: Path, **overrides: str) -> dict[str, Any]:
    if shutil.which("docker") is None:
        pytest.skip("the docker CLI renders the Compose file; the deploy job provides it")
    env = _dummy_env(
        tmp_path,
        PAPAIA_CONFIG_DIR=str(tmp_path / "config"),
        OIDC_ISSUER="https://auth.example.com/realms/papaia",
        PAPAIA_STUDIO_PUBLIC_URL="https://studio.example.com",
        **overrides,
    )
    result = subprocess.run(  # noqa: S603 - fixed arguments
        [  # noqa: S607 - resolved through PATH on purpose
            "docker",
            "compose",
            "-p",
            "papaia-studio-render",
            "-f",
            str(COMPOSE),
            "--env-file",
            str(env),
            "config",
            "--format",
            "json",
        ],  # fmt: skip
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    rendered: dict[str, Any] = json.loads(result.stdout)
    return rendered


@pytest.mark.parametrize(
    "usercontent",
    ["", "https://example-apps.com"],
    ids=["single-domain", "second-domain"],
)
def test_rendered_compose_publishes_no_port(tmp_path: Path, usercontent: str) -> None:
    """Install with and without a second domain renders; no service has `ports:`."""
    rendered = _render(tmp_path, PAPAIA_STUDIO_USERCONTENT_URL=usercontent)
    for name, service in rendered["services"].items():
        assert not service.get("ports"), name
    gateway = rendered["services"]["papaia-studio-gateway"]["environment"]
    allowed = gateway["PAPAIA_STUDIO_FORWARDED_ALLOW_IPS"]
    assert allowed != "*"
    assert allowed == rendered["networks"][APP_NETWORK]["ipam"]["config"][0]["subnet"]
    console = rendered["services"]["papaia-studio-console"]["environment"]
    assert console["PAPAIA_STUDIO_USERCONTENT_URL"] == usercontent
    assert console["PAPAIA_STUDIO_CORE_APP_DOMAIN"] == ""


@pytest.mark.parametrize(
    ("values", "source"),
    [
        ({}, f"{WORKSPACE_PLACEHOLDER}/{DROP_FOLDER}"),
        ({"PAPAIA_WORKSPACE_DIR": ""}, f"{WORKSPACE_PLACEHOLDER}/{DROP_FOLDER}"),
        ({"PAPAIA_WORKSPACE_DIR": "/srv/ws"}, f"/srv/ws/{DROP_FOLDER}"),
        (
            {
                "PAPAIA_WORKSPACE_DIR": "/srv/ws",
                "PAPAIA_STUDIO_FILE_SOURCES_HOST_DIR": "/srv/studio-files",
            },
            "/srv/studio-files",
        ),
    ],
    ids=["workspace-missing", "workspace-empty", "workspace-set", "own-folder"],
)
def test_the_drop_folder_of_the_host(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, values: dict[str, str], source: str
) -> None:
    """Without a workspace the placeholder of the core applies, never /addon-data."""
    monkeypatch.delenv("PAPAIA_WORKSPACE_DIR", raising=False)
    rendered = _render(tmp_path, **values)
    volumes = rendered["services"]["papaia-studio-gateway"]["volumes"]
    (mount,) = [volume for volume in volumes if volume["target"] == DROP_TARGET]
    assert (mount["source"], mount["read_only"]) == (source, True)


def test_console_reads_the_app_domain_of_the_core(tmp_path: Path) -> None:
    """The root .env of the core is an env file of the add-on's compose call; the
    console learns the core's app domain from INGRESS_APP_DOMAIN in it."""
    rendered = _render(tmp_path, INGRESS_APP_DOMAIN="example-apps.com")
    console = rendered["services"]["papaia-studio-console"]["environment"]
    assert console["PAPAIA_STUDIO_CORE_APP_DOMAIN"] == "example-apps.com"


def test_a_key_in_use_wins_over_a_generated_one(tmp_path: Path) -> None:
    """An update adds generated keys; what an installation set before stays in force (ADR-0107)."""
    settings = {
        "SESSION_ENCRYPTION": ("papaia-studio-gateway", "PAPAIA_STUDIO_SESSION_ENCRYPTION_KEY"),
        "PSEUDONYM": ("papaia-studio-gateway", "PAPAIA_STUDIO_PSEUDONYM_KEY"),
        "TRAIL_PSEUDONYM": ("papaia-studio-control-plane", "PAPAIA_STUDIO_CP_TRAIL_PSEUDONYM_KEY"),
        "TRAIL_MAPPING": ("papaia-studio-control-plane", "PAPAIA_STUDIO_CP_TRAIL_MAPPING_KEY"),
        "ATTRIBUTE_SIGNING": (
            "papaia-studio-control-plane",
            "PAPAIA_STUDIO_CP_ATTRIBUTE_SIGNING_KEY",
        ),
        "DATA_ENCRYPTION": ("papaia-studio-control-plane", "PAPAIA_STUDIO_CP_DATA_ENCRYPTION_KEY"),
    }
    generated = {f"PAPAIA_STUDIO_{name}_COOKIE_SECRET": f"generated-{name}" for name in settings}
    used = {f"PAPAIA_STUDIO_{name}_KEY": f"in-use-{name}" for name in settings}
    updated = _render(tmp_path, **generated, **used)["services"]
    fresh = _render(tmp_path, **generated)["services"]
    for name, (service, variable) in settings.items():
        assert updated[service]["environment"][variable] == f"in-use-{name}"
        assert fresh[service]["environment"][variable] == f"generated-{name}"
    migrate = updated["papaia-studio-migrate"]["environment"]
    assert migrate["PAPAIA_STUDIO_CP_TRAIL_PSEUDONYM_KEY"] == "in-use-TRAIL_PSEUDONYM"


# --- single domain or second domain (E-20) -----------------------------------


def test_app_domain_question_is_optional(manifest: dict[str, Any]) -> None:
    prompt = manifest["env_prompts"]["PAPAIA_STUDIO_USERCONTENT_URL"]
    pattern = re.compile(prompt["pattern"])
    for value in ("", "https://example-apps.com", "https://apps.example.com"):
        assert pattern.fullmatch(value), value
    for value in ("http://apps.example.com", "https://apps.example.com/x", "javascript:x"):
        assert not pattern.fullmatch(value), value
    assert "registrable" not in prompt["hint"].lower()
    assert re.search(
        r"^PAPAIA_STUDIO_USERCONTENT_URL=$", ENV_EXAMPLE.read_text(encoding="utf-8"), re.M
    )


def test_no_text_demands_a_second_domain() -> None:
    for path in (
        MANIFEST,
        ENV_EXAMPLE,
        ADDON_DIR / "README.md",
        DEPLOY_DIR / "helm" / "papaia-studio" / "values.yaml",
    ):
        text = path.read_text(encoding="utf-8").lower()
        assert "different registrable" not in text, path.name
        assert "two registrable domains" not in text, path.name


def _origin(
    public: str, usercontent: str, core_app_domain: str = ""
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - fixed program
        ["sh", str(ORIGIN_SCRIPT)],  # noqa: S607 - POSIX shell through PATH
        env={
            "PATH": "/usr/bin:/bin",
            "PAPAIA_STUDIO_PUBLIC_URL": public,
            "PAPAIA_STUDIO_USERCONTENT_URL": usercontent,
            "PAPAIA_STUDIO_CORE_APP_DOMAIN": core_app_domain,
        },
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize(
    ("public", "usercontent", "core_app_domain", "expected"),
    [
        # Second domain set in Studio, core without one (server single domain).
        ("https://studio.example.com", "https://example-apps.com", "", "https://example-apps.com"),
        # Server single domain (core fallback apps.<base domain>).
        ("https://studio.example.com", "", "", "https://apps.example.com"),
        ("https://studio.example.com/", "", "", "https://apps.example.com"),
        ("https://studio.example.com:443", "", "", "https://apps.example.com"),
        # Server with INGRESS_APP_DOMAIN: the core's `apps` host is that domain.
        ("https://studio.example.com", "", "example-apps.com", "https://example-apps.com"),
        ("https://studio.example.com", "", "Example-Apps.com", "https://example-apps.com"),
        (
            "https://studio.example.com:8443",
            "",
            "example-apps.com",
            "https://example-apps.com:8443",
        ),
        (
            "https://studio.example.com",
            "https://example-apps.com:443",
            "example-apps.com",
            "https://example-apps.com",
        ),
        # Local install: the core's `apps` host is <env>.papaia-apps.localhost.
        (
            "https://studio.itest.papaia.localhost:8443",
            "",
            "",
            "https://itest.papaia-apps.localhost:8443",
        ),
        ("https://studio.papaia.localhost", "", "", "https://papaia-apps.localhost"),
        (
            "https://studio.itest.papaia.localhost:8443",
            "https://itest.papaia-apps.localhost:8443",
            "",
            "https://itest.papaia-apps.localhost:8443",
        ),
        # Local install with INGRESS_APP_DOMAIN: that domain wins, as in the core.
        (
            "https://studio.itest.papaia.localhost:8443",
            "",
            "apps.test",
            "https://apps.test:8443",
        ),
        ("http://localhost:5173", "http://127.0.0.1:5174", "", "http://127.0.0.1:5174"),
    ],
)
def test_app_origin_with_and_without_second_domain(
    public: str, usercontent: str, core_app_domain: str, expected: str
) -> None:
    result = _origin(public, usercontent, core_app_domain)
    assert result.returncode == 0, result.stderr
    assert result.stdout == expected + "\n"


@pytest.mark.parametrize(
    ("public", "usercontent"),
    [
        # The app host on the console and gateway origin.
        ("https://studio.example.com", "https://studio.example.com"),
        ("https://studio.example.com/", "https://studio.example.com"),
        ("https://studio.example.com", "https://studio.example.com:443"),
        ("https://studio.example.com:443", "https://studio.example.com"),
        # The bare base domain above the studio host is a platform host too.
        ("https://studio.example.com", "https://example.com"),
        ("https://studio.example.com:8443", "https://example.com:8443"),
        # Nothing to derive from.
        ("", ""),
        ("https://example", ""),
        # Not a bare origin.
        ("https://studio.example.com", "https://apps.example.com/a"),
        ("https://studio.example.com", "https://user@apps.example.com"),
        ("https://studio.example.com", "http://apps.example.com"),
        ("https://studio.example.com", "https://apps.example.com; script-src *"),
        ("https://studio.example.com/x", ""),
    ],
)
def test_app_origin_refused(public: str, usercontent: str) -> None:
    result = _origin(public, usercontent)
    assert result.returncode != 0
    assert result.stdout == ""
    assert result.stderr.startswith("papaia-studio-console: ")


@pytest.mark.parametrize(
    ("public", "usercontent", "core_app_domain"),
    [
        # The core serves the apps host on its own app domain; another origin
        # would point the console's CSP at a host without a proxy host.
        ("https://studio.example.com", "https://apps.example.com", "example-apps.com"),
        ("https://studio.example.com", "https://other-apps.com", "example-apps.com"),
        ("https://studio.example.com:8443", "https://example-apps.com", "example-apps.com"),
        # Not a domain.
        ("https://studio.example.com", "", "example-apps.com/x"),
        ("https://studio.example.com", "", "https://example-apps.com"),
        ("https://studio.example.com", "", "localhost"),
    ],
)
def test_app_origin_must_match_the_core(
    public: str, usercontent: str, core_app_domain: str
) -> None:
    result = _origin(public, usercontent, core_app_domain)
    assert result.returncode != 0
    assert result.stdout == ""
    assert result.stderr.startswith("papaia-studio-console: ")


@pytest.mark.parametrize(
    ("public", "usercontent", "core_app_domain"),
    [
        ("https://studio.example.com", "https://example-apps.com", ""),
        ("https://studio.example.com", "", ""),
        ("https://studio.example.com:443", "", ""),
        ("https://studio.example.com:8443", "", "example-apps.com"),
        ("https://studio.example.com", "", "Example-Apps.com"),
        ("https://studio.itest.papaia.localhost:8443", "", ""),
        ("https://studio.papaia.localhost", "", ""),
        ("https://studio.itest.papaia.localhost:8443", "", "apps.test"),
        ("http://localhost:5173", "http://127.0.0.1:5174", ""),
        # Refused by both.
        ("https://studio.example.com", "https://studio.example.com", ""),
        ("https://studio.example.com", "https://example.com", ""),
        ("https://studio.example.com", "https://other-apps.com", "example-apps.com"),
        ("https://example", "", ""),
        ("", "", ""),
    ],
)
def test_gateway_and_console_agree_on_the_app_origin(
    public: str, usercontent: str, core_app_domain: str
) -> None:
    # The gateway refuses writes from the app origin (security §4.1 (3)); it
    # must name the same origin the console frames (S-08 Nr. 1).
    result = _origin(public, usercontent, core_app_domain)
    try:
        derived: str | None = derive_app_origin(public, usercontent, core_app_domain)
    except AppOriginError:
        derived = None
    if result.returncode == 0:
        assert derived == result.stdout.strip()
    else:
        assert derived is None


def test_gateway_gets_the_core_app_domain(compose: dict[str, Any]) -> None:
    env = compose["services"]["papaia-studio-gateway"]["environment"]
    assert env["PAPAIA_STUDIO_CORE_APP_DOMAIN"] == "${INGRESS_APP_DOMAIN:-}"


# --- audit rows with the core's audit certificate (#15) ------------------------

AUDIT_CLIENTS = "${PAPAIA_CONFIG_DIR:?required}/infra/audit/clients/papaia-studio"
AUDIT_COPY = "papaia-studio-audit-client"


def _long_mounts(service: dict[str, Any]) -> list[dict[str, Any]]:
    """Every mount of a service in the long form."""
    found: list[dict[str, Any]] = []
    for mount in service.get("volumes", []):
        if isinstance(mount, dict):
            found.append(mount)
            continue
        source, target, *mode = str(mount).split(":")
        found.append({"source": source, "target": target, "read_only": mode == ["ro"]})
    return found


def test_the_audit_certificate_reaches_the_gateway_by_a_step_of_its_own(
    manifest: dict[str, Any], compose: dict[str, Any]
) -> None:
    """papaia-audit takes only certificates of its own ingest CA, never one of the
    suite PKI: the gateway delivers with the certificate the core issues for
    papaia-studio, which papaia-studio-audit-init copies for it (ADR-0081)."""
    services = dict(iter_services(compose))
    step, gateway = services["papaia-studio-audit-init"], services["papaia-studio-gateway"]
    assert step["user"] == "0:0"
    assert step["network_mode"] == "none"
    assert step["restart"] == "no"
    assert step["read_only"] is True
    assert step["cap_drop"] == ["ALL"]
    # Read the key whoever owns it, hand the copy over; never DAC_READ_SEARCH.
    assert step["cap_add"] == ["CHOWN", "DAC_OVERRIDE"]
    assert step["image"] == gateway["image"]
    assert "environment" not in step
    mounts = {m["target"]: m for m in _long_mounts(step)}
    # The folder of this source only, read-only, created when missing so that an
    # installation without the certificate starts; never the folder of every source.
    source = mounts["/audit-client"]
    assert (source["type"], source["source"]) == ("bind", AUDIT_CLIENTS)
    assert source["read_only"] is True
    assert source["bind"] == {"create_host_path": True}
    script = mounts["/etc/papaia-studio/audit"]
    assert (script["source"], script["read_only"]) == ("./integration/studio-audit", True)
    assert (ADDON_DIR / "integration" / "studio-audit" / "copy-client.sh").is_file()
    copy = mounts["/audit-copy"]
    assert (copy["type"], copy["source"]) == ("volume", AUDIT_COPY)
    assert copy.get("read_only") is not True
    assert len(mounts) == 3
    assert step["entrypoint"] == ["/bin/sh", "/etc/papaia-studio/audit/copy-client.sh"]
    origin, target, owner = step["command"]
    assert (origin, target) == ("/audit-client", "/audit-copy/client")
    # The copy belongs to the account the gateway runs as.
    assert owner == gateway["user"] == "10001:10001"
    (seen,) = [m for m in _long_mounts(gateway) if m["source"] == AUDIT_COPY]
    assert (seen["type"], seen["read_only"]) == ("volume", True)
    env = gateway["environment"]
    assert env["PAPAIA_STUDIO_AUDIT_CLIENT_DIR"] == seen["target"] + target.removeprefix(
        "/audit-copy"
    )
    assert env["PAPAIA_STUDIO_AUDIT_INGEST_URL"] == "https://papaia-audit:8443/v1/ingest"
    assert gateway["depends_on"]["papaia-studio-audit-init"] == {
        "condition": "service_completed_successfully"
    }
    # No other service sees the copy or any folder of the core's audit store.
    for name, service in services.items():
        for m in _long_mounts(service):
            if m["source"] == AUDIT_COPY:
                assert name in ("papaia-studio-audit-init", "papaia-studio-gateway"), name
            if "infra/audit" in str(m["source"]):
                assert (name, m["source"]) == ("papaia-studio-audit-init", AUDIT_CLIENTS)
    # The gateway reaches papaia-audit on the app network the core attaches it to.
    assert "papaia-audit" in manifest["networks"]["attach"]
    assert APP_NETWORK in _networks_of(gateway)
    assert compose["networks"][APP_NETWORK]["name"] == manifest["networks"]["app_network"]
    decisions = {entry["name"]: entry["backup"] for entry in manifest["volumes"]}
    assert decisions[AUDIT_COPY] == "exclude"
    notes = " ".join(manifest["install_notes"])
    assert "papaia-ctl audit cert papaia-studio" in notes
    assert "papaia-ctl addon start papaia-studio" in notes
