"""Backup declaration and erasure journal of the add-on (STU-37, PLT-66; sicherheit §4.9).

The core reads `volumes[]` (contract generation 13) when it writes a backup and
runs the reserved action `erasure-replay` (generation 14) after a restore,
before any Studio service starts. These checks keep the manifest equal to the
Compose file: every volume is declared once, the local copy of the journal
and the copy of the installation key stay out of every backup, and the
journal follows the core's contract (ADR-0087): the Compose file mounts
nothing of the backup target, the core binds `papaia-studio.jsonl` into the
writer services, and the control plane, which writes every line and runs the
restore action, is one of them and runs as the owner of that file.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest
from deploy_helpers import ADDON_DIR, iter_services, load_yaml

MANIFEST = ADDON_DIR / "papaia-app.yaml"
COMPOSE = ADDON_DIR / "docker-compose.yml"
ENV_EXAMPLE = ADDON_DIR / ".env.example"

LOCAL_COPY = "papaia-erasure"
KEY_COPY = "papaia-studio-erasure-key"
TARGET = "/var/lib/papaia-backup/erasure-journal"
ACTION_SERVICE = "papaia-studio-control-plane"
KEY_SERVICE = "papaia-studio-erasure-key"
OWNER_USER = "${UID:-1000}:${GID:-1000}"
JOURNAL_ENV = {
    "PAPAIA_STUDIO_CP_ERASURE_KEY_FILE": "/run/papaia-studio/erasure/erasure-hmac",
    "PAPAIA_STUDIO_CP_ERASURE_TARGET_DIR": TARGET,
    "PAPAIA_STUDIO_CP_ERASURE_LOCAL_DIR": "/var/lib/papaia-studio/erasure",
}


@pytest.fixture(scope="module")
def manifest() -> dict[str, Any]:
    data: dict[str, Any] = load_yaml(MANIFEST)
    return data


@pytest.fixture(scope="module")
def compose() -> dict[str, Any]:
    data: dict[str, Any] = load_yaml(COMPOSE)
    return data


def _mounts(service: dict[str, Any]) -> list[dict[str, Any]]:
    """Volume entries in long form (short `source:target[:mode]` strings expanded)."""
    mounts = []
    for entry in service.get("volumes", []):
        if isinstance(entry, str):
            source, target, *mode = entry.split(":")
            mounts.append({"source": source, "target": target, "read_only": mode == ["ro"]})
        else:
            mounts.append(entry)
    return mounts


def _uses(service: dict[str, Any], source: str) -> bool:
    return any(m.get("source") == source for m in _mounts(service))


def test_manifest_requires_a_generation_with_the_restore_action(manifest: dict[str, Any]) -> None:
    """`volumes` (13) and the reserved restore action (14) must not be ignored by a core;
    generation 24, which the add-on requires, includes both."""
    assert manifest["requires"]["addon_api"] == [24]


def test_every_volume_is_declared_once_with_a_decision(
    manifest: dict[str, Any], compose: dict[str, Any]
) -> None:
    declared = manifest["volumes"]
    names = [entry["name"] for entry in declared]
    assert len(names) == len(set(names))
    assert set(names) == set(compose["volumes"])
    for entry in declared:
        assert set(entry) <= {"name", "backup", "reason"}, entry
        assert entry["backup"] in {"include", "exclude"}, entry
        assert isinstance(entry.get("reason"), str), entry
        assert 0 < len(entry["reason"]) <= 200, entry


def test_data_bundles_history_and_keys_go_into_the_backup(manifest: dict[str, Any]) -> None:
    """STU-37-A1: database, bundles, internal version history and Studio's keys."""
    decisions = {entry["name"]: entry["backup"] for entry in manifest["volumes"]}
    for name in (
        "papaia-studio-pgdata",
        "papaia-studio-bundles",
        "papaia-studio-git",
        "papaia-studio-sts-keys",
    ):
        assert decisions[name] == "include", name
    # The journal lives at the backup target, the key in the core's config directory.
    assert decisions[LOCAL_COPY] == "exclude"
    assert decisions[KEY_COPY] == "exclude"


