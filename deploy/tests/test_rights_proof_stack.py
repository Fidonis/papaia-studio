"""The rights-proof overlay is reproducible and synthetic (M2).

The suite in tests/e2e/rights-proof/ is only as credible as its stack: the
images must be the exact ones that were checked (pinned by digest), the realm
must be the development realm plus the documented additions (generated, not
hand-edited), only synthetic people may appear, and the wiki leg may never
run against a stand-in image.
"""

from __future__ import annotations

import importlib.util
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from deploy_helpers import COMPOSE_DIR, iter_services, load_yaml

RP_DIR = COMPOSE_DIR / "rights-proof"
OVERLAY = RP_DIR / "docker-compose.rights-proof.yml"
DIGEST = re.compile(r"^[^@\s]+:[^@\s]+@sha256:[0-9a-f]{64}$")
LOCAL_WIKI_IMAGE = "papaia-studio-rp/mediawiki-mcp-rbac:local"
LOCAL_MEDIAWIKI_IMAGE = "papaia-studio-rp/mediawiki-oauth:local"
REPO = COMPOSE_DIR.parents[1]
# Newest MediaWiki 1.44 patch release (checked 2026-11-25), by digest.
WIKI_BASE = (
    "docker.io/library/mediawiki:1.44.6"
    "@sha256:6f0d98ed0de83befd57eafae0fd34f87513d36bf4b05dd78b029b964fa1b2b22"
)
SNAPSHOT_TIMESTAMP = re.compile(r"^ARG DEBIAN_SNAPSHOT=(\d{8}T\d{6}Z)$", re.MULTILINE)
ARCHIVE_KEYRING = "/usr/share/keyrings/debian-archive-keyring.pgp"
CONNECTOR_FIELDS = {
    "name",
    "url",
    "transport",
    "auth_mode",
    "audience",
    "location",
    "processor_agreement",
    "token_exchange",
    "knowledge_source",
}


