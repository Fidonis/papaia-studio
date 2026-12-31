"""Which runtime an app carries, and bringing the current one in (ADR-0119)."""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from importlib import resources

import pytest

from papaia_studio_core import block_runtime as module
from papaia_studio_core.app_catalog import builtin_bundle, builtin_index
from papaia_studio_core.block_runtime import (
    BLOCKS_PREFIX,
    SDK_PREFIX,
    UNRELEASED,
    Build,
    RuntimeStatus,
    RuntimeUpgradeError,
    build_id,
    changes_since,
    current_build,
    current_files,
    known_builds,
    runtime_state,
    upgrade,
)

BLOCKS_JS = f"{BLOCKS_PREFIX}blocks.js"
OLD_BLOCKS = b"export const bootBlockApp = () => 'old';\n"
STALE = f"{BLOCKS_PREFIX}legacy.js"
STALE_CODE = b"export const legacy = 1;\n"


def _sha(content: bytes) -> str:
    return hashlib.sha384(content).hexdigest()


def _catalog_app() -> dict[str, bytes]:
    entry = builtin_index().apps[0]
    with zipfile.ZipFile(io.BytesIO(builtin_bundle(entry))) as archive:
        return {i.filename: archive.read(i) for i in archive.infolist() if not i.is_dir()}


@pytest.fixture
def earlier(monkeypatch: pytest.MonkeyPatch) -> Build:
    """An earlier vetted build: another blocks.js and a file the current runtime dropped."""
    versions, superseded, changes = module._record()  # noqa: SLF001 - the record under test
    files = {**current_build().files, BLOCKS_JS: _sha(OLD_BLOCKS), STALE: _sha(STALE_CODE)}
    build = Build("0.2.0", files)
    monkeypatch.setattr(module, "_record", lambda: (versions, (*superseded, build), changes))
    return build


def _outdated() -> dict[str, bytes]:
    return {**_catalog_app(), BLOCKS_JS: OLD_BLOCKS, STALE: STALE_CODE}


def test_the_built_in_catalog_carries_the_current_runtime() -> None:
    files = current_files()
    code = {p: _sha(c) for p, c in files.items() if p.endswith(".js") and "papaia-studio-" in p}
    assert code == dict(current_build().files)
    assert f"{BLOCKS_PREFIX}VERSION" in files
    assert f"{BLOCKS_PREFIX}blocks.css" in files
    assert any(p.startswith("vendor/preact@") for p in files)
    assert files[f"{BLOCKS_PREFIX}VERSION"].decode().strip() == current_build().version


def test_the_history_names_only_builds_the_record_replaced() -> None:
    record = json.loads(
        resources.files("papaia_studio_core.vetted").joinpath("block-runtime.json").read_text()
    )
    current = {build_id(files) for files in record.values()}
    ids = [b.id for b in known_builds()]
    assert len(ids) == len(set(ids)), "a build is listed twice"
    assert ids[-1] == current_build().id
    assert not current & set(ids[: -len(record)])
    # The runtime before the file column fix (0.4.0 live test) is known as outdated.
    assert len(ids) > len(record)


def test_a_catalog_app_has_the_current_runtime() -> None:
    state = runtime_state(_catalog_app())
    assert state.status is RuntimeStatus.CURRENT
    assert state.build == current_build().id
    assert not state.upgradable
    with pytest.raises(RuntimeUpgradeError) as caught:
        upgrade(_catalog_app())
    assert caught.value.code == "block_runtime_current"


def test_an_app_without_the_platform_packages_has_none() -> None:
    files = {"index.html": b"<!doctype html>", "app.js": b"console.log(1)"}
    assert runtime_state(files).status is RuntimeStatus.NONE
    with pytest.raises(RuntimeUpgradeError) as caught:
        upgrade(files)
    assert caught.value.code == "block_runtime_none"


def test_an_earlier_vetted_build_is_outdated_and_upgraded(earlier: Build) -> None:
    files = {**_outdated(), "app.screens.json": b'{"version": 1}', "notes.txt": b"mine"}
    state = runtime_state(files)
    assert state.status is RuntimeStatus.OUTDATED
    assert state.upgradable
    assert state.build == earlier.id
    assert state.version == "0.2.0"
    assert state.current_build == current_build().id
    assert BLOCKS_JS in state.changed and STALE in state.changed

    upgraded = upgrade(files)
    assert runtime_state(upgraded).status is RuntimeStatus.CURRENT
    assert STALE not in upgraded, "a file the current runtime dropped is removed"
    # The app's own files stay byte for byte.
    for path in ("app.screens.json", "notes.txt", "papaia-studio.yaml", "index.html", "app.js"):
        assert upgraded[path] == files[path]


def test_code_changed_by_hand_is_not_replaced(earlier: Build) -> None:
    files = {**_outdated(), BLOCKS_JS: b"export const mine = 1;\n"}
    state = runtime_state(files)
    assert state.status is RuntimeStatus.UNKNOWN
    with pytest.raises(RuntimeUpgradeError) as caught:
        upgrade(files)
    assert caught.value.code == "block_runtime_unknown"


def test_an_app_with_the_sdk_alone_gets_no_block_runtime(monkeypatch: pytest.MonkeyPatch) -> None:
    versions, superseded, changes = module._record()  # noqa: SLF001 - the record under test
    old_sdk = b"export const studio = 'old';\n"
    index = f"{SDK_PREFIX}index.js"
    build = Build("0.2.0", {**current_build().files, index: _sha(old_sdk)})
    monkeypatch.setattr(module, "_record", lambda: (versions, (*superseded, build), changes))
    sdk = {p: c for p, c in current_files().items() if p.startswith(SDK_PREFIX)}
    files = {**sdk, index: old_sdk, "index.html": b"<!doctype html>"}
    assert runtime_state(files).status is RuntimeStatus.OUTDATED
    upgraded = upgrade(files)
    assert upgraded[index] == current_files()[index]
    assert not any(p.startswith(BLOCKS_PREFIX) or "@" in p for p in upgraded)


def test_changes_since_an_earlier_version() -> None:
    newest = changes_since(current_build().version)
    assert [name for name, _ in newest] == [UNRELEASED]
    older = [name for name, _ in changes_since("0.0.1")]
    assert older[0] == UNRELEASED and current_build().version in older
    assert sum(len(lines) for _, lines in changes_since("0.0.1")) <= 40


def test_build_id_ignores_order() -> None:
    assert build_id({"a": "1", "b": "2"}) == build_id({"b": "2", "a": "1"})
    assert build_id({"a": "1"}) != build_id({"a": "2"})
