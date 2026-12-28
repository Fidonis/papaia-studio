"""Manifest fields of release 0.2 (contract section 2.1): all optional and additive."""

from __future__ import annotations

from typing import Any

import pytest

from papaia_studio_core.catalog import CatalogView
from papaia_studio_core.classes import DataClass
from papaia_studio_core.diff import ChangeKind, ChangeOp, ReleaseSnapshot, capability_diff
from papaia_studio_core.manifest import (
    ATTACHMENT_DEFAULT_BYTES,
    ColumnType,
    ManifestError,
    MediaPermission,
    load_manifest,
)
from papaia_studio_core.principal import Principal
from papaia_studio_core.risk import RiskTier, classify, scope_tier
from papaia_studio_core.scopes import (
    Scope,
    ScopeError,
    ScopeKind,
    parse_scope,
    scopes_from_manifest,
)

AUTHOR = Principal(sub="u-author", tenant="acme")

STORE_WITH_PHOTO: dict[str, Any] = {
    "tables": [
        {
            "name": "inspections",
            "class": "internal",
            "columns": [
                {"name": "note", "type": "text"},
                {"name": "photo", "type": "attachment", "max_bytes": 2_000_000},
            ],
        }
    ]
}


def test_old_manifests_stay_valid_and_new_fields_default_off(make_manifest: Any) -> None:
    manifest = make_manifest([])
    assert manifest.metadata.audit_relevant is False
    assert manifest.spec.offline is None


def test_audit_relevant_is_a_strict_boolean(make_manifest: Any) -> None:
    assert make_manifest([], metadata={"audit_relevant": True}).metadata.audit_relevant
    with pytest.raises(ManifestError):
        make_manifest([], metadata={"audit_relevant": "yes"})


def test_attachment_column_with_default_and_explicit_size(make_manifest: Any) -> None:
    manifest = make_manifest([], spec={"store": STORE_WITH_PHOTO})
    note, photo = manifest.spec.store.tables[0].columns
    assert photo.type is ColumnType.ATTACHMENT
    assert photo.attachment_max_bytes == 2_000_000
    assert note.attachment_max_bytes is None
    default = make_manifest(
        [],
        spec={
            "store": {"tables": [{"name": "t", "columns": [{"name": "p", "type": "attachment"}]}]}
        },
    )
    assert default.spec.store.tables[0].columns[0].attachment_max_bytes == ATTACHMENT_DEFAULT_BYTES


@pytest.mark.parametrize("size", [1023, 10 * 1024 * 1024 + 1])
def test_attachment_size_is_bounded(make_manifest: Any, size: int) -> None:
    store = {
        "tables": [
            {"name": "t", "columns": [{"name": "p", "type": "attachment", "max_bytes": size}]}
        ]
    }
    with pytest.raises(ManifestError):
        make_manifest([], spec={"store": store})


def test_max_bytes_only_for_attachment_columns(make_manifest: Any) -> None:
    store = {
        "tables": [{"name": "t", "columns": [{"name": "p", "type": "text", "max_bytes": 2048}]}]
    }
    with pytest.raises(ManifestError, match="only allowed for columns of type 'attachment'"):
        make_manifest([], spec={"store": store})


def test_media_permission_yields_the_media_scope(make_manifest: Any) -> None:
    manifest = make_manifest([{"kind": "media", "capture": ["photo"], "class": "internal"}])
    (permission,) = manifest.permissions_of(MediaPermission)
    assert permission.class_ is DataClass.INTERNAL
    assert Scope.media("photo") in scopes_from_manifest(manifest)
    assert str(Scope.media()) == "media:photo"


def test_media_permission_validation(make_manifest: Any) -> None:
    with pytest.raises(ManifestError):
        make_manifest([{"kind": "media", "capture": []}])
    with pytest.raises(ManifestError):
        make_manifest([{"kind": "media", "capture": ["video"]}])
    with pytest.raises(ManifestError):
        make_manifest([{"kind": "media", "capture": ["photo", "photo"]}])
    # The class may be missing in the model; the lint reports it (manifest.media_class_missing).
    assert make_manifest([{"kind": "media", "capture": ["photo"]}])


def test_offline_tables_must_be_declared_and_permitted(make_manifest: Any) -> None:
    store = {"tables": [{"name": "readings", "columns": [{"name": "v", "type": "integer"}]}]}
    manifest = make_manifest(
        [{"kind": "store", "tables": ["readings"]}],
        spec={"store": store, "offline": {"tables": ["readings"]}},
    )
    assert Scope.offline("readings") in scopes_from_manifest(manifest)
    with pytest.raises(ManifestError, match="undeclared"):
        make_manifest([], spec={"store": store, "offline": {"tables": ["other"]}})
    with pytest.raises(ManifestError, match="need a store permission"):
        make_manifest([], spec={"store": store, "offline": {"tables": ["readings"]}})


