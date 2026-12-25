"""Rights per app table and role (STU-08, spec S-10): manifest grants, evaluation, review."""

from __future__ import annotations

import copy
from typing import Any

import pytest

from papaia_studio_core.diff import ChangeKind, ChangeOp, ReleaseSnapshot, capability_diff
from papaia_studio_core.manifest import (
    GrantSubjectKind,
    ManifestError,
    RowScope,
    TableOperation,
    manifest_from_mapping,
    may_assign,
    table_access,
)
from papaia_studio_core.risk import RiskTier

COLUMNS = [{"name": "note", "type": "text"}]


def _manifest(grants: list[dict[str, Any]] | None) -> dict[str, Any]:
    table: dict[str, Any] = {"name": "vermerke", "columns": COLUMNS}
    if grants is not None:
        table["grants"] = grants
    return {
        "apiVersion": "papaia-studio/v1",
        "kind": "App",
        "metadata": {
            "slug": "notes-app",
            "name": "Notes",
            "team": "buchhaltung",
            "purpose": "Internal notes",
        },
        "spec": {
            "visibility": {"reach": "team"},
            "permissions": [{"kind": "store", "tables": ["vermerke"]}],
            "store": {"tables": [table]},
        },
    }


ACCOUNTING_ALL = {
    "who": {"kind": "group", "id": "buchhaltung", "label": "Buchhaltung"},
    "read": True,
    "insert": True,
    "update": True,
    "delete": True,
}
SALES_READ = {"who": {"kind": "group", "id": "vertrieb", "label": "Vertrieb"}, "read": True}
OWNER_ALL = {"who": {"kind": "owner"}, "read": True, "insert": True, "update": True, "delete": True}


def _table(grants: list[dict[str, Any]] | None) -> Any:
    return manifest_from_mapping(_manifest(grants)).spec.store.tables[0]


# --------------------------------------------------------------------- schema


def test_grants_parse_with_defaults() -> None:
    table = _table([ACCOUNTING_ALL, SALES_READ])
    first, second = table.grants
    assert first.who.kind is GrantSubjectKind.GROUP
    assert first.who.id == "buchhaltung"
    assert first.rows is RowScope.ALL
    assert (second.read, second.insert, second.update, second.delete) == (True, False, False, False)


@pytest.mark.parametrize(
    "grant",
    [
        # A group grant names its group.
        {"who": {"kind": "group"}, "read": True},
        # The owner is not a group.
        {"who": {"kind": "owner", "id": "x"}, "read": True},
        # A grant that allows nothing is a mistake.
        {"who": {"kind": "group", "id": "vertrieb"}},
        # Unknown fields and kinds are refused.
        {"who": {"kind": "group", "id": "vertrieb"}, "read": True, "admin": True},
        {"who": {"kind": "everyone"}, "read": True},
        # The audience is no named group.
        {"who": {"kind": "audience", "id": "vertrieb"}, "read": True},
        {"who": {"kind": "audience", "label": "Everyone"}, "read": True},
        {"who": {"kind": "group", "id": "vertrieb"}, "read": True, "rows": "team"},
        {"who": {"kind": "group", "id": "vertrieb"}, "read": "yes"},
        {"who": {"kind": "group", "id": "vertrieb", "label": "x" * 121}, "read": True},
        {"who": {"kind": "group", "id": " vertrieb"}, "read": True},
    ],
)
def test_invalid_grants_are_refused(grant: dict[str, Any]) -> None:
    with pytest.raises(ManifestError):
        manifest_from_mapping(_manifest([grant]))


def test_duplicate_subjects_are_refused() -> None:
    with pytest.raises(ManifestError):
        manifest_from_mapping(_manifest([SALES_READ, copy.deepcopy(SALES_READ)]))


# ----------------------------------------------------------------- evaluation


def test_without_grants_only_the_owner_may_do_anything() -> None:
    table = _table(None)
    owner = table_access(table, is_owner=True, groups=frozenset())
    assert owner == dict.fromkeys(TableOperation, RowScope.ALL)
    assert table_access(table, is_owner=False, groups=frozenset({"buchhaltung"})) == {}


