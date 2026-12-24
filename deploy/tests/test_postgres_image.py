"""The PostgreSQL image of papaia Studio (services/postgres, ADR-0101).

The image is the official Alpine image without ``gosu``: it runs as 70:70
wherever Studio starts it, refuses to start as root, keeps the official
entrypoint and sorts text as the databases already in use expect.
"""

from __future__ import annotations

import re
import subprocess
import time
import uuid
from typing import Any

import pytest
from deploy_helpers import ADDON_DIR, COMPOSE_DIR, DEPLOY_DIR, HELM_DIR, interpolate, load_yaml
from test_helm_ha import _by_kind, _manifests, _render

DOCKERFILE = DEPLOY_DIR.parent / "services" / "postgres" / "Dockerfile"
COMPOSE_IMAGE = "ghcr.io/fidonis/papaia-studio-postgres"
# The libraries that sort text. Data directories of both digests 0.2.0 pinned (ICU
# 78.1 with musl 1.2.6-r3, and these versions) were opened with this image, with
# the same order and clean indexes: another version needs the comparison of
# docs/operations/release.md, section "The PostgreSQL image".
SORTING = {"musl": "1.2.6-r7", "icu-libs": "78.3-r0", "icu-data-full": "78.3-r0"}
BACKUP = ("backup.enabled=true", "backup.existingSecret=papaia-studio-backup")


def _docker(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - fixed docker subcommands, test arguments
        ["docker", *args],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
    )


# --- where it is started ------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "name", "variable"),
    [
        (COMPOSE_DIR, "postgres", "POSTGRES_IMAGE"),
        (ADDON_DIR, "papaia-studio-postgres", "PAPAIA_STUDIO_POSTGRES_IMAGE"),
    ],
    ids=["compose", "addon"],
)
def test_compose_and_addon_run_it_as_70_and_keep_the_override(
    path: Any, name: str, variable: str
) -> None:
    service = load_yaml(path / "docker-compose.yml")["services"][name]
    assert service["user"] == "70:70"
    assert interpolate(service["image"], {}).startswith(f"{COMPOSE_IMAGE}:")
    other = "registry.example.com/postgres:16.16-alpine"
    assert interpolate(service["image"], {variable: other}) == other


def test_an_override_never_names_the_local_build() -> None:
    """Compose tags a build with the service's image, so the build has a service of its own."""
    services = load_yaml(COMPOSE_DIR / "docker-compose.yml")["services"]
    assert "build" not in services["postgres"]
    builder = services["postgres-image"]
    assert "POSTGRES_IMAGE" not in builder["image"]
    assert interpolate(builder["image"], {}) == interpolate(services["postgres"]["image"], {})
    condition = services["postgres"]["depends_on"]["postgres-image"]["condition"]
    assert condition == "service_completed_successfully"


def _backup_pod(*sets: str) -> dict[str, Any]:
    job = _by_kind(_manifests(*BACKUP, *sets), "CronJob")["backup"]
    pod: dict[str, Any] = job["spec"]["jobTemplate"]["spec"]["template"]["spec"]
    return pod


def test_the_backup_job_runs_the_image_as_70() -> None:
    pod = _backup_pod()
    version = load_yaml(HELM_DIR / "Chart.yaml")["appVersion"]
    assert pod["containers"][0]["image"] == f"{COMPOSE_IMAGE}:{version}"
    context = pod["securityContext"]
    assert (context["runAsUser"], context["runAsGroup"]) == (70, 70)
    # The dumps of earlier releases belong to 10001; the group keeps them writable.
    assert context["fsGroup"] == 10001
    assert context["runAsNonRoot"] is True


def test_the_backup_job_takes_a_mirror_or_another_image() -> None:
    mirrored = _backup_pod("global.imageRegistry=registry.example.com/studio")
    assert mirrored["containers"][0]["image"].startswith(
        "registry.example.com/studio/papaia-studio-postgres:"
    )
    own = _backup_pod("backup.image.repository=registry.example.com/pg", "backup.image.tag=17.1")
    assert own["containers"][0]["image"] == "registry.example.com/pg:17.1"
    refused = _render(*BACKUP, "backup.image.repository=registry.example.com/pg")
    assert refused.returncode != 0
    assert "backup.image.tag is required" in refused.stderr


