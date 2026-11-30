"""The vendored contract package is the one kit.lock and uv.lock name (PLT-40-A4, PLT-83).

kit.lock names the version, the tagged commit and the sha256 of the release
wheel under vendor/papaia-kit/<version>/. vendor/papaia-kit/js/kit-js.lock
names the npm package of the same release (the console's ``@papaia/kit`` and
the browser tools of the design check). Version, folders, uv.lock, the pins of
the members and the console's package lock agree, and no older kit is left.

The vendored files are those of the kit's first public release 0.1.0 (MIT) in
its final form: the kit's reproducible release build of the release commit,
copied unchanged. RELEASE holds the values of its release build record;
kit.lock and kit-js.lock must name the same commit, build time and digests.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import tarfile
import tomllib
import zipfile
from importlib.metadata import version as installed_version
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
VENDOR = REPO / "vendor" / "papaia-kit"
JS_LOCK = VENDOR / "js" / "kit-js.lock"

# The first public kit release: the design layer (cards, tiles, lists, states),
# the design gate (pk-conform --design) and the brand link named by its visible
# text, under the MIT license.
KIT_VERSION = "0.1.0"
WHEEL = f"vendor/papaia-kit/{KIT_VERSION}/papaia_kit-{KIT_VERSION}-py3-none-any.whl"
TARBALL = f"vendor/papaia-kit/js/papaia-kit-{KIT_VERSION}.tgz"

# The release build record of the kit release v0.1.0 (the GitHub release of the
# tag v0.1.0): release commit, SOURCE_DATE_EPOCH of the build (the commit time)
# and the sha256 of the wheel and the npm package, as its SHA256SUMS and its
# kit.lock name them.
RELEASE = {
    "commit": "b0d9d819b7eef89ad3efd3c9916d604c776663dc",
    "source_date_epoch": 1795884962,
    WHEEL: "e95ed57af96e1514b4cc3e5f773aa5b0ffb00478c741c2237833a1b55689a7e2",
    TARBALL: "a2e2f11b3b85412f4b6dd84804e742d6e3676d6364c04439622da3b1011847ad",
}


def _toml(path: Path) -> dict[str, Any]:
    return tomllib.loads(path.read_text(encoding="utf-8"))


def _kit_lock() -> dict[str, Any]:
    return _toml(REPO / "kit.lock")


def _sha256(path: str) -> str:
    return hashlib.sha256((REPO / path).read_bytes()).hexdigest()


def test_kit_lock_names_the_release_and_its_commit() -> None:
    kit = _kit_lock()
    assert set(kit) == {"version", "commit", "source_date_epoch", "files"}
    assert kit["version"] == KIT_VERSION
    assert re.fullmatch(r"[0-9a-f]{40}", kit["commit"])
    assert isinstance(kit["source_date_epoch"], int) and kit["source_date_epoch"] > 0
    assert [entry["path"] for entry in kit["files"]] == [WHEEL]


def test_the_locks_name_the_release_record_of_the_kit() -> None:
    kit = _kit_lock()
    js = _toml(JS_LOCK)
    assert kit["commit"] == RELEASE["commit"]
    assert kit["source_date_epoch"] == RELEASE["source_date_epoch"]
    assert js["commit"] == RELEASE["commit"]
    for entry in (*kit["files"], *js["files"]):
        assert entry["sha256"] == RELEASE[entry["path"]], entry["name"]
        assert _sha256(entry["path"]) == RELEASE[entry["path"]], entry["name"]


def test_the_vendored_kit_is_mit_without_a_notice() -> None:
    with zipfile.ZipFile(REPO / WHEEL) as wheel:
        names = wheel.namelist()
        metadata = wheel.read(f"papaia_kit-{KIT_VERSION}.dist-info/METADATA").decode("utf-8")
    assert "License-Expression: MIT" in metadata.splitlines()
    assert f"papaia_kit-{KIT_VERSION}.dist-info/licenses/LICENSE" in names
    # The kit's own NOTICE is gone; third-party notices inside the package stay.
    dist_info = f"papaia_kit-{KIT_VERSION}.dist-info/"
    assert not [n for n in names if n.startswith(dist_info) and "NOTICE" in n.upper()]
    with tarfile.open(REPO / TARBALL, "r:gz") as package:
        members = package.getnames()
        package_json = package.extractfile("package/package.json")
        assert package_json is not None
        assert json.loads(package_json.read())["license"] == "MIT"
    assert "package/LICENSE" in members
    assert not [n for n in members if n.count("/") == 1 and "NOTICE" in n.upper()]


def test_kit_js_lock_names_the_npm_package_of_the_same_release() -> None:
    kit = _kit_lock()
    js = _toml(JS_LOCK)
    assert set(js) == {"version", "commit", "files"}
    assert js["version"] == kit["version"]
    assert js["commit"] == kit["commit"]
    assert [entry["path"] for entry in js["files"]] == [TARBALL]


def test_every_vendored_file_matches_its_lock() -> None:
    for lock in (_kit_lock(), _toml(JS_LOCK)):
        for entry in lock["files"]:
            assert set(entry) == {"name", "path", "sha256"}
            assert entry["path"].endswith("/" + entry["name"])
            assert _sha256(entry["path"]) == entry["sha256"], entry["name"]


def test_only_the_locked_version_is_vendored() -> None:
    locked = [e["path"] for lock in (_kit_lock(), _toml(JS_LOCK)) for e in lock["files"]]
    vendored = sorted(p.relative_to(REPO).as_posix() for p in VENDOR.rglob("*") if p.is_file())
    assert vendored == sorted([*locked, JS_LOCK.relative_to(REPO).as_posix()])
    assert sorted(p.name for p in VENDOR.iterdir() if p.is_dir()) == sorted([KIT_VERSION, "js"])


def test_uv_lock_and_the_pins_bind_the_locked_wheel() -> None:
    kit = _kit_lock()
    (wheel,) = kit["files"]
    (package,) = [p for p in _toml(REPO / "uv.lock")["package"] if p["name"] == "papaia-kit"]
    assert package["version"] == kit["version"]
    assert package["source"] == {"path": wheel["path"]}
    assert [w["hash"] for w in package["wheels"]] == [f"sha256:{wheel['sha256']}"]

    pyproject = _toml(REPO / "pyproject.toml")
    assert pyproject["tool"]["uv"]["sources"]["papaia-kit"] == {"path": wheel["path"]}
    pins = [d for d in pyproject["dependency-groups"]["dev"] if d.startswith("papaia-kit")]
    for member in pyproject["tool"]["uv"]["workspace"]["members"]:
        project = _toml(REPO / member / "pyproject.toml")["project"]
        pins += [d for d in project["dependencies"] if d.startswith("papaia-kit")]
    assert pins, "no member pins the contract package"
    assert set(pins) == {f"papaia-kit=={kit['version']}"}


def test_the_installed_wheel_is_the_locked_version() -> None:
    assert installed_version("papaia-kit") == KIT_VERSION


def test_the_console_binds_the_vendored_npm_package() -> None:
    console = json.loads((REPO / "apps/console/package.json").read_text(encoding="utf-8"))
    assert console["dependencies"]["@papaia/kit"] == f"file:../../{TARBALL}"

    lock = json.loads((REPO / "package-lock.json").read_text(encoding="utf-8"))
    entry = lock["packages"]["node_modules/@papaia/kit"]
    assert entry["version"] == KIT_VERSION
    assert entry["resolved"] == f"file:{TARBALL}"
    digest = base64.b64encode(hashlib.sha512((REPO / TARBALL).read_bytes()).digest()).decode()
    assert entry["integrity"] == f"sha512-{digest}"


def test_no_dependency_override_for_the_contract_package() -> None:
    # The kit has no cryptography cap; the services resolve their own
    # dependencies without an override.
    assert "override-dependencies" not in _toml(REPO / "pyproject.toml")["tool"]["uv"]
