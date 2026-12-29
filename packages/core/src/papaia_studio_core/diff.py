"""Capability diff between two releases (spec section 6.3).

Every change is a new immutable version, but only *capability* changes need a
new human review. The diff compares everything that changes what an app can
do or whom it reaches: permissions (scopes), constraints, view parameter
bindings, LLM system prompts and tool use, dependencies, store schema, form
fields writing to the store, visibility/reach and governance metadata.

Each change carries the tier it implies on its own. A non-empty diff requires
human review; an empty diff allows auto-promotion, subject to deterministic
sampling (``review_sample_rate``; always for report-relevant apps).

Removals are reported too and also require review: the spec treats any
non-empty diff as reviewable, and a removal can break downstream processes
just as an addition can expose data. Their own tier is G.

Audit-relevant apps (S11, release 0.2): under IFS, ISO 9001 or an internal
audit, a text-only change can matter as much as a new permission. When the
old or the new manifest sets ``metadata.audit_relevant`` (or the
administration forced the flag, ``force_review``), *any* difference of the
bundle digest yields the change ``audit_relevant.any_change`` at tier T, so
the release is never auto-promoted or merely sampled.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from papaia_studio_core.catalog import CatalogView
from papaia_studio_core.classes import DataClass
from papaia_studio_core.manifest import (
    LlmPermission,
    Manifest,
    MediaPermission,
    Reach,
    StoreColumn,
    StoreGrant,
    StoreTable,
    ToolPermission,
    ViewPermission,
)
from papaia_studio_core.presets import Preset
from papaia_studio_core.risk import RiskTier, class_tier, max_tier, scope_tier
from papaia_studio_core.scopes import Scope, ScopeKind, format_scope, scopes_from_manifest

__all__ = [
    "CapabilityDiff",
    "Change",
    "ChangeKind",
    "ChangeOp",
    "PromotionDecision",
    "ReleaseSnapshot",
    "capability_diff",
    "hidden_store_data",
    "memory_models",
    "promotion_decision",
]


class ChangeKind(StrEnum):
    """What changed."""

    PERMISSION = "permission"
    EGRESS_TARGET = "egress_target"
    CONSTRAINT = "constraint"
    VIEW_PARAMS = "view_params"
    LLM_TOOL_USE = "llm_tool_use"
    #: The platform adds what the company keeps to the model request (ADR-0102).
    LLM_COMPANY_MEMORY = "llm_company_memory"
    SYSTEM_PROMPT = "system_prompt"
    DEPENDENCY = "dependency"
    STORE_TABLE = "store_table"
    STORE_COLUMN = "store_column"
    #: Who may read or change an app table, or which rows (spec S-10, STU-08-A4).
    STORE_GRANT = "store_grant"
    FORM_FIELD = "form_field"
    VISIBILITY = "visibility"
    GOVERNANCE = "governance"
    AUDIT_RELEVANT = "audit_relevant"
    #: What an assistant query reads, returns or takes changed (ADR-0072).
    ASSISTANT_QUERY = "assistant_query"
    #: Which column goes into which field of a process (ADR-0104).
    HANDOVER = "handover"
    #: A check or a limit for read documents (ADR-0103).
    SCREEN_RULE = "screen_rule"
    #: What a model reads from documents and where it is kept (ADR-0103).
    DOCUMENT_READING = "document_reading"
    #: Which values a page sends to a connection or a process, and how (ADR-0104).
    CONNECTION_CALL = "connection_call"
    #: Other words for a table, a column or a value people already know (ADR-0104).
    LABEL = "label"


class ChangeOp(StrEnum):
    """How it changed."""

    ADDED = "added"
    REMOVED = "removed"
    CHANGED = "changed"


@dataclass(frozen=True, slots=True)
class Change:
    """One capability change. ``subject`` identifies the changed item."""

    kind: ChangeKind
    op: ChangeOp
    subject: str
    tier: RiskTier
    before: str | None = None
    after: str | None = None


@dataclass(frozen=True, slots=True)
class ReleaseSnapshot:
    """Everything about a release that the diff compares.

    ``prompt_digests`` maps system prompt paths to content digests (the
    manifest only lists paths, so content changes need digests).
    ``dependencies`` maps package names to a version/integrity string from
    the bundle lockfile. ``store_form_fields`` lists ``table.column`` names
    that forms write to.
    """

    manifest: Manifest
    prompt_digests: Mapping[str, str] = field(default_factory=dict)
    dependencies: Mapping[str, str] = field(default_factory=dict)
    store_form_fields: frozenset[str] = frozenset()
    #: Content digest of the whole bundle; compared for audit-relevant apps.
    bundle_digest: str | None = None
    #: ``reviewed_screen_facts`` of the release: hand-overs, rules, reading.
    screen_facts: Mapping[str, Mapping[str, str]] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class CapabilityDiff:
    """Result of :func:`capability_diff`."""

    changes: tuple[Change, ...]

    @property
    def requires_review(self) -> bool:
        """Non-empty diff => human review (spec section 6.3)."""
        return bool(self.changes)

    @property
    def max_tier(self) -> RiskTier:
        """Highest tier implied by any single change (G for an empty diff)."""
        return max_tier(c.tier for c in self.changes)


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _constraint_map(manifest: Manifest) -> dict[Scope, str]:
    grants: dict[Scope, list[str]] = {}
    for permission in manifest.permissions_of(ToolPermission):
        dumped = _canonical(
            {
                key: c.model_dump(mode="json", by_alias=True, exclude_none=True)
                for key, c in permission.constraints.items()
            }
        )
        for tool in permission.tools:
            grants.setdefault(Scope.tool(permission.connector, tool, permission.access), []).append(
                dumped
            )
    return {scope: _canonical(sorted(entries)) for scope, entries in grants.items()}


def _view_param_map(manifest: Manifest) -> dict[str, str]:
    result: dict[str, list[str]] = {}
    for permission in manifest.permissions_of(ViewPermission):
        dumped = _canonical(
            {k: v.model_dump(mode="json", exclude_none=True) for k, v in permission.params.items()}
        )
        result.setdefault(permission.view, []).append(dumped)
    return {view: _canonical(sorted(entries)) for view, entries in result.items()}


def memory_models(manifest: Manifest) -> set[str]:
    """Model aliases for which the manifest asks for the company's entries (ADR-0102)."""
    return {
        model
        for permission in manifest.permissions_of(LlmPermission)
        if permission.company_memory
        for model in permission.models
    }


