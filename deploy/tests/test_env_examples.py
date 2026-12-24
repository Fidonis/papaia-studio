"""Every variable Compose substitutes is documented in the matching .env.example."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from deploy_helpers import ADDON_DIR, COMPOSE_DIR, load_yaml

VARIABLE = re.compile(r"\$\{(?P<var>[A-Za-z_][A-Za-z0-9_]*)")
ENV_KEY = re.compile(r"^#?\s*(?P<var>[A-Z][A-Z0-9_]*)=", re.MULTILINE)
# Handed to every add-on by the papAIa core .env (papaia-addons contract).
# Read from the core's root .env, which papaia-ctl passes to the add-on's compose
# call before the add-on's own .env. Never in the add-on's .env.example: a value
# there would override the core's (INGRESS_APP_DOMAIN: the core's app domain).
CORE_PROVIDED = {
    "COMPOSE_PROJECT_NAME",
    "GID",
    "HOST_IP",
    "INGRESS_APP_DOMAIN",
    "PAPAIA_PROJECT",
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


def test_every_key_the_operator_supplies_has_a_checked_prompt() -> None:
    """A CHANGE_ME key is asked at install with a pattern, so a wrong value is
    refused there and not first by the service that reads it."""
    manifest = load_yaml(ADDON_DIR / "papaia-app.yaml")
    prompts = manifest.get("env_prompts") or {}
    for line in (ADDON_DIR / ".env.example").read_text(encoding="utf-8").splitlines():
        if line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        if value == "CHANGE_ME" and key.endswith("_KEY"):
            assert prompts.get(key, {}).get("pattern"), f"{key} has no prompt with a pattern"