def test_the_restore_action_runs_in_the_control_plane(
    manifest: dict[str, Any], compose: dict[str, Any]
) -> None:
    """`docker compose run` of the control plane: migrated database, journal bound in."""
    actions = manifest["actions"]
    assert actions["erasure-replay"] == {"service": ACTION_SERVICE, "args": ["erasure-replay"]}
    # Studio holds no delegations; the core asks for post-restore over /internal/lifecycle.
    assert "post-restore" not in actions
    services = dict(iter_services(compose))
    assert "papaia-studio-lifecycle" not in services
    service = services[ACTION_SERVICE]
    assert "profiles" not in service
    for name, value in JOURNAL_ENV.items():
        assert service["environment"][name] == value
    # `compose run` starts what the service depends on: the migration (and with
    # it the database) and the key copy, nothing else.
    assert service["depends_on"] == {
        "papaia-studio-migrate": {"condition": "service_completed_successfully"},
        KEY_SERVICE: {"condition": "service_completed_successfully"},
    }


def test_the_service_of_the_restore_action_announces_its_local_copy(
    compose: dict[str, Any],
) -> None:
    """The core asks for the local copy only where this label is (`lib/erasure_targetless.py`)."""
    labels = {
        name: service.get("labels", {}).get("de.fidonis.erasure.local-copy")
        for name, service in iter_services(compose)
    }
    assert {name for name, value in labels.items() if value is not None} == {ACTION_SERVICE}
    assert labels[ACTION_SERVICE] == "1"
    # A label map of its own replaces the shared one; the module label stays.
    assert all(
        service["labels"]["de.fidonis.module"] == "papaia-studio"
        for _, service in iter_services(compose)
    )


def test_only_the_control_plane_sees_the_journal(compose: dict[str, Any]) -> None:
    services = dict(iter_services(compose))
    # The key copy hands the local copy to the control plane's account.
    with_journal = {name for name, svc in services.items() if _uses(svc, LOCAL_COPY)}
    assert with_journal == {"papaia-studio-control-plane", KEY_SERVICE}
    with_key = {name for name, svc in services.items() if _uses(svc, KEY_COPY)}
    assert with_key == {"papaia-studio-control-plane", KEY_SERVICE}
    service = services["papaia-studio-control-plane"]
    for env_name, value in JOURNAL_ENV.items():
        assert service["environment"][env_name] == value, env_name
    (key,) = [m for m in _mounts(service) if m.get("source") == KEY_COPY]
    assert key["read_only"] is True
    # The core binds papaia-studio.jsonl there; the Compose file mounts nothing.
    assert not [m for m in _mounts(service) if m.get("target") == TARGET]
    assert service["user"] == OWNER_USER


def test_no_mount_of_the_local_copy_takes_the_image_s_folder(compose: dict[str, Any]) -> None:
    """The control plane image creates /var/lib/papaia-studio/erasure as 10001:10001
    0700. Docker gives an empty volume the owner and mode of that folder whenever it
    creates a container on it, which undoes the owner the key copy sets before the
    restore action (`compose run`), and the control plane cannot create its lock file
    there. Every mount of the local copy therefore sets `nocopy`."""
    mounts = [
        (name, mount)
        for name, service in iter_services(compose)
        for mount in _mounts(service)
        if mount.get("source") == LOCAL_COPY
    ]
    assert {name for name, _ in mounts} == {ACTION_SERVICE, KEY_SERVICE}
    assert all(mount.get("volume") == {"nocopy": True} for _, mount in mounts), mounts


def test_no_service_mounts_the_backup_target(compose: dict[str, Any]) -> None:
    """The core's gate refuses any mount of PAPAIA_BACKUP_DIR or of erasure-journal."""
    for name, service in iter_services(compose):
        for mount in _mounts(service):
            source = str(mount.get("source", ""))
            assert "PAPAIA_BACKUP_DIR" not in source, name
            assert "erasure-journal" not in Path(source).parts, name
    for name, volume in (compose.get("volumes") or {}).items():
        device = ((volume or {}).get("driver_opts") or {}).get("device", "")
        assert "PAPAIA_BACKUP_DIR" not in device and "erasure-journal" not in device, name


def test_the_control_plane_is_a_writer_service_of_the_core(manifest: dict[str, Any]) -> None:
    """Writer services: the services of erasure-replay and person-erase and of `kind: me`."""
    writers = {
        spec["service"]
        for action, spec in manifest["actions"].items()
        if action in {"erasure-replay", "person-erase"}
    }
    writers |= {e["address"]["service"] for e in manifest["exposes"] if e["kind"] == "me"}
    assert writers == {"papaia-studio-control-plane", "papaia-studio-gateway"}