def _memory_changes(old: Manifest | None, new: Manifest) -> list[Change]:
    """One change per model that gets or loses the company's entries.

    Per model, because an app that has them for one model has not been reviewed for another.
    """
    old_models = set() if old is None else memory_models(old)
    new_models = memory_models(new)
    return [
        Change(
            ChangeKind.LLM_COMPANY_MEMORY,
            ChangeOp.CHANGED,
            model,
            RiskTier.T if model in new_models else RiskTier.G,
            str(model in old_models).lower(),
            str(model in new_models).lower(),
        )
        for model in sorted(old_models ^ new_models)
    ]


def _uses_llm_data(manifest: Manifest) -> bool:
    return any(p.with_data for p in manifest.permissions_of(LlmPermission))


def _diff_mapping(
    before: Mapping[str, str],
    after: Mapping[str, str],
    kind: ChangeKind,
    added_tier: RiskTier,
    changed_tier: RiskTier,
    *,
    removed_tier: RiskTier = RiskTier.G,
) -> list[Change]:
    changes: list[Change] = []
    for key in sorted(set(before) | set(after)):
        old, new = before.get(key), after.get(key)
        if old == new:
            continue
        if old is None:
            changes.append(Change(kind, ChangeOp.ADDED, key, added_tier, None, new))
        elif new is None:
            changes.append(Change(kind, ChangeOp.REMOVED, key, removed_tier, old, None))
        else:
            changes.append(Change(kind, ChangeOp.CHANGED, key, changed_tier, old, new))
    return changes


