"""Server URL handling, private file writes and the credential store."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path
from typing import Any

import pytest

from papaia_studio_cli.config import (
    Settings,
    atomic_write_private,
    config_dir,
    normalize_server_url,
    resolve_server,
)
from papaia_studio_cli.credentials import CredentialStore, StoredToken
from papaia_studio_cli.errors import CliError


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("https://tools.example.com/", "https://tools.example.com"),
        ("  https://tools.example.com/base/?x=1#y ", "https://tools.example.com/base"),
        ("http://localhost:8080", "http://localhost:8080"),
        ("http://127.0.0.1:9000/", "http://127.0.0.1:9000"),
        ("http://[::1]:9000", "http://[::1]:9000"),
        ("http://app.localhost", "http://app.localhost"),
    ],
)
def test_normalize_accepts_https_and_loopback_http(raw: str, expected: str) -> None:
    assert normalize_server_url(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "http://tools.example.com",
        "ftp://tools.example.com",
        "tools.example.com",
        "https://user:secret@tools.example.com",
        "http://10.0.0.1",
    ],
)
def test_normalize_rejects_insecure_or_malformed(raw: str) -> None:
    with pytest.raises(CliError):
        normalize_server_url(raw)


def test_resolve_order_option_env_settings(
    isolated_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(CliError, match="No papaia Studio server"):
        resolve_server(None)
    Settings(server="https://saved.example.com").save()
    assert resolve_server(None) == "https://saved.example.com"
    monkeypatch.setenv("PAPAIA_STUDIO_SERVER", "https://env.example.com")
    assert resolve_server(None) == "https://env.example.com"
    assert resolve_server("https://opt.example.com") == "https://opt.example.com"


def test_settings_tolerate_garbage(isolated_env: Path) -> None:
    isolated_env.mkdir(parents=True)
    (isolated_env / "config.json").write_text("[1, 2]", encoding="utf-8")
    assert Settings.load().server is None
    (isolated_env / "config.json").write_text("not json", encoding="utf-8")
    assert Settings.load().server is None


def test_config_dir_defaults(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("PAPAIA_STUDIO_CONFIG_DIR")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert config_dir() == tmp_path / "papaia-studio"
    monkeypatch.delenv("XDG_CONFIG_HOME")
    assert config_dir() == Path.home() / ".config" / "papaia-studio"


def test_atomic_write_private_is_owner_only(tmp_path: Path) -> None:
    target = tmp_path / "deep" / "file.json"
    atomic_write_private(target, "{}")
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    assert stat.S_IMODE(target.parent.stat().st_mode) == 0o700
    assert not list(target.parent.glob(".*.tmp"))


def test_atomic_write_cleans_up_on_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_: Any) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError, match="disk full"):
        atomic_write_private(tmp_path / "x.json", "{}")
    assert not list(tmp_path.glob(".*"))


# -- credential store --------------------------------------------------
def test_token_roundtrip_and_expiry() -> None:
    token = StoredToken("abc", expires_at=1000.0, refresh_token="r")
    assert StoredToken.from_mapping(json.loads(token.to_json())) == token
    assert token.is_expired(980.0)
    assert not token.is_expired(900.0)
    assert not StoredToken("abc").is_expired(10**12)


@pytest.mark.parametrize(
    "data",
    [
        None,
        [],
        {},
        {"access_token": ""},
        {"access_token": "x", "expires_at": "soon"},
        {"access_token": "x", "refresh_token": 5},
    ],
)
def test_malformed_tokens_are_ignored(data: Any) -> None:
    assert StoredToken.from_mapping(data) is None


def test_store_prefers_keyring(fake_keyring: Any, isolated_env: Path, server: str) -> None:
    store = CredentialStore(backend=fake_keyring)
    assert store.save(server, StoredToken("tok")) == "keyring"
    assert store.load(server) == StoredToken("tok")
    assert not store.file_path.exists()
    store.delete(server)
    assert store.load(server) is None
    store.delete(server)  # idempotent


def test_store_falls_back_to_private_file(
    broken_keyring: Any, isolated_env: Path, server: str
) -> None:
    store = CredentialStore(backend=broken_keyring)
    location = store.save(server, StoredToken("tok", 5.0))
    assert location == str(store.file_path)
    assert stat.S_IMODE(store.file_path.stat().st_mode) == 0o600
    assert store.load(server) == StoredToken("tok", 5.0)
    store.save("https://other.example.com", StoredToken("other"))
    store.delete(server)
    assert store.load(server) is None
    assert store.load("https://other.example.com") == StoredToken("other")
    store.delete("https://other.example.com")
    assert not store.file_path.exists()


def test_keyring_save_removes_stale_file_copy(
    fake_keyring: Any, broken_keyring: Any, server: str
) -> None:
    CredentialStore(backend=broken_keyring).save(server, StoredToken("old"))
    store = CredentialStore(backend=fake_keyring)
    store.save(server, StoredToken("new"))
    assert not store.file_path.exists()
    assert store.load(server) == StoredToken("new")


def test_world_readable_file_is_not_trusted(broken_keyring: Any, server: str) -> None:
    store = CredentialStore(backend=broken_keyring)
    store.save(server, StoredToken("tok"))
    os.chmod(store.file_path, 0o644)
    assert store.load(server) is None


def test_corrupt_keyring_entry_is_no_token(fake_keyring: Any, server: str) -> None:
    fake_keyring.data[("papaia-studio", server)] = "{not json"
    assert CredentialStore(backend=fake_keyring).load(server) is None


def test_corrupt_file_is_no_token(broken_keyring: Any, server: str) -> None:
    store = CredentialStore(backend=broken_keyring)
    atomic_write_private(store.file_path, "garbage")
    assert store.load(server) is None
    atomic_write_private(store.file_path, "[]")
    assert store.load(server) is None


def test_environment_token_overrides(fake_keyring: Any, server: str) -> None:
    store = CredentialStore(backend=fake_keyring, environ={"PAPAIA_STUDIO_TOKEN": "ci"}.get)
    assert store.load(server) == StoredToken("ci")
