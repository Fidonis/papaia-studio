"""The ClamAV overlay keeps clamd unreachable from outside and above the file size (ADR-0117).

clamd speaks plain TCP. The control for that link is the network: clamd has no
published port and shares an internal network with the gateway only. Its stream
limits must not be below the gateway's largest file, or a file above them would
be refused although the gateway allowed it.
"""

from __future__ import annotations

import json
import re
from typing import Any

from deploy_helpers import COMPOSE_DIR, HELM_DIR, load_yaml

from papaia_studio_gateway.file_safety import MAX_FILE_BYTES

OVERLAY = COMPOSE_DIR / "docker-compose.clamav.yml"
_SIZE = re.compile(r"^(?P<number>\d+)(?P<unit>[KMG]?)$")


def _bytes(value: str) -> int:
    match = _SIZE.fullmatch(value.strip())
    assert match is not None, value
    return int(match["number"]) * {"": 1, "K": 1024, "M": 1024**2, "G": 1024**3}[match["unit"]]


def _overlay() -> dict[str, Any]:
    compose: dict[str, Any] = load_yaml(OVERLAY)
    return compose


def test_clamd_has_no_published_port_and_an_internal_network_only() -> None:
    compose = _overlay()
    clamav = compose["services"]["clamav"]
    assert "ports" not in clamav and "expose" not in clamav
    assert compose["networks"]["scanner"] == {"internal": True}
    members = {
        name for name, service in compose["services"].items() if "scanner" in service["networks"]
    }
    assert members == {"gateway", "clamav"}
    # freshclam's way out is a separate network the gateway is not part of.
    assert set(clamav["networks"]) == {"scanner", "scanner-updates"}
    assert "scanner-updates" not in compose["services"]["gateway"]["networks"]


def test_clamd_limits_cover_the_largest_file_and_never_answer_ok_above_them() -> None:
    environment = _overlay()["services"]["clamav"]["environment"]
    for setting in ("StreamMaxLength", "MaxFileSize", "MaxScanSize"):
        assert _bytes(environment[f"CLAMD_CONF_{setting}"]) >= MAX_FILE_BYTES, setting
    assert environment["CLAMD_CONF_AlertExceedsMax"] == "yes"


def test_the_chart_caps_the_file_size_at_the_gateway_limit() -> None:
    schema: dict[str, Any] = json.loads(
        (HELM_DIR / "values.schema.json").read_text(encoding="utf-8")
    )
    files = schema["properties"]["files"]["properties"]
    assert files["maxBytes"]["maximum"] == MAX_FILE_BYTES
    pattern = re.compile(files["clamavUrl"]["pattern"])
    for address in ("clamav:3310", "tcp://clamav:3310", "tls://clamd-proxy:3311", ""):
        assert pattern.fullmatch(address), address
    assert not pattern.fullmatch("http://clamav:3310")