def _column_signature(column: StoreColumn, table: StoreTable) -> str:
    return _canonical(
        {
            "type": column.type.value,
            "personal": column.personal,
            "class": max(column.effective_class, table.class_).value,
        }
    )


def hidden_store_data(old: Manifest | None, new: Manifest) -> tuple[str, ...]:
    """``table.column`` of every column whose data ``new`` would no longer show (STU-09-A3).

    App tables only grow (the gateway never drops or retypes a column), so a
    column left out, a table left out or a column with another type keeps its
    rows in the database, but the app can no longer read or write them. The
    check pipeline reports each one before the release (spec S-11 no. 2).
    """
    if old is None:
        return ()
    new_tables = {t.name: {c.name: c.type for c in t.columns} for t in new.spec.store.tables}
    hidden: list[str] = []
    for table in old.spec.store.tables:
        columns = new_tables.get(table.name, {})
        hidden.extend(
            f"{table.name}.{c.name}" for c in table.columns if columns.get(c.name) != c.type
        )
    return tuple(sorted(hidden))


def _store_changes(old: Manifest, new: Manifest) -> list[Change]:
    changes: list[Change] = []
    old_tables = {t.name: t for t in old.spec.store.tables}
    new_tables = {t.name: t for t in new.spec.store.tables}
    for name in sorted(set(old_tables) | set(new_tables)):
        before, after = old_tables.get(name), new_tables.get(name)
        if after is None and before is not None:
            changes.append(Change(ChangeKind.STORE_TABLE, ChangeOp.REMOVED, name, RiskTier.T))
            continue
        if after is None:  # pragma: no cover - union of both key sets
            continue
        floor = max(RiskTier.T, class_tier(after.effective_class))
        if before is None:
            changes.append(
                Change(
                    ChangeKind.STORE_TABLE, ChangeOp.ADDED, name, floor, None, after.class_.value
                )
            )
            changes.extend(_grant_changes(name, None, after))
            continue
        if before.class_ != after.class_:
            changes.append(
                Change(
                    ChangeKind.STORE_TABLE,
                    ChangeOp.CHANGED,
                    name,
                    floor,
                    before.class_.value,
                    after.class_.value,
                )
            )
        changes.extend(_grant_changes(name, before, after))
        old_cols = {c.name: _column_signature(c, before) for c in before.columns}
        new_cols = {c.name: _column_signature(c, after) for c in after.columns}
        col_tiers = {
            c.name: max(RiskTier.T, class_tier(max(c.effective_class, after.class_)))
            for c in after.columns
        }
        for col in sorted(set(old_cols) | set(new_cols)):
            o, n = old_cols.get(col), new_cols.get(col)
            subject = f"{name}.{col}"
            if o == n:
                continue
            if o is None:
                changes.append(
                    Change(
                        ChangeKind.STORE_COLUMN, ChangeOp.ADDED, subject, col_tiers[col], None, n
                    )
                )
            elif n is None:
                # Dropping a column destroys data; review at team level.
                changes.append(
                    Change(ChangeKind.STORE_COLUMN, ChangeOp.REMOVED, subject, RiskTier.T, o)
                )
            else:
                changes.append(
                    Change(ChangeKind.STORE_COLUMN, ChangeOp.CHANGED, subject, col_tiers[col], o, n)
                )
    return changes


def _grant_signature(grant: StoreGrant) -> str:
    """What a grant allows (its display label is not a capability)."""
    assign = {"assign": True} if grant.assign else {}
    return _canonical({"ops": sorted(grant.operations), "rows": grant.rows.value, **assign})


def _widens(before: StoreGrant | None, after: StoreGrant) -> bool:
    """True when ``after`` allows an operation or rows ``before`` did not."""
    if before is None:
        return True
    if after.operations - before.operations:
        return True
    return after.rows.rank > before.rows.rank or (after.assign and not before.assign)