def test_group_grants_give_exactly_their_rights() -> None:
    table = _table([OWNER_ALL, ACCOUNTING_ALL, SALES_READ])
    sales = table_access(table, is_owner=False, groups=frozenset({"vertrieb"}))
    assert sales == {TableOperation.READ: RowScope.ALL}
    accounting = table_access(table, is_owner=False, groups=frozenset({"buchhaltung"}))
    assert set(accounting) == set(TableOperation)
    assert table_access(table, is_owner=False, groups=frozenset({"einkauf"})) == {}


def test_declared_grants_replace_the_owner_default() -> None:
    table = _table([SALES_READ])
    assert table_access(table, is_owner=True, groups=frozenset()) == {}


def test_own_rows_and_the_widest_matching_grant() -> None:
    own = {**ACCOUNTING_ALL, "rows": "own"}
    table = _table([own, {**SALES_READ, "who": {"kind": "group", "id": "leitung"}}])
    person = table_access(table, is_owner=False, groups=frozenset({"buchhaltung"}))
    assert person == dict.fromkeys(TableOperation, RowScope.OWN)
    # A second group that may read all rows widens reading only.
    both = table_access(table, is_owner=False, groups=frozenset({"buchhaltung", "leitung"}))
    assert both[TableOperation.READ] is RowScope.ALL
    assert both[TableOperation.UPDATE] is RowScope.OWN


AUDIENCE_OWN = {
    "who": {"kind": "audience"},
    "read": True,
    "insert": True,
    "update": True,
    "delete": True,
    "rows": "own",
}


def test_the_audience_is_everyone_who_may_open_the_app_as_a_person() -> None:
    """ADR-0093: the caller says so; without it (device, service account) nothing matches."""
    table = _table([OWNER_ALL, AUDIENCE_OWN])
    person = table_access(table, is_owner=False, groups=frozenset(), audience=True)
    assert person == dict.fromkeys(TableOperation, RowScope.OWN)
    assert table_access(table, is_owner=False, groups=frozenset({"audience"})) == {}
    assert table_access(table, is_owner=False, groups=frozenset(), audience=False) == {}


def test_the_audience_changes_nothing_for_tables_that_do_not_name_it() -> None:
    assert table_access(_table(None), is_owner=False, groups=frozenset(), audience=True) == {}
    sales = _table([OWNER_ALL, SALES_READ])
    assert table_access(sales, is_owner=False, groups=frozenset(), audience=True) == {}


def test_the_owner_keeps_every_right_next_to_the_audience() -> None:
    table = _table([OWNER_ALL, AUDIENCE_OWN])
    owner = table_access(table, is_owner=True, groups=frozenset(), audience=True)
    assert owner == dict.fromkeys(TableOperation, RowScope.ALL)


# --------------------------------------------------------------------- review


def _diff(old: dict[str, Any], new: dict[str, Any]) -> Any:
    return capability_diff(
        ReleaseSnapshot(manifest_from_mapping(old)),
        ReleaseSnapshot(manifest_from_mapping(new)),
    )


def test_more_rights_are_a_permission_change_that_needs_review() -> None:
    """STU-08-A4: the sales group may newly write."""
    sales_write = {**SALES_READ, "insert": True, "update": True}
    diff = _diff(_manifest([ACCOUNTING_ALL, SALES_READ]), _manifest([ACCOUNTING_ALL, sales_write]))
    (change,) = diff.changes
    assert (change.kind, change.op, change.subject) == (
        ChangeKind.STORE_GRANT,
        ChangeOp.CHANGED,
        "vermerke:group:vertrieb",
    )
    assert change.tier >= RiskTier.T
    assert diff.requires_review