def test_the_key_copy_is_a_narrow_one_shot(compose: dict[str, Any]) -> None:
    """The core's key is 0600 for its owner; a one-shot hands a copy to that account."""
    service = dict(iter_services(compose))[KEY_SERVICE]
    assert service["environment"] == {"PAPAIA_STUDIO_OWNER": OWNER_USER}
    targets = {m.get("target") for m in _mounts(service)}
    assert targets == {
        "/run/core/erasure-hmac",
        "/run/papaia-studio/erasure",
        "/var/lib/papaia-studio/bundles",
        "/var/lib/papaia-studio/git",
        "/var/lib/papaia-studio/erasure",
    }
    assert service["restart"] == "no"
    assert service["network_mode"] == "none"
    assert service["cap_add"] == ["CHOWN", "DAC_READ_SEARCH"]
    assert service["read_only"] is True
    (source,) = [m for m in _mounts(service) if m.get("target") == "/run/core/erasure-hmac"]
    assert source["source"] == "${PAPAIA_CONFIG_DIR}/security/erasure-hmac"
    assert source["read_only"] is True
    assert source["bind"]["create_host_path"] is False
    shell, flag, script = service["entrypoint"]
    assert (shell, flag) == ("/bin/sh", "-c")
    assert script.startswith("set -eu;"), script


KEY_STEPS = ("rm", "install", "chown", "chmod", "mv", "find")


def _run_key_copy(script: str, tmp_path: Path) -> list[list[str]]:
    """Run the one-shot's script with logging stand-ins for the file tools.

    The stand-ins record each call instead of touching /run, so the order of
    the steps can be checked without root.
    """
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "calls"
    for tool in KEY_STEPS:
        stub = bin_dir / tool
        stub.write_text(f'#!/bin/sh\nprintf "%s\\n" "{tool} $*" >> "{log}"\n', encoding="utf-8")
        stub.chmod(0o755)
    subprocess.run(  # noqa: S603 - fixed shell, script from the repository's Compose file
        ["/bin/sh", "-c", script],
        check=True,
        env={"PATH": str(bin_dir), "PAPAIA_STUDIO_OWNER": "1000:1001"},
        cwd=tmp_path,
    )
    return [line.split() for line in log.read_text(encoding="utf-8").splitlines()]


def test_the_key_copy_sets_the_mode_while_root_still_owns_it(
    compose: dict[str, Any], tmp_path: Path
) -> None:
    """Without CAP_FOWNER root cannot chmod a file it already gave away.

    `install -o <owner> -m 0400` chowns first and then fails with EPERM. The copy
    is written with its mode by root, then given away, then moved into place
    (an earlier copy is replaced, not rewritten). The bundle folder is taken
    back by root, opened for the app-host and handed on with the rest of the
    control plane's volumes; only what another account owns is changed.
    """
    service = dict(iter_services(compose))[KEY_SERVICE]
    raw = service["entrypoint"][2]
    # Compose interpolates `${...}` and `$name` in the file; the script's own
    # variables must be escaped as `$$` so that they reach the shell.
    assert "$" not in raw.replace("$$", ""), raw
    calls = _run_key_copy(raw.replace("$$", "$"), tmp_path)
    dst = "/run/papaia-studio/erasure/erasure-hmac"
    staged = f"{dst}.new"
    bundles = "/var/lib/papaia-studio/bundles"
    assert calls == [
        ["rm", "-f", staged],
        ["install", "-m", "0400", "/run/core/erasure-hmac", staged],
        ["chown", "1000:1001", staged],
        ["mv", "-f", staged, dst],
        ["chown", "0:0", bundles],
        ["chmod", "0755", bundles],
        ["find", bundles, "/var/lib/papaia-studio/git", "/var/lib/papaia-studio/erasure",
         "(", "!", "-user", "1000", "-o", "!", "-group", "1001", ")",
         "-exec", "chown", "-h", "1000:1001", "{}", "+"],
    ]  # fmt: skip


def test_the_backup_target_is_the_core_s_to_bind(manifest: dict[str, Any]) -> None:
    assert "PAPAIA_BACKUP_DIR" not in manifest["env_prompts"]
    assert "PAPAIA_BACKUP_DIR" not in ENV_EXAMPLE.read_text(encoding="utf-8")
