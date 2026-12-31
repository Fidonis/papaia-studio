"""``templates/scripts/app_catalog_publish.py``: a vendor's release, end to end (ADR-0119)."""

from __future__ import annotations

import importlib.util
import json
import stat
from pathlib import Path
from types import ModuleType

import pytest

from papaia_studio_core.app_catalog import CATALOG_FORMAT
from papaia_studio_core.app_catalog.signing import read_catalog_file

SCRIPT = Path(__file__).resolve().parents[3] / "templates" / "scripts" / "app_catalog_publish.py"


@pytest.fixture(scope="module")
def script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("app_catalog_publish", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _catalog(directory: Path) -> None:
    (directory / "bundles").mkdir(parents=True)
    (directory / "bundles" / "visitor-1.0.0.zip").write_bytes(b"PK bundle")
    index = {
        "format": CATALOG_FORMAT,
        "id": "acme-apps",
        "name": "Acme Apps",
        "publisher": "Acme GmbH",
        "apps": [
            {
                "id": "visitor",
                "name": "Visitors",
                "summary": "Register visitors.",
                "vendor": "Acme GmbH",
                "version": "1.0.0",
                "bundle": "bundles/visitor-1.0.0.zip",
                "sha256": "0" * 64,
                "size": 1,
            }
        ],
    }
    (directory / "index.json").write_text(json.dumps(index), encoding="utf-8")


def test_keygen_index_sign_verify_pack(
    script: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    key = tmp_path / "keys" / "catalog.pem"
    assert script.main(["keygen", "--private-key", str(key)]) == 0
    assert stat.S_IMODE(key.stat().st_mode) == 0o600
    public = next(
        line.split()[-1] for line in capsys.readouterr().out.splitlines() if "public key" in line
    )
    assert script.main(["keygen", "--private-key", str(key)]) == 1  # never overwritten silently

    catalog = tmp_path / "catalog"
    _catalog(catalog)
    assert script.main(["index", str(catalog), "--bump-serial"]) == 0
    assert json.loads((catalog / "index.json").read_text())["serial"] == 1
    assert script.main(["verify", str(catalog), "--public-key", public]) == 1  # not signed yet
    assert script.main(["sign", str(catalog), "--private-key", str(key)]) == 0
    assert script.main(["verify", str(catalog), "--public-key", public]) == 0

    out = tmp_path / "acme-apps.zip"
    assert script.main(["pack", str(catalog), "--out", str(out)]) == 0
    packed = read_catalog_file(out.read_bytes())
    assert set(packed.bundles) == {"bundles/visitor-1.0.0.zip"}

    (catalog / "bundles" / "visitor-1.0.0.zip").write_bytes(b"PK changed")
    assert script.main(["verify", str(catalog), "--public-key", public]) == 1