def test_located_errors_for_media_permissions() -> None:
    text = """apiVersion: papaia-studio/v1
kind: App
metadata: {slug: photo-app, name: Photos, team: ops}
spec:
  permissions:
    - kind: media
      capture: [video]
"""
    with pytest.raises(ManifestError) as info:
        load_manifest(text)
    assert info.value.issues[0].loc[:3] == ("spec", "permissions", 0)


@pytest.mark.parametrize("text", ["media:photo", "media:speech", "offline:readings"])
def test_new_scopes_round_trip(text: str) -> None:
    assert str(parse_scope(text)) == text


@pytest.mark.parametrize("text", ["media:video", "media:", "offline:Bad-Name", "offline:a/b"])
def test_malformed_new_scopes_are_rejected(text: str) -> None:
    with pytest.raises(ScopeError):
        parse_scope(text)


@pytest.mark.parametrize(
    ("data_class", "tier"),
    [("internal", RiskTier.G), ("personal", RiskTier.H), ("employee", RiskTier.K)],
)
def test_media_raises_the_tier_by_its_class(
    make_manifest: Any, data_class: str, tier: RiskTier
) -> None:
    """Contract 2.1: ``media`` with a class of ``personal`` or above is at least H."""
    manifest = make_manifest([{"kind": "media", "capture": ["photo"], "class": data_class}])
    assert scope_tier(Scope.media(), CatalogView(), manifest) is tier
    assert classify(manifest, CatalogView(), AUTHOR).tier >= tier


def test_media_without_class_counts_as_highest(make_manifest: Any) -> None:
    manifest = make_manifest([{"kind": "media", "capture": ["photo"]}])
    assert CatalogView().class_of(Scope.media(), manifest) is DataClass.highest()


def test_offline_scope_takes_the_table_class(make_manifest: Any) -> None:
    store = {
        "tables": [
            {"name": "readings", "class": "personal", "columns": [{"name": "v", "type": "text"}]}
        ]
    }
    manifest = make_manifest(
        [{"kind": "store", "tables": ["readings"]}],
        spec={"store": store, "offline": {"tables": ["readings"]}},
        metadata={"retention_days": 30},
    )
    scope = Scope.offline("readings")
    assert scope.kind is ScopeKind.OFFLINE
    assert CatalogView().class_of(scope, manifest) is DataClass.PERSONAL
    assert CatalogView().class_of(scope, None) is DataClass.highest()


def test_speech_is_a_media_scope_of_its_own(make_manifest: Any) -> None:
    """ADR-0090: photo and speech are separate capabilities, each with its class."""
    photo = {"kind": "media", "capture": ["photo"], "class": "internal"}
    speech = {"kind": "media", "capture": ["speech"], "class": "personal"}
    before, after = make_manifest([photo]), make_manifest([photo, speech])
    assert Scope.media("speech") in scopes_from_manifest(after)
    assert CatalogView().class_of(Scope.media("photo"), after) is DataClass.INTERNAL
    assert CatalogView().class_of(Scope.media("speech"), after) is DataClass.PERSONAL
    assert scope_tier(Scope.media("speech"), CatalogView(), after) is RiskTier.H
    assert classify(after, CatalogView(), AUTHOR).tier >= RiskTier.H
    diff = capability_diff(ReleaseSnapshot(before), ReleaseSnapshot(after), catalog=CatalogView())
    assert [(c.kind, c.op, c.subject, c.tier) for c in diff.changes] == [
        (ChangeKind.PERMISSION, ChangeOp.ADDED, "media:speech", RiskTier.H)
    ]
    assert diff.requires_review


# --- home screen (ADR-0105) ------------------------------------------------------------------


def test_the_home_screen_look_is_optional_and_from_fixed_lists(make_manifest: Any) -> None:
    assert make_manifest([]).spec.home_screen is None
    look = make_manifest(
        [], spec={"home_screen": {"name": "Aufträge", "icon": "truck", "color": "teal"}}
    ).spec.home_screen
    assert (look.name, look.icon.value, look.color.value) == ("Aufträge", "truck", "teal")
    for refused in (
        {"icon": "https://example.org/logo.png"},
        {"color": "#ff0000"},
        {"name": ""},
        {"name": " Aufträge"},
        {"name": "x" * 31},
        {"name": "two\nlines"},
        {"name": f"turned{chr(0x202E)}round"},
        {"name": f"hidden{chr(0x200B)}space"},
    ):
        with pytest.raises(ManifestError):
            make_manifest([], spec={"home_screen": refused})


def test_a_new_look_needs_no_review(make_manifest: Any) -> None:
    before = make_manifest([])
    after = make_manifest([], spec={"home_screen": {"name": "Orders", "icon": "truck"}})
    diff = capability_diff(ReleaseSnapshot(before, {}), ReleaseSnapshot(after, {}))
    assert not diff.changes