def _grant_changes(name: str, before: StoreTable | None, after: StoreTable) -> list[Change]:
    """Grant changes of one table; more rights need review at the table's tier.

    A table without grants behaves like one with an owner grant for every
    operation, so declaring exactly that is no change. Narrowing is a change
    too (any change is reviewed), but at the lowest tier.
    """
    if before is None:
        # A new table is reviewed as a whole; declared grants are listed with it.
        old: dict[str, StoreGrant] = {}
        new = {g.who.key: g for g in after.grants}
    else:
        old = {g.who.key: g for g in before.effective_grants}
        new = {g.who.key: g for g in after.effective_grants}
    floor = max(RiskTier.T, class_tier(after.effective_class))
    changes: list[Change] = []
    for key in sorted(set(old) | set(new)):
        previous, current = old.get(key), new.get(key)
        subject = f"{name}:{key}"
        if current is None and previous is not None:
            changes.append(
                Change(
                    ChangeKind.STORE_GRANT,
                    ChangeOp.REMOVED,
                    subject,
                    RiskTier.G,
                    _grant_signature(previous),
                )
            )
            continue
        if current is None:  # pragma: no cover - union of both key sets
            continue
        after_sig = _grant_signature(current)
        if previous is not None and _grant_signature(previous) == after_sig:
            continue
        tier = floor if _widens(previous, current) else RiskTier.G
        op = ChangeOp.ADDED if previous is None else ChangeOp.CHANGED
        before_sig = None if previous is None else _grant_signature(previous)
        changes.append(Change(ChangeKind.STORE_GRANT, op, subject, tier, before_sig, after_sig))
    changes.extend(_assignment_changes(name, before, after, floor))
    return changes


def _assignment_changes(
    name: str, before: StoreTable | None, after: StoreTable, floor: RiskTier
) -> list[Change]:
    """What the person an entry is assigned to may write (ADR-0104).

    Any change is reviewed at the tier of the table: fewer columns take a
    confirmation away on which others rely.
    """
    old = () if before is None or before.assignment is None else before.assignment.confirm
    new = () if after.assignment is None else after.assignment.confirm

    def signature(columns: tuple[str, ...]) -> str | None:
        if not columns:
            return None
        return _canonical({"ops": ["update"], "rows": "assigned", "columns": sorted(columns)})

    changes = _step_handover_changes(name, before, after, floor)
    if set(old) == set(new):
        return changes
    op = ChangeOp.ADDED if not old else ChangeOp.CHANGED if new else ChangeOp.REMOVED
    subject = f"{name}:assignee"
    return [
        Change(ChangeKind.STORE_GRANT, op, subject, floor, signature(old), signature(new)),
        *changes,
    ]


def _step_handover_changes(
    name: str, before: StoreTable | None, after: StoreTable, floor: RiskTier
) -> list[Change]:
    """What a confirmation hands over to a process (ADR-0113), read from the manifest.

    ``<target>:<field of the process>`` and the column it gets, like the hand-over
    of a form; the step that starts it is part of the value.
    """

    def facts(table: StoreTable | None) -> dict[str, str]:
        if table is None or table.assignment is None:
            return {}
        found: dict[str, str] = {}
        for handover in table.assignment.handover:
            at = f" ({name}.{handover.step})"
            found[f"{handover.target}:{at}"] = "start"
            for process_field, column in handover.fields.items():
                found[f"{handover.target}:{process_field}{at}"] = f"{name}.{column}"
            if handover.link is not None:
                found[f"{handover.target}:{handover.link.field}{at}"] = (
                    f"{name}: link /{handover.link.screen}"
                )
        return found

    return _diff_mapping(facts(before), facts(after), ChangeKind.HANDOVER, floor, floor)


_REACH_TIER = {
    Reach.PRIVATE: RiskTier.G,
    Reach.TESTGROUP: RiskTier.G,
    Reach.TEAM: RiskTier.T,
    Reach.DEPARTMENT: RiskTier.T,
    Reach.ORG: RiskTier.H,
}


