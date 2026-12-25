"""Every effect the gateway holds back has its dialog in the shell (ADR-0104)."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BRIDGE = ROOT / "packages" / "sdk" / "src" / "bridge" / "bridge.ts"
RPC = ROOT / "services" / "gateway" / "src" / "papaia_studio_gateway" / "rpc.py"


def _names(text: str) -> set[str]:
    return set(re.findall(r'"([a-z]+\.[a-z]+)"', text))


def test_the_bridge_confirms_every_effect_of_the_gateway() -> None:
    bridge = re.search(
        r"const EFFECT_METHODS[^=]*= new Set<GatewayMethod>\(\[(.*?)\]\)", BRIDGE.read_text(), re.S
    )
    gateway = re.search(r"EFFECT_METHODS: Final = frozenset\(\s*\{(.*?)\}", RPC.read_text(), re.S)
    assert bridge is not None
    assert gateway is not None
    assert _names(bridge[1]) == _names(gateway[1])