def _module(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"rp_{name}", RP_DIR / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def overlay() -> dict[str, Any]:
    data: dict[str, Any] = load_yaml(OVERLAY)
    return data


def test_every_image_is_pinned_by_digest(overlay: dict[str, Any]) -> None:
    for name, service in iter_services(overlay):
        image = service.get("image")
        if image is None:
            continue
        if image == LOCAL_WIKI_IMAGE:
            assert name in {"rp-wiki-mcp", "rp-wiki-acl"}, name
            continue
        if image == LOCAL_MEDIAWIKI_IMAGE:
            # Built here from pinned bases (MediaWiki plus Extension:OAuth).
            assert name == "rp-mediawiki", name
            continue
        assert DIGEST.match(image), f"{name}: {image} is not pinned by digest"


def test_the_wiki_with_oauth_is_built_from_pinned_sources() -> None:
    dockerfile = (RP_DIR / "mediawiki" / "Dockerfile").read_text(encoding="utf-8")
    bases = [line.split()[1] for line in dockerfile.splitlines() if line.startswith("FROM ")]
    assert bases and all(DIGEST.match(b) for b in bases), bases
    assert re.search(r"^ARG EXTENSION_OAUTH_COMMIT=[0-9a-f]{40}$", dockerfile, re.MULTILINE)


def _wiki_run_steps() -> list[str]:
    """The RUN steps of the wiki Dockerfile, continuation lines joined."""
    text = (RP_DIR / "mediawiki" / "Dockerfile").read_text(encoding="utf-8")
    joined = re.sub(r"\\\n\s*", " ", text)
    return [line[4:] for line in joined.splitlines() if line.startswith("RUN ")]


def _wiki_dockerfile() -> str:
    return (RP_DIR / "mediawiki" / "Dockerfile").read_text(encoding="utf-8")


def test_the_wiki_is_built_on_the_newest_1_44_digest() -> None:
    lines = _wiki_dockerfile().splitlines()
    bases = [line.split()[1] for line in lines if line.startswith("FROM ")]
    assert WIKI_BASE in bases, bases


def test_the_wiki_upgrades_from_a_pinned_debian_snapshot() -> None:
    # Test image only (owner decision): every Debian package is brought to the
    # state of one snapshot.debian.org timestamp, so the build is reproducible
    # and the scan finds no HIGH or CRITICAL Debian finding with a fix.
    dockerfile = _wiki_dockerfile()
    stamps = SNAPSHOT_TIMESTAMP.findall(dockerfile)
    assert len(stamps) == 1, stamps
    steps = _wiki_run_steps()
    [step] = [s for s in steps if "apt-get update" in s]
    for archive, suites in (
        ("debian", "trixie trixie-updates"),
        ("debian-security", "trixie-security"),
    ):
        assert f"https://snapshot.debian.org/archive/{archive}/${{DEBIAN_SNAPSHOT}}" in step
        assert f"Suites: {suites}" in step
    assert step.count(f"Signed-By: {ARCHIVE_KEYRING}") == 2, step
    assert "> /etc/apt/sources.list.d/debian.sources" in step
    commands = [c.strip() for c in re.split(r"&&|;", step)]
    # The build argument is checked before it reaches a URL.
    assert commands[0] == """printf '%s' "${DEBIAN_SNAPSHOT}" | grep -Eqx '[0-9]{8}T[0-9]{6}Z'"""
    upgrades = [c for c in commands if re.search(r"\bapt-get\b.*\bupgrade\b", c)]
    assert len(upgrades) == 1, upgrades
    assert re.search(r"\bapt-get\s+(-\S+\s+)*upgrade\b", upgrades[0]), upgrades[0]
    # Lists from the snapshot first, then the upgrade, then the build tools.
    update = next(i for i, c in enumerate(commands) if c.startswith("apt-get update"))
    upgrade = commands.index(upgrades[0])
    install = next(i for i, c in enumerate(commands) if re.search(r"\bapt-get\s+install\b", c))
    assert update < upgrade < install, commands
    # The snapshot is recorded where people read about the image.
    readme = (RP_DIR / "mediawiki" / "README.md").read_text(encoding="utf-8")
    assert stamps[0] in readme
    assert "1.44.6" in readme


def test_the_wiki_keeps_the_apt_signature_checks() -> None:
    insecure = re.compile(
        r"--allow-unauthenticated|--allow-downgrades|--allow-insecure-repositories"
        r"|AllowInsecureRepositories|AllowDowngradeToInsecureRepositories|trusted=yes"
        r"|--force-yes|\bdist-upgrade\b|\bfull-upgrade\b|--with-new-pkgs|\bapt\s+install\b"
        r"|Trusted:\s*yes|--allow-remove-essential|--allow-change-held-packages"
    )
    steps = _wiki_run_steps()
    assert steps
    assert [s for s in steps if insecure.search(s)] == []
    # Package lists do not stay in the image.
    for step in steps:
        if "apt-get update" in step:
            assert "rm -rf /var/lib/apt/lists/*" in step, step


def test_the_wiki_image_has_its_own_scan() -> None:
    makefile = (REPO / "Makefile").read_text(encoding="utf-8")
    target = re.search(
        r"^rights-proof-image-scan:.*?(?=^\S|\Z)", makefile, re.MULTILINE | re.DOTALL
    )
    assert target is not None, "make target rights-proof-image-scan is missing"
    body = target.group(0)
    assert "rights-proof/mediawiki" in body
    # Same gate as every image: HIGH and CRITICAL with a fix fail, the rest is listed.
    assert "$(TRIVY_RUN) --pkg-types os --output /scan/rp-mediawiki.json" in body
    assert "$(SCAN_GATE) --report $(SCAN_DIR)/rp-mediawiki.json" in body
    # The gate appends to no-fix.txt; a repeated run starts from an empty list.
    reset = body.find("rm -f $(SCAN_DIR)/no-fix.txt")
    assert 0 <= reset < body.find("$(SCAN_GATE)"), "no-fix.txt is reset before the gate runs"
    scanner = re.search(r"^TRIVY_RUN :=.*?(?=^\S)", makefile, re.MULTILINE | re.DOTALL)
    assert scanner is not None
    assert "--ignore-unfixed" not in scanner.group(0)
    assert "--severity" not in scanner.group(0)
    workflow = load_yaml(REPO / ".github" / "workflows" / "rights-proof.yml")
    runs = [
        str(step.get("run", ""))
        for job in workflow["jobs"].values()
        for step in job.get("steps", [])
    ]
    assert any("make rights-proof-image-scan" in run for run in runs), runs
    wiki = workflow["jobs"]["wiki-image"]["steps"]
    assert any("setup-uv" in str(step.get("uses")) for step in wiki), "the gate needs uv"


def test_wiki_server_is_built_never_pulled(overlay: dict[str, Any]) -> None:
    """Without the build context the build fails; it never falls back to another image."""
    services = dict(iter_services(overlay))
    wiki = services["rp-wiki-mcp"]
    assert wiki["build"]["context"].startswith("${PAPAIA_STUDIO_RP_WIKI_MCP_CONTEXT:-")
    placeholder = RP_DIR / "wiki-context-missing"
    assert placeholder.is_dir()
    assert not (placeholder / "docker" / "Dockerfile").exists()
    assert wiki["profiles"] == ["rights-proof-wiki"]
    assert services["rp-mediawiki"]["profiles"] == ["rights-proof-wiki"]


def test_test_services_are_profile_gated(overlay: dict[str, Any]) -> None:
    for name, service in iter_services(overlay):
        if name in {"keycloak", "control-plane", "migrate"}:
            assert "profiles" not in service, name
            continue
        assert service["profiles"][0].startswith("rights-proof"), name


def test_seed_directory_replaces_dev_seed(overlay: dict[str, Any]) -> None:
    services = dict(iter_services(overlay))
    for name in ("control-plane", "migrate"):
        assert services[name]["volumes"] == [
            "./rights-proof/catalog:/etc/papaia-studio/catalog-seed:ro"
        ]


def test_realm_is_generated_and_current() -> None:
    build_realm = _module("build_realm")
    assert build_realm.main(["--check"]) == 0, "run deploy/compose/rights-proof/build_realm.py"


def test_realm_additions() -> None:
    realm = json.loads((RP_DIR / "realm-papaia-studio.json").read_text(encoding="utf-8"))
    assert realm["accessTokenLifespan"] == 60
    assert realm["ssoSessionIdleTimeout"] >= 3600
    assert realm["ssoSessionMaxLifespan"] >= 8 * 3600
    clients = {c["clientId"]: c for c in realm["clients"]}
    for audience in ("mcp-paperless", "mcp-qdrant", "wiki-mcp", "mcp-knowledge-map"):
        assert audience in clients
        assert not clients[audience]["standardFlowEnabled"]
        assert not clients[audience]["directAccessGrantsEnabled"]
    mapped = {
        m["config"].get("included.client.audience")
        for m in clients["papaia-studio-gateway"]["protocolMappers"]
        if m["protocolMapper"] == "oidc-audience-mapper"
    }
    assert {"mcp-paperless", "mcp-qdrant", "wiki-mcp", "mcp-knowledge-map"} <= mapped
    users = {u["username"]: u for u in realm["users"]}
    assert users["rp-alice"]["groups"][0] == "/rp-finance"
    assert users["rp-bob"]["groups"][0] == "/rp-sales"
    groups = {g["name"]: g for g in realm["groups"]}
    assert groups["rp-finance"]["realmRoles"] == ["rp-finance"]
    gateway = clients["papaia-studio-gateway"]
    logout = gateway["attributes"]["post.logout.redirect.uris"].split("##")
    assert "${PAPAIA_STUDIO_PUBLIC_URL}/_kit/signed-out" in logout


def test_only_synthetic_people() -> None:
    """Every account is a placeholder on the reserved example domain, no real password."""
    realm = json.loads((RP_DIR / "realm-papaia-studio.json").read_text(encoding="utf-8"))
    for user in realm["users"]:
        assert user["email"].endswith("@papaia-studio.example"), user["username"]
        for credential in user.get("credentials", []):
            assert credential["value"] == "${PAPAIA_STUDIO_DEV_USER_PASSWORD}"
    seed = _module("seed")
    assert set(seed.USERS) == {"rp-alice", "rp-bob"}
    assert set(seed.DOCUMENTS) == {"RP-A", "RP-B"}


def test_qdrant_grant_uses_the_servers_point_ids() -> None:
    """The server addresses grants by uuid5(namespace, 'role|collection')."""
    seed = _module("seed")
    assert str(seed.ACL_NAMESPACE) == "8c9f3b0e-4a5d-4d0a-9f1e-7d6c5b2a1f00"


def test_catalog_seed_documents() -> None:
    documents = sorted((RP_DIR / "catalog" / "default" / "connectors").glob("*.yaml"))
    assert {p.stem for p in documents} == {"rp-paperless", "rp-qdrant", "rp-wiki"}
    services = dict(iter_services(load_yaml(OVERLAY)))
    for path in documents:
        body = load_yaml(path)
        assert set(body) <= CONNECTOR_FIELDS, path.name
        assert body["name"] == path.stem
        assert body["auth_mode"] == "token_exchange"
        assert body["token_exchange"]["audience"] == body["audience"]
        assert body["token_exchange"]["client_id"] == "papaia-studio-gateway"
        host = re.match(r"http://([^:/]+)", body["url"])
        assert host is not None and host.group(1) in services, path.name


def test_overlay_renders() -> None:
    if shutil.which("docker") is None:
        pytest.skip("docker is not installed")
    env = Path(__file__).resolve().parent / "fixtures" / "rights-proof.env"
    result = subprocess.run(  # noqa: S603 - fixed arguments
        [  # noqa: S607 - docker resolved through PATH on purpose
            "docker",
            "compose",
            "-f",
            str(COMPOSE_DIR / "docker-compose.yml"),
            "-f",
            str(OVERLAY),
            "--env-file",
            str(env),
            "--profile",
            "dev",
            "--profile",
            "rights-proof",
            "--profile",
            "rights-proof-wiki",
            "config",
            "--quiet",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if "Cannot connect" in result.stderr:
        pytest.skip("docker daemon not reachable")
    assert result.returncode == 0, result.stderr