def _visibility_changes(old: Manifest, new: Manifest) -> list[Change]:
    changes: list[Change] = []
    ov, nv = old.spec.visibility, new.spec.visibility
    if ov.reach != nv.reach:
        tier = _REACH_TIER[nv.reach] if nv.reach.rank > ov.reach.rank else RiskTier.G
        changes.append(
            Change(
                ChangeKind.VISIBILITY,
                ChangeOp.CHANGED,
                "reach",
                tier,
                ov.reach.value,
                nv.reach.value,
            )
        )
    if old.metadata.team != new.metadata.team:
        # The owning team decides who a team or department app reaches and who
        # reviews it, so moving an app to another team widens or moves its
        # audience like a reach change does.
        changes.append(
            Change(
                ChangeKind.VISIBILITY,
                ChangeOp.CHANGED,
                "team",
                _REACH_TIER[nv.reach] if nv.reach in {Reach.TEAM, Reach.DEPARTMENT} else RiskTier.G,
                old.metadata.team,
                new.metadata.team,
            )
        )
    if sorted(ov.groups) != sorted(nv.groups):
        changes.append(
            Change(
                ChangeKind.VISIBILITY,
                ChangeOp.CHANGED,
                "groups",
                max(RiskTier.T, _REACH_TIER[nv.reach])
                if set(nv.groups) - set(ov.groups)
                else RiskTier.G,
                ",".join(sorted(ov.groups)),
                ",".join(sorted(nv.groups)),
            )
        )
    if sorted(ov.users) != sorted(nv.users):
        changes.append(
            Change(
                ChangeKind.VISIBILITY,
                ChangeOp.CHANGED,
                "users",
                RiskTier.G,
                str(len(ov.users)),
                str(len(nv.users)),
            )
        )
    return changes


def _governance_changes(old: Manifest, new: Manifest) -> list[Change]:
    changes: list[Change] = []
    om, nm = old.metadata, new.metadata
    if om.audit_relevant != nm.audit_relevant:
        # Setting and removing the flag both change how the app is governed.
        changes.append(
            Change(
                ChangeKind.GOVERNANCE,
                ChangeOp.CHANGED,
                "audit_relevant",
                RiskTier.T,
                str(om.audit_relevant).lower(),
                str(nm.audit_relevant).lower(),
            )
        )
    if om.report_relevant != nm.report_relevant:
        changes.append(
            Change(
                ChangeKind.GOVERNANCE,
                ChangeOp.CHANGED,
                "report_relevant",
                RiskTier.K if nm.report_relevant else RiskTier.G,
                str(om.report_relevant).lower(),
                str(nm.report_relevant).lower(),
            )
        )
    for name in ("purpose_category", "retention_days"):
        before, after = getattr(om, name), getattr(nm, name)
        if before != after:
            changes.append(
                Change(
                    ChangeKind.GOVERNANCE,
                    ChangeOp.CHANGED,
                    name,
                    RiskTier.T,
                    None if before is None else str(before),
                    None if after is None else str(after),
                )
            )
    return changes


def _assistant_changes(old: Manifest, new: Manifest, catalog: CatalogView | None) -> list[Change]:
    """A query kept under its name but with another source, columns, parameters or limits.

    Titles, descriptions and examples are author text and changes to them need
    review too: an assistant matches requests by them (ADR-0072).
    """
    before = {q.name: q for q in old.assistant_queries}
    result: list[Change] = []
    for query in new.assistant_queries:
        previous = before.get(query.name)
        if previous is None or previous == query:
            continue
        scope = Scope.assistant(query.name)
        result.append(
            Change(
                ChangeKind.ASSISTANT_QUERY,
                ChangeOp.CHANGED,
                format_scope(scope),
                scope_tier(scope, catalog, new),
                _query_digest(previous),
                _query_digest(query),
            )
        )
    return result