def test_new_and_removed_grants_need_review() -> None:
    added = _diff(_manifest([ACCOUNTING_ALL]), _manifest([ACCOUNTING_ALL, SALES_READ]))
    assert [(c.kind, c.op) for c in added.changes] == [(ChangeKind.STORE_GRANT, ChangeOp.ADDED)]
    assert added.changes[0].tier >= RiskTier.T
    removed = _diff(_manifest([ACCOUNTING_ALL, SALES_READ]), _manifest([ACCOUNTING_ALL]))
    assert [(c.kind, c.op, c.tier) for c in removed.changes] == [
        (ChangeKind.STORE_GRANT, ChangeOp.REMOVED, RiskTier.G)
    ]
    assert removed.requires_review


def test_a_grant_for_everyone_is_part_of_the_reviewed_diff() -> None:
    diff = _diff(_manifest([OWNER_ALL]), _manifest([OWNER_ALL, AUDIENCE_OWN]))
    (change,) = diff.changes
    assert (change.kind, change.op, change.subject) == (
        ChangeKind.STORE_GRANT,
        ChangeOp.ADDED,
        "vermerke:audience",
    )
    assert change.tier >= RiskTier.T
    wider = _diff(
        _manifest([OWNER_ALL, AUDIENCE_OWN]),
        _manifest([OWNER_ALL, {**AUDIENCE_OWN, "rows": "all"}]),
    )
    assert [c.op for c in wider.changes] == [ChangeOp.CHANGED]
    assert wider.requires_review and wider.changes[0].tier >= RiskTier.T


def test_label_changes_alone_are_not_capability_changes() -> None:
    renamed = {**SALES_READ, "who": {"kind": "group", "id": "vertrieb", "label": "Sales"}}
    assert not _diff(_manifest([SALES_READ]), _manifest([renamed])).changes


def test_narrowing_to_own_rows_is_reviewed_at_the_lowest_tier() -> None:
    narrowed = {**ACCOUNTING_ALL, "rows": "own"}
    diff = _diff(_manifest([ACCOUNTING_ALL]), _manifest([narrowed]))
    (change,) = diff.changes
    assert change.tier is RiskTier.G
    assert diff.requires_review


def test_a_new_table_lists_its_declared_grants_for_the_review() -> None:
    """STU-08-A2: the setting is part of the version and of its review."""
    old = _manifest(None)
    old["spec"]["store"] = {"tables": []}
    old["spec"]["permissions"] = []
    diff = _diff(old, _manifest([OWNER_ALL, SALES_READ]))
    grants = sorted(c.subject for c in diff.changes if c.kind is ChangeKind.STORE_GRANT)
    assert grants == ["vermerke:group:vertrieb", "vermerke:owner"]
    plain = _diff(old, _manifest(None))
    assert not [c for c in plain.changes if c.kind is ChangeKind.STORE_GRANT]


# ----------------------------------------------------------------- assignment (ADR-0104)

DRIVERS = {
    "who": {"kind": "group", "id": "drivers"},
    "read": True,
    "insert": True,
    "update": True,
    "rows": "involved",
}
DISPATCH = {"who": {"kind": "group", "id": "dispatch"}, "read": True, "assign": True}


def _assigned(grants: list[dict[str, Any]] | None, **changes: Any) -> dict[str, Any]:
    document = _manifest(grants)
    table = document["spec"]["store"]["tables"][0]
    table["columns"] = [*COLUMNS, {"name": "done_at", "type": "datetime"}]
    table["assignment"] = {"confirm": ["done_at"]} | changes
    return document


def test_involved_rows_lie_between_own_and_all() -> None:
    table = manifest_from_mapping(_assigned([DRIVERS, DISPATCH])).spec.store.tables[0]
    driver = table_access(table, is_owner=False, groups=frozenset({"drivers"}))
    assert driver[TableOperation.READ] is RowScope.INVOLVED
    both = table_access(table, is_owner=False, groups=frozenset({"drivers", "dispatch"}))
    assert (both[TableOperation.READ], both[TableOperation.UPDATE]) == (
        RowScope.ALL,
        RowScope.INVOLVED,
    )
    own = {**DRIVERS, "who": {"kind": "audience"}, "rows": "own"}
    table = manifest_from_mapping(_assigned([own, DRIVERS])).spec.store.tables[0]
    wider = table_access(table, is_owner=False, groups=frozenset({"drivers"}), audience=True)
    assert wider[TableOperation.READ] is RowScope.INVOLVED


