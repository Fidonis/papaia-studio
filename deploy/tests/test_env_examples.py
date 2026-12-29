"""Every variable Compose substitutes is documented in the matching .env.example."""

from __future__ import annotations

import base64
import re
from pathlib import Path

import pytest
from deploy_helpers import ADDON_DIR, COMPOSE_DIR, load_yaml
from pydantic import SecretStr

from papaia_studio_control_plane.settings import decode_key as control_plane_key
from papaia_studio_gateway.config import _decode_key as gateway_key

VARIABLE = re.compile(r"\$\{(?P<var>[A-Za-z_][A-Za-z0-9_]*)")
ENV_KEY = re.compile(r"^#?\s*(?P<var>[A-Z][A-Z0-9_]*)=", re.MULTILINE)
# Handed to every add-on by the papAIa core .env (papaia-addons contract).
# Read from the core's root .env, which papaia-ctl passes to the add-on's compose
# call before the add-on's own .env. Never in the add-on's .env.example: a value
# there would override the core's (INGRESS_APP_DOMAIN: the core's app domain;
# PAPAIA_WORKSPACE_DIR: the folder that holds its checkout).
CORE_PROVIDED = {
    "COMPOSE_PROJECT_NAME",
    "GID",
    "HOST_IP",
    "INGRESS_APP_DOMAIN",
    "PAPAIA_PROJECT",
    "PAPAIA_WORKSPACE_DIR",
    "UID",
}


def _substituted(compose: Path) -> set[str]:
    text = "\n".join(
        line
        for line in compose.read_text(encoding="utf-8").splitlines()
        if not line.lstrip().startswith("#")
    )
    # `$${VAR}` is an escaped literal for the container shell, not substituted.
    text = text.replace("$$", "")
    return {m.group("var") for m in VARIABLE.finditer(text)}


def _documented(env_example: Path) -> set[str]:
    return {m.group("var") for m in ENV_KEY.finditer(env_example.read_text(encoding="utf-8"))}


@pytest.mark.parametrize(
    ("directory", "exempt"),
    [(COMPOSE_DIR, set()), (ADDON_DIR, CORE_PROVIDED)],
    ids=["standalone", "papaia-addon"],
)
def test_every_substituted_variable_is_documented(directory: Path, exempt: set[str]) -> None:
    missing = (
        _substituted(directory / "docker-compose.yml")
        - _documented(directory / ".env.example")
        - exempt
    )
    assert not missing, f"undocumented variables: {sorted(missing)}"


def test_standalone_secrets_are_placeholders() -> None:
    """No real secret ships: every secret-shaped variable is CHANGE_ME or empty."""
    secretish = re.compile(r"(PASSWORD|SECRET|_KEY)$")
    for line in (COMPOSE_DIR / ".env.example").read_text(encoding="utf-8").splitlines():
        if line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        if secretish.search(key):
            assert value in {"CHANGE_ME", ""}, f"{key} must be a placeholder"


def test_addon_secrets_are_placeholders() -> None:
    """Add-on secrets are generated on install or supplied by the operator."""
    secretish = re.compile(r"(PASSWORD|SECRET|_KEY)$")
    for line in (ADDON_DIR / ".env.example").read_text(encoding="utf-8").splitlines():
        if line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        if secretish.search(key):
            assert value in {"CHANGE_ME", "GENERATE_SECRET", ""}, f"{key} must be a placeholder"


KEYS = {
    "SESSION_ENCRYPTION",
    "PSEUDONYM",
    "TRAIL_PSEUDONYM",
    "TRAIL_MAPPING",
    "ATTRIBUTE_SIGNING",
    "DATA_ENCRYPTION",
}


def test_the_install_generates_the_six_keys() -> None:
    """No key waits for the operator (ADR-0107); one of his own is still checked."""
    prompts = load_yaml(ADDON_DIR / "papaia-app.yaml")["env_prompts"]
    values = dict(
        line.split("=", 1)
        for line in (ADDON_DIR / ".env.example").read_text(encoding="utf-8").splitlines()
        if "=" in line and not line.startswith("#")
    )
    assert not [k for k, v in values.items() if v == "CHANGE_ME" and k.endswith(("_KEY", "SECRET"))]
    for name in KEYS:
        own, generated = f"PAPAIA_STUDIO_{name}_KEY", f"PAPAIA_STUDIO_{name}_COOKIE_SECRET"
        assert (values[own], values[generated]) == ("", "GENERATE_SECRET")
        assert prompts[own]["secret"] is prompts[generated]["secret"] is True
        pattern = re.compile(prompts[own]["pattern"])
        assert pattern.search("")
        assert pattern.search(base64.b64encode(bytes(32)).decode())
        # 24 bytes in hex, what papaia-ctl makes for every other name.
        assert not pattern.search("ab" * 24)


def test_both_services_read_a_generated_key() -> None:
    """papaia-ctl makes base64url for `*_COOKIE_SECRET` (core: docs/configuration.md)."""
    raw = bytes([0xFB, 0xFF] * 16)
    generated = base64.urlsafe_b64encode(raw).decode()
    standard = base64.b64encode(raw).decode()
    assert generated != standard
    for value in (generated, standard):
        assert gateway_key(value, name="session_encryption_key", length=32) == raw
        assert control_plane_key(SecretStr(value), "data_encryption_key") == raw