# --- the Dockerfile -----------------------------------------------------------------


def test_the_base_is_the_official_alpine_image_of_postgresql_16() -> None:
    """Another C library sorts text differently and damages the indexes in use."""
    text = DOCKERFILE.read_text(encoding="utf-8")
    assert re.search(
        r"^ARG POSTGRES_IMAGE=postgres:16\.\d+-alpine@sha256:[0-9a-f]{64}$", text, re.MULTILINE
    )
    assert re.findall(r"^FROM (\S+)", text, re.MULTILINE) == ["${POSTGRES_IMAGE}"]


def test_the_package_step_pins_versions_and_leaves_no_dated_file() -> None:
    joined = DOCKERFILE.read_text(encoding="utf-8").replace("\\\n", " ")
    (step,) = [line for line in joined.splitlines() if line.startswith("RUN ")]
    packages = re.search(r"apk add --no-cache ([^&]+)&&", step)
    assert packages is not None
    assert all(re.fullmatch(r"[a-z0-9_-]+=\S+-r\d+", item) for item in packages.group(1).split())
    assert step.index("rm -f /var/log/apk.log") > step.index("apk add")
    assert step.index("/etc/shadow") > step.index("apk add")


# --- the built image ----------------------------------------------------------------


def test_it_sorts_text_like_the_images_before(postgres_image: str) -> None:
    result = _docker("run", "--rm", "--entrypoint", "apk", postgres_image, "list", "--installed")
    assert result.returncode == 0, result.stderr
    installed = {line.split(" ", 1)[0] for line in result.stdout.splitlines()}
    assert {f"{name}-{version}" for name, version in SORTING.items()} <= installed


def test_it_refuses_to_start_as_root(postgres_image: str) -> None:
    result = _docker("run", "--rm", "--user", "0:0", "-e", "POSTGRES_PASSWORD=pw", postgres_image)
    assert result.returncode == 1
    assert "refusing to start as root" in result.stderr
    assert "70:70" in result.stderr


def test_a_fresh_start_runs_the_init_scripts(postgres_image: str) -> None:
    """Hardened as in Compose: read-only root, no capability, the shipped initdb.d."""
    name = f"papaia-studio-postgres-test-{uuid.uuid4().hex[:8]}"
    started = _docker(
        "run", "-d", "--name", name, "--read-only", "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges", "--network", "none",
        "--tmpfs", "/tmp:mode=1777",  # noqa: S108 - a tmpfs of the container
        "--tmpfs", "/var/run/postgresql:mode=1777",
        "-v", f"{ADDON_DIR}/postgres/initdb:/docker-entrypoint-initdb.d:ro",
        "-e", "POSTGRES_USER=papaia_studio", "-e", "POSTGRES_DB=papaia_studio",
        "-e", "POSTGRES_PASSWORD=pw", "-e", "PGDATA=/var/lib/postgresql/data/pgdata",
        "-e", "PAPAIA_STUDIO_CONTROL_PLANE_DB_PASSWORD=c0de",
        "-e", "PAPAIA_STUDIO_GATEWAY_DB_PASSWORD=c0de", postgres_image,
    )  # fmt: skip
    try:
        assert started.returncode == 0, started.stderr
        # The server of the init phase listens on the socket only; wait for TCP.
        ready = ("exec", name, "pg_isready", "-h", "127.0.0.1", "-U", "papaia_studio")
        deadline = time.monotonic() + 60
        while _docker(*ready).returncode != 0:
            assert time.monotonic() < deadline, _docker("logs", name).stderr
            time.sleep(0.5)
        roles = _docker(
            "exec", name, "psql", "-U", "papaia_studio", "-Atc",
            "SELECT rolname FROM pg_roles WHERE rolname ~ '^papaia_studio_' ORDER BY 1",
        )  # fmt: skip
        assert roles.stdout.split() == ["papaia_studio_control_plane", "papaia_studio_gateway"]
        owner = _docker("exec", name, "stat", "-c", "%u:%g", "/proc/1")
        assert owner.stdout.strip() == "70:70"
    finally:
        _docker("rm", "-f", "-v", name)