def test_only_the_named_grant_may_assign() -> None:
    table = manifest_from_mapping(_assigned([OWNER_ALL, DRIVERS, DISPATCH])).spec.store.tables[0]
    assert may_assign(table, is_owner=False, groups=frozenset({"dispatch"}))
    assert not may_assign(table, is_owner=False, groups=frozenset({"drivers"}))
    assert not may_assign(table, is_owner=True, groups=frozenset())
    default = manifest_from_mapping(_assigned(None)).spec.store.tables[0]
    assert may_assign(default, is_owner=True, groups=frozenset())
    assert not may_assign(default, is_owner=False, groups=frozenset({"dispatch"}), audience=True)


def test_assigned_entries_name_people_so_the_table_holds_personal_data() -> None:
    assert manifest_from_mapping(_assigned([DRIVERS])).spec.store.tables[0].holds_personal_data
    assert not _table([SALES_READ]).holds_personal_data


@pytest.mark.parametrize(
    "document",
    [
        _manifest([DRIVERS]),
        _manifest([DISPATCH]),
        _assigned([{**DISPATCH, "rows": "own"}]),
        _assigned([{**DISPATCH, "read": False, "update": True}]),
        _assigned(None, confirm=["missing"]),
        _assigned(None, confirm=[]),
        _assigned(None, confirm=["done_at", "done_at"]),
        _assigned(None, column="note"),
    ],
)
def test_an_assignment_that_does_not_fit_is_refused(document: dict[str, Any]) -> None:
    with pytest.raises(ManifestError):
        manifest_from_mapping(document)


def test_the_right_to_assign_and_wider_rows_are_reviewed() -> None:
    def tier(before: list[dict[str, Any]], after: list[dict[str, Any]]) -> RiskTier:
        old, new = (manifest_from_mapping(_assigned(g)) for g in (before, after))
        changes = capability_diff(ReleaseSnapshot(old), ReleaseSnapshot(new)).changes
        (change,) = [c for c in changes if c.kind is ChangeKind.STORE_GRANT]
        return change.tier

    own, read = {**DRIVERS, "rows": "own"}, {k: v for k, v in DISPATCH.items() if k != "assign"}
    assert tier([own], [DRIVERS]) >= RiskTier.T
    assert tier([DRIVERS], [own]) is RiskTier.G
    assert tier([read], [DISPATCH]) >= RiskTier.T
    assert tier([DISPATCH], [read]) is RiskTier.G


def test_what_the_assignee_may_write_is_reviewed() -> None:
    def changes(before: list[str], after: list[str]) -> list[tuple[str, ChangeOp, RiskTier]]:
        documents = []
        for confirm in (before, after):
            document = _assigned([DRIVERS, DISPATCH], confirm=confirm or ["done_at"])
            if not confirm:
                table = document["spec"]["store"]["tables"][0]
                del table["assignment"]
                table["grants"] = [SALES_READ]
            documents.append(ReleaseSnapshot(manifest_from_mapping(document)))
        found = capability_diff(*documents).changes
        return [(c.subject, c.op, c.tier) for c in found if c.subject == "vermerke:assignee"]

    assert changes([], ["done_at"])[0][1] is ChangeOp.ADDED
    ((_, op, tier),) = changes(["done_at"], ["done_at", "note"])
    assert op is ChangeOp.CHANGED
    assert tier >= RiskTier.T
    # Fewer columns take a confirmation away on which others rely.
    assert changes(["done_at", "note"], ["done_at"])[0][1:] == (ChangeOp.CHANGED, tier)
    assert changes(["done_at"], [])[0][1:] == (ChangeOp.REMOVED, tier)
    assert changes(["done_at", "note"], ["note", "done_at"]) == []
