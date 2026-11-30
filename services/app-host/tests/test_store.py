"""Filesystem store: regular files only, size limits, no symlinks."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from papaia_studio_app_host.store import FilesystemBundleStore


def test_reads_regular_file(tmp_path: Path) -> None:
    (tmp_path / "t" / "d").mkdir(parents=True)
    (tmp_path / "t" / "d" / "a.js").write_bytes(b"x")
    store = FilesystemBundleStore(tmp_path, max_file_bytes=10)
    found = store.read(("t", "d", "a.js"))
    assert found is not None
    assert found.content == b"x"
    assert store.readable()
    assert store.root == tmp_path.resolve()


def test_size_limit(tmp_path: Path) -> None:
    (tmp_path / "big.js").write_bytes(b"x" * 11)
    (tmp_path / "ok.js").write_bytes(b"x" * 10)
    store = FilesystemBundleStore(tmp_path, max_file_bytes=10)
    assert store.read(("big.js",)) is None
    assert store.read(("ok.js",)) is not None


@pytest.mark.parametrize("components", [(), ("",), (".",), ("..",), ("a/b",), ("t", "..")])
def test_rejects_unsafe_components(tmp_path: Path, components: tuple[str, ...]) -> None:
    store = FilesystemBundleStore(tmp_path, max_file_bytes=10)
    assert store.read(components) is None


def test_symlinked_root_is_allowed_but_inner_links_are_not(tmp_path: Path) -> None:
    real = tmp_path / "real"
    (real / "t").mkdir(parents=True)
    (real / "t" / "a.js").write_bytes(b"x")
    os.symlink(real, tmp_path / "root")
    os.symlink(real / "t" / "a.js", real / "t" / "b.js")
    store = FilesystemBundleStore(tmp_path / "root", max_file_bytes=10)
    assert store.read(("t", "a.js")) is not None
    assert store.read(("t", "b.js")) is None


def test_fifo_is_not_served(tmp_path: Path) -> None:
    os.mkfifo(tmp_path / "pipe.js")
    store = FilesystemBundleStore(tmp_path, max_file_bytes=10)
    assert store.read(("pipe.js",)) is None


def test_missing_root(tmp_path: Path) -> None:
    store = FilesystemBundleStore(tmp_path / "nope", max_file_bytes=10)
    assert not store.readable()
    assert store.read(("a.js",)) is None


def test_invalid_limit(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="positive"):
        FilesystemBundleStore(tmp_path, max_file_bytes=0)