def _query_digest(query: Any) -> str:
    """Short digest of a query definition (for before/after in the review)."""
    text = json.dumps(query.model_dump(mode="json", by_alias=True), sort_keys=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def capability_diff(  # noqa: PLR0912 - one block per compared aspect
    old_release: ReleaseSnapshot | None,
    new_release: ReleaseSnapshot,
    *,
    catalog: CatalogView | None = None,
    force_review: bool = False,
) -> CapabilityDiff:
    """Compare two releases. ``old_release=None`` diffs against an empty app.

    Without ``catalog`` the class of tools and views is unknown and their
    scopes rate as tier K; pass the catalog for accurate per-change tiers.
    ``force_review`` is the administration's forced audit-relevant flag (S11).
    """
    new = new_release.manifest
    old = old_release.manifest if old_release is not None else None
    changes: list[Change] = []

    old_scopes = scopes_from_manifest(old) if old is not None else frozenset()
    new_scopes = scopes_from_manifest(new)
    for scope in sorted(new_scopes - old_scopes):
        kind = ChangeKind.EGRESS_TARGET if scope.kind is ScopeKind.EGRESS else ChangeKind.PERMISSION
        changes.append(
            Change(kind, ChangeOp.ADDED, format_scope(scope), scope_tier(scope, catalog, new))
        )
    for scope in sorted(old_scopes - new_scopes):
        kind = ChangeKind.EGRESS_TARGET if scope.kind is ScopeKind.EGRESS else ChangeKind.PERMISSION
        changes.append(Change(kind, ChangeOp.REMOVED, format_scope(scope), RiskTier.G))

    if old is not None:
        old_c, new_c = _constraint_map(old), _constraint_map(new)
        for scope in sorted(set(old_c) & set(new_c)):
            if old_c[scope] != new_c[scope]:
                changes.append(
                    Change(
                        ChangeKind.CONSTRAINT,
                        ChangeOp.CHANGED,
                        format_scope(scope),
                        scope_tier(scope, catalog, new),
                        old_c[scope],
                        new_c[scope],
                    )
                )
        changes.extend(_media_changes(old, new))
        old_v, new_v = _view_param_map(old), _view_param_map(new)
        for view in sorted(set(old_v) & set(new_v)):
            if old_v[view] != new_v[view]:
                changes.append(
                    Change(
                        ChangeKind.VIEW_PARAMS,
                        ChangeOp.CHANGED,
                        f"view:{view}",
                        scope_tier(Scope.view(view), catalog, new),
                        old_v[view],
                        new_v[view],
                    )
                )
        changes.extend(_assistant_changes(old, new, catalog))
        changes.extend(_store_changes(old, new))
        changes.extend(_visibility_changes(old, new))
        changes.extend(_governance_changes(old, new))
    else:
        empty = new.model_copy(
            update={
                "spec": new.spec.model_copy(
                    update={"store": new.spec.store.model_copy(update={"tables": ()})}
                )
            }
        )
        changes.extend(_store_changes(empty, new))
        if new.spec.visibility.reach is not Reach.PRIVATE:
            changes.append(
                Change(
                    ChangeKind.VISIBILITY,
                    ChangeOp.CHANGED,
                    "reach",
                    _REACH_TIER[new.spec.visibility.reach],
                    Reach.PRIVATE.value,
                    new.spec.visibility.reach.value,
                )
            )
        if new.metadata.report_relevant:
            changes.append(
                Change(
                    ChangeKind.GOVERNANCE,
                    ChangeOp.CHANGED,
                    "report_relevant",
                    RiskTier.K,
                    "false",
                    "true",
                )
            )

    old_tool_use = old is not None and any(p.tool_use for p in old.permissions_of(LlmPermission))
    new_tool_use = any(p.tool_use for p in new.permissions_of(LlmPermission))
    if old_tool_use != new_tool_use:
        mutating = any(s.is_mutating for s in new_scopes)
        tier = (RiskTier.K if mutating else RiskTier.H) if new_tool_use else RiskTier.G
        changes.append(
            Change(
                ChangeKind.LLM_TOOL_USE,
                ChangeOp.CHANGED,
                "tool_use",
                tier,
                str(old_tool_use).lower(),
                str(new_tool_use).lower(),
            )
        )

    changes.extend(_memory_changes(old, new))

    prompt_tier = RiskTier.H if _uses_llm_data(new) else RiskTier.T
    old_prompts = dict(old_release.prompt_digests) if old_release is not None else {}
    changes.extend(
        _diff_mapping(
            old_prompts,
            new_release.prompt_digests,
            ChangeKind.SYSTEM_PROMPT,
            prompt_tier,
            prompt_tier,
        )
    )
    old_deps = dict(old_release.dependencies) if old_release is not None else {}
    changes.extend(
        _diff_mapping(
            old_deps, new_release.dependencies, ChangeKind.DEPENDENCY, RiskTier.T, RiskTier.T
        )
    )
    old_fields = old_release.store_form_fields if old_release is not None else frozenset()
    form_tier = max(
        RiskTier.T, class_tier(new.store_class if new.spec.store.tables else DataClass.PUBLIC)
    )
    for name in sorted(new_release.store_form_fields - old_fields):
        changes.append(Change(ChangeKind.FORM_FIELD, ChangeOp.ADDED, name, form_tier))
    for name in sorted(old_fields - new_release.store_form_fields):
        changes.append(Change(ChangeKind.FORM_FIELD, ChangeOp.REMOVED, name, RiskTier.G))

    changes.extend(_screen_changes(old_release, new_release, form_tier, prompt_tier))
    if old_release is not None:
        changes.extend(_call_changes(old_release, new_release, old_scopes & new_scopes, catalog))
        changes.extend(_label_changes(old_release, new_release))
    changes.extend(_audit_relevant_changes(old_release, new_release, force_review=force_review))
    return CapabilityDiff(tuple(changes))


def _media_changes(old: Manifest, new: Manifest) -> list[Change]:
    """Another class of what is captured labels every attachment differently."""

    def classes(manifest: Manifest) -> dict[str, DataClass]:
        found: dict[str, DataClass] = {}
        for permission in manifest.permissions_of(MediaPermission):
            for capture in permission.capture:
                known = permission.class_ or DataClass.highest()
                found[capture.value] = max(known, found.get(capture.value, known))
        return found

    before, after = classes(old), classes(new)
    return [
        Change(
            ChangeKind.CONSTRAINT,
            ChangeOp.CHANGED,
            format_scope(Scope.media(name)),
            max(RiskTier.T, class_tier(max(before[name], after[name]))),
            before[name].value,
            after[name].value,
        )
        for name in sorted(set(before) & set(after))
        if before[name] is not after[name]
    ]


def _screen_changes(
    old: ReleaseSnapshot | None, new: ReleaseSnapshot, table_tier: RiskTier, model_tier: RiskTier
) -> list[Change]:
    """Hand-overs, rules and reading by a model, which only the screens file knows."""
    before = old.screen_facts if old is not None else {}
    after = new.screen_facts
    read = max(table_tier, model_tier)
    changes: list[Change] = []
    for name, kind, tier, removed in (
        ("handover", ChangeKind.HANDOVER, table_tier, RiskTier.G),
        # Without the check nobody is warned any more.
        ("rule", ChangeKind.SCREEN_RULE, table_tier, table_tier),
        ("reading", ChangeKind.DOCUMENT_READING, read, RiskTier.G),
    ):
        changes.extend(
            _diff_mapping(
                before.get(name, {}), after.get(name, {}), kind, tier, tier, removed_tier=removed
            )
        )
    return changes


def _call_changes(
    old: ReleaseSnapshot,
    new: ReleaseSnapshot,
    scopes: frozenset[Scope],
    catalog: CatalogView | None,
) -> list[Change]:
    """Other values for a function or a process the app could already use.

    A new one is reported as a permission, with all it does.
    """
    before, after = (s.screen_facts.get("call", {}) for s in (old, new))
    changes: list[Change] = []
    for scope in sorted(scopes):
        key = format_scope(scope)
        old_way, new_way = ({key: s[key]} if key in s else {} for s in (before, after))
        tier = scope_tier(scope, catalog, new.manifest)
        changes.extend(_diff_mapping(old_way, new_way, ChangeKind.CONNECTION_CALL, tier, tier))
    return changes


def _label_changes(old: ReleaseSnapshot, new: ReleaseSnapshot) -> list[Change]:
    """Other words for what existed before.

    The shell's confirmation speaks these words, so swapped ones would make a
    person agree to something else. They give nobody more access: tier G, like a
    right that gets smaller. New tables, columns and options are no such change,
    and neither are other letter case and spaces.
    """
    before, after = (s.screen_facts.get("label", {}) for s in (old, new))
    words = {key: (before[key], after[key]) for key in before.keys() & after.keys()}
    known = {t.name: {c.name for c in t.columns} for t in old.manifest.spec.store.tables}
    for key in after.keys() - before.keys():
        table, _, column = key.partition(".")
        if table in known and (not column or column in known[table]):
            # The files of the old release are gone, or it had no screens file.
            words[key] = ("", after[key])
    values = [s.screen_facts.get("value_label", {}) for s in (old, new)]
    columns = [{k.partition(".")[2] for k in labels} - {""} for labels in (before, after)]
    for key in values[0].keys() | values[1].keys():
        name, _, value = key.partition("=")
        if name in columns[1] - columns[0]:
            continue
        # Without a label people read the stored value.
        was, now = (
            v.get(key, k.get(key, value)) for v, k in zip(values, (before, after), strict=True)
        )
        words[key] = (was, now)
    return [
        Change(ChangeKind.LABEL, ChangeOp.CHANGED, key, RiskTier.G, was or None, now)
        for key, (was, now) in sorted(words.items())
        if " ".join(was.split()).casefold() != " ".join(now.split()).casefold()
    ]


def _audit_relevant_changes(
    old_release: ReleaseSnapshot | None, new_release: ReleaseSnapshot, *, force_review: bool
) -> list[Change]:
    """``audit_relevant.any_change`` for any content change of an audit-relevant app.

    Unknown digests count as a change: without them the diff cannot prove that
    nothing changed, and for these apps a missed review is the worse error.
    """
    old_flag = old_release is not None and old_release.manifest.metadata.audit_relevant
    if not (force_review or old_flag or new_release.manifest.metadata.audit_relevant):
        return []
    old_digest = old_release.bundle_digest if old_release is not None else None
    new_digest = new_release.bundle_digest
    if old_digest is not None and old_digest == new_digest:
        return []
    return [
        Change(
            ChangeKind.AUDIT_RELEVANT,
            ChangeOp.CHANGED,
            "any_change",
            RiskTier.T,
            old_digest,
            new_digest,
        )
    ]


@dataclass(frozen=True, slots=True)
class PromotionDecision:
    """Whether a release may be promoted without review, and whether it was sampled."""

    auto_promote: bool
    sampled_for_review: bool


def _sample_value(release_digest: str) -> float:
    digest = hashlib.sha256(release_digest.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big") / float(1 << 64)


def promotion_decision(
    diff: CapabilityDiff, preset: Preset, *, release_digest: str, report_relevant: bool
) -> PromotionDecision:
    """Auto-promotion with deterministic sampling.

    Sampling is derived from the release digest instead of a random number so
    that the decision is reproducible in audits and identical on every
    replica. A sampled release is still promoted (spec: "auto-promotion with
    sampling") and is queued for a retrospective review; with the rate of 1.0
    for report-relevant apps every such release is reviewed afterwards.
    """
    if diff.requires_review:
        return PromotionDecision(auto_promote=False, sampled_for_review=False)
    rate = preset.sample_rate(report_relevant=report_relevant)
    sampled = _sample_value(release_digest) < rate
    return PromotionDecision(auto_promote=True, sampled_for_review=sampled)
