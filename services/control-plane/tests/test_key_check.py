"""A key that does not fit the stored data stops the start and is named (ADR-0107)."""

from __future__ import annotations

import asyncio
import base64
from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import SecretStr

from papaia_studio_control_plane import __main__ as cli
from papaia_studio_control_plane.context import AppContext, build_context
from papaia_studio_control_plane.key_check import changed_keys, refusal
from papaia_studio_control_plane.models import QualificationEvidence, SubjectRequest
from papaia_studio_control_plane.services import qualifications, subjects
from papaia_studio_control_plane.settings import Settings

KEYS = ["trail_mapping_key", "trail_pseudonym_key", "attribute_signing_key", "data_encryption_key"]
OTHER = base64.b64encode(b"\x63" * 32).decode()


async def _store(ctx: AppContext) -> None:
    """One value made with each key."""
    fields: dict[str, Any] = {
        "level": 2,
        "source": "manual",
        "achieved_at": datetime(2026, 12, 1, tzinfo=UTC),
        "valid_until": None,
        "module_version": None,
    }
    signature = ctx.signer.sign(qualifications.evidence_fields("acme", "u-anna", **fields))
    nonce, sealed = ctx.data_sealer.seal(b'["anna"]', tenant="acme", purpose=subjects.PURPOSE)
    async with ctx.db.session() as session:
        await ctx.trail.pseudonymize(session, "acme", "u-anna")
        session.add(
            QualificationEvidence(tenant_id="acme", sub="u-anna", signature=signature, **fields)
        )
        session.add(
            SubjectRequest(
                tenant_id="acme",
                reference="DSR-1",
                nonce=nonce,
                identifiers_ciphertext=sealed,
                created_by="u-priv",
            )
        )


async def _changed(settings: Settings, **update: Any) -> tuple[list[str], str | None]:
    ctx = build_context(settings.model_copy(update=update))
    try:
        async with ctx.db.session() as session:
            found = await changed_keys(ctx, session)
        return found, await refusal(ctx)
    finally:
        await ctx.db.dispose()


async def test_the_keys_in_use_fit(ctx: AppContext) -> None:
    await _store(ctx)
    assert await _changed(ctx.settings) == ([], None)


@pytest.mark.parametrize("name", KEYS)
async def test_another_key_is_named_without_its_value(ctx: AppContext, name: str) -> None:
    await _store(ctx)
    found, reason = await _changed(ctx.settings, **{name: SecretStr(OTHER)})
    assert found == [name]
    assert reason is not None
    assert f"PAPAIA_STUDIO_CP_{name.upper()}" in reason
    assert OTHER not in reason


async def test_nothing_stored_is_nothing_to_compare(ctx: AppContext) -> None:
    assert await _changed(ctx.settings, **{n: SecretStr(OTHER) for n in KEYS}) == ([], None)


async def test_a_new_key_id_begins_anew(ctx: AppContext) -> None:
    """Crypto-shredding of the trail mapping: new key under a new id."""
    await _store(ctx)
    update = {
        "trail_mapping_key": SecretStr(OTHER),
        "trail_pseudonym_key": SecretStr(OTHER),
        "trail_mapping_key_id": "k2",
    }
    assert await _changed(ctx.settings, **update) == ([], None)


async def test_one_damaged_row_stops_nobody(ctx: AppContext) -> None:
    await _store(ctx)
    async with ctx.db.session() as session:
        session.add(
            QualificationEvidence(
                tenant_id="acme",
                sub="u-ben",
                level=4,
                source="manual",
                achieved_at=datetime(2026, 12, 2, tzinfo=UTC),
                signature="0" * 64,
            )
        )
    assert await _changed(ctx.settings) == ([], None)


async def test_the_command_refuses_and_can_be_told_to_go_on(
    ctx: AppContext, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    await _store(ctx)
    changed = ctx.settings.model_copy(update={"data_encryption_key": SecretStr(OTHER)})
    monkeypatch.setattr(cli, "Settings", lambda: changed)
    assert await asyncio.to_thread(cli.main, ["migrate"]) == cli.EXIT_KEY_CHANGED == 4
    refused = capsys.readouterr().err.strip().splitlines()[-1]
    assert refused.startswith(
        "papaia-studio-control-plane: start refused: PAPAIA_STUDIO_CP_DATA_ENCRYPTION_KEY is not"
    )
    allowed = changed.model_copy(update={"allow_changed_keys": True})
    monkeypatch.setattr(cli, "Settings", lambda: allowed)
    assert await asyncio.to_thread(cli.main, ["migrate"]) == 0
