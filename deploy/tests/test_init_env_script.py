"""``deploy/compose/scripts/init-env.sh``: secrets, and the options for a second stack.

The script runs in a copy of its folder layout, so a developer's own ``.env``
is neither read nor written.
"""

from __future__ import annotations

import base64
import shutil
import stat
import subprocess
from pathlib import Path

import pytest
from deploy_helpers import COMPOSE_DIR

SCRIPT = Path("scripts/init-env.sh")
PORTS = ("--https-port", "8443", "--http-port", "8088", "--keycloak-port", "8181")


@pytest.fixture
def stack(tmp_path: Path) -> Path:
    (tmp_path / "scripts").mkdir()
    shutil.copy(COMPOSE_DIR / SCRIPT, tmp_path / SCRIPT)
    shutil.copy(COMPOSE_DIR / ".env.example", tmp_path / ".env.example")
    return tmp_path


def _run(stack: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - the repository's script, fixed arguments
        ["/bin/bash", str(stack / SCRIPT), *args], capture_output=True, text=True, check=False
    )


def _values(path: Path) -> dict[str, str]:
    lines = [
        line
        for line in path.read_text(encoding="utf-8").splitlines()
        if "=" in line and not line.startswith("#")
    ]
    names = [line.split("=", 1)[0] for line in lines]
    assert len(names) == len(set(names)), "a variable is set twice"
    return dict(line.split("=", 1) for line in lines)


def test_without_options_only_the_secrets_change(stack: Path) -> None:
    result = _run(stack)
    assert result.returncode == 0, result.stderr
    example, written = _values(stack / ".env.example"), _values(stack / ".env")
    assert set(written) == set(example)
    for name, value in example.items():
        if value == "CHANGE_ME":
            assert written[name] not in {"", "CHANGE_ME"}, name
            if name.endswith("_KEY"):
                assert len(base64.b64decode(written[name], validate=True)) == 32, name  # noqa: PLR2004
        elif value:
            assert written[name] == value, name
    assert stat.S_IMODE((stack / ".env").stat().st_mode) == 0o600


def test_a_second_stack_gets_its_own_name_ports_and_urls(stack: Path) -> None:
    names = ("--project", "studio-two", "--image-registry", "studio-two")
    result = _run(stack, *names, *PORTS, "--mailpit-port", "8026")
    assert result.returncode == 0, result.stderr
    example, written = _values(stack / ".env.example"), _values(stack / ".env")
    assert written["COMPOSE_PROJECT_NAME"] == "studio-two"
    assert written["PAPAIA_STUDIO_IMAGE_REGISTRY"] == "studio-two"
    assert written["PAPAIA_STUDIO_HTTPS_PORT"] == "8443"
    assert written["PAPAIA_STUDIO_HTTP_PORT"] == "8088"
    assert written["KEYCLOAK_HTTP_PORT"] == "8181"
    assert written["MAILPIT_HTTP_PORT"] == "8026"
    for name in ("PAPAIA_STUDIO_PUBLIC_URL", "PAPAIA_STUDIO_USERCONTENT_URL"):
        assert written[name] == f"{example[name]}:8443", name
    assert written["PAPAIA_STUDIO_OIDC_ISSUER"] == example["PAPAIA_STUDIO_OIDC_ISSUER"].replace(
        ":8180/", ":8181/"
    )
    # Host names carry no port; the proxy matches on them.
    assert written["PAPAIA_STUDIO_SHELL_HOST"] == example["PAPAIA_STUDIO_SHELL_HOST"]


def test_the_default_port_is_never_written_into_an_origin(stack: Path) -> None:
    assert _run(stack, "--https-port", "443").returncode == 0
    example, written = _values(stack / ".env.example"), _values(stack / ".env")
    assert written["PAPAIA_STUDIO_PUBLIC_URL"] == example["PAPAIA_STUDIO_PUBLIC_URL"]


@pytest.mark.parametrize(
    "args",
    [
        ("--https-port", "0"),
        ("--https-port", "65536"),
        ("--https-port", "84a3"),
        ("--https-port",),
        ("--project", "Upper Case"),
        ("--image-registry", "Not An Image"),
        ("--unknown",),
    ],
)
def test_a_wrong_option_writes_nothing(stack: Path, args: tuple[str, ...]) -> None:
    result = _run(stack, *args)
    assert result.returncode == 2, result.stdout  # noqa: PLR2004
    assert not (stack / ".env").exists()


def test_an_existing_file_is_kept(stack: Path) -> None:
    (stack / ".env").write_text("KEEP=1\n", encoding="utf-8")
    assert _run(stack, *PORTS).returncode == 1
    assert (stack / ".env").read_text(encoding="utf-8") == "KEEP=1\n"
