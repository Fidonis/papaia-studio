"""Every field of the manifest is either compared for the review, or known not to need it.

A release whose capability diff is empty goes live without a person. A field
that widens access, data flow or the use of a model and is missing in the diff
is therefore a hole. This file names every field: a new one fails here until
somebody has decided what it is.
"""

from __future__ import annotations

import copy
import json
import typing
from collections.abc import Callable
from typing import Any

import pytest
from pydantic import BaseModel

from papaia_studio_core.diff import ReleaseSnapshot, capability_diff
from papaia_studio_core.manifest import Manifest, manifest_from_mapping
from papaia_studio_core.risk import RiskTier
from papaia_studio_core.screens import reviewed_screen_facts, screens_json_schema

#: Fields that change neither who reaches what, nor where data goes, nor what a model gets.
NOT_COMPARED = {
    "api_version": "format of the file",
    "kind": "format of the file",
    "metadata.slug": "fixed when the app is created; another slug is refused",
    "metadata.name": "text",
    "metadata.description": "text",
    "metadata.purpose": "text of the author; the category is compared",
    "metadata.criticality": "how urgent the app is, not what it can do",
    "metadata.labels": "text",
    "spec.runtime": "one value only",
    "spec.entry": "a file of the bundle; code is checked, not compared",
    "spec.sdk": "version range; the library itself is a dependency",
    "spec.permissions<ToolPermission>.kind": "names the permission",
    "spec.permissions<ViewPermission>.kind": "names the permission",
    "spec.permissions<LlmPermission>.kind": "names the permission",
    "spec.permissions<StorePermission>.kind": "names the permission",
    "spec.permissions<ExportPermission>.kind": "names the permission",
    "spec.permissions<EgressPermission>.kind": "names the permission",
    "spec.permissions<MediaPermission>.kind": "names the permission",
    "spec.store.tables.columns.max_bytes": "size of an entry, bounded by the platform",
    "spec.store.tables.grants.who.label": "display name of the group",
    "spec.store.tables.assignment.screen": "which page a task opens",
    "spec.tests.expectations": "test data",
    "spec.home_screen.name": "looks",
    "spec.home_screen.icon": "looks",
    "spec.home_screen.color": "looks",
}

BASE: dict[str, Any] = {
    "apiVersion": "papaia-studio/v1",
    "kind": "App",
    "metadata": {
        "slug": "orders-app",
        "name": "Orders",
        "team": "drivers",
        "purpose": "Orders",
        "retention_days": 90,
    },
    "spec": {
        "visibility": {"reach": "team", "groups": ["drivers"]},
        "permissions": [
            {
                "kind": "tool",
                "connector": "erp",
                "tools": ["orders"],
                "constraints": {"region": {"in": ["north"]}, "limit": {"max_rows": 10}},
            },
            {"kind": "view", "view": "sales", "params": {"team": {"from_claim": "department"}}},
            {"kind": "llm", "models": ["default"]},
            {"kind": "store", "tables": ["orders"]},
            {"kind": "export", "formats": ["csv"]},
            {"kind": "egress", "channel": "flow", "targets": ["approval"]},
            {"kind": "media", "capture": ["photo"], "class": "internal"},
        ],
        "store": {
            "tables": [
                {
                    "name": "orders",
                    "class": "internal",
                    "columns": [
                        {"name": "customer", "type": "text"},
                        {"name": "done_at", "type": "datetime"},
                    ],
                    "assignment": {"confirm": ["done_at"]},
                    "grants": [
                        {"who": {"kind": "owner"}, "read": True, "assign": True},
                        {
                            "who": {"kind": "group", "id": "drivers"},
                            "read": True,
                            "update": True,
                            "rows": "own",
                        },
                    ],
                }
            ]
        },
        "assistant": {
            "queries": [
                {
                    "name": "open_orders",
                    "title": {"de": "Offen", "en": "Open"},
                    "examples": {"de": ["Was ist offen?"]},
                    "source": {"table": "orders"},
                    "columns": ["customer"],
                    "max_rows": 10,
                }
            ]
        },
    },
}


def _permission(document: dict[str, Any], kind: str) -> dict[str, Any]:
    found: dict[str, Any] = next(p for p in document["spec"]["permissions"] if p["kind"] == kind)
    return found


def _table(document: dict[str, Any]) -> dict[str, Any]:
    table: dict[str, Any] = document["spec"]["store"]["tables"][0]
    return table


def _query(document: dict[str, Any]) -> dict[str, Any]:
    query: dict[str, Any] = document["spec"]["assistant"]["queries"][0]
    return query


def _second_table(document: dict[str, Any]) -> dict[str, Any]:
    document["spec"]["store"]["tables"].append(
        {"name": "notes", "columns": [{"name": "a", "type": "text"}]}
    )
    _permission(document, "store")["tables"].append("notes")
    return document


Edit = Callable[[dict[str, Any]], Any]
_DRIVERS = {"kind": "group", "id": "others"}
_INPUT = {"name": "who", "type": "string", "title": {"de": "Wer", "en": "Who"}}


def _with_input(**changes: Any) -> Edit:
    return lambda d: _query(d).update(
        inputs=[{**_INPUT, **changes}], params={"customer": {"from_input": "who"}}
    )


#: One change of every field that is compared; each has to ask for a review.
COMPARED: dict[str, Edit] = {
    "metadata.team": lambda d: d["metadata"].update(team="office"),
    "metadata.purpose_category": lambda d: d["metadata"].update(purpose_category="reporting"),
    "metadata.retention_days": lambda d: d["metadata"].update(retention_days=900),
    "metadata.report_relevant": lambda d: d["metadata"].update(report_relevant=True),
    "metadata.audit_relevant": lambda d: d["metadata"].update(audit_relevant=True),
    "spec.visibility.reach": lambda d: d["spec"]["visibility"].update(reach="org"),
    "spec.visibility.groups": lambda d: d["spec"]["visibility"]["groups"].append("office"),
    "spec.visibility.users": lambda d: d["spec"]["visibility"].update(
        reach="testgroup", users=["u-1"]
    ),
    "spec.permissions<ToolPermission>.connector": lambda d: _permission(d, "tool").update(
        connector="crm"
    ),
    "spec.permissions<ToolPermission>.tools": lambda d: _permission(d, "tool")["tools"].append("x"),
    "spec.permissions<ToolPermission>.access": lambda d: _permission(d, "tool").update(
        access="write"
    ),
    "spec.permissions<ToolPermission>.constraints.in_": lambda d: _permission(d, "tool")[
        "constraints"
    ].update(region={"in": ["north", "south"]}),
    "spec.permissions<ToolPermission>.constraints.eq": lambda d: _permission(d, "tool")[
        "constraints"
    ].update(region={"eq": "south"}),
    "spec.permissions<ToolPermission>.constraints.prefix": lambda d: _permission(d, "tool")[
        "constraints"
    ].update(region={"prefix": "n"}),
    "spec.permissions<ToolPermission>.constraints.max_rows": lambda d: _permission(d, "tool")[
        "constraints"
    ].update(limit={"max_rows": 1000}),
    "spec.permissions<ViewPermission>.view": lambda d: _permission(d, "view").update(view="pay"),
    "spec.permissions<ViewPermission>.params.from_claim": lambda d: _permission(d, "view")[
        "params"
    ].update(team={"from_claim": "sub"}),
    "spec.permissions<ViewPermission>.params.value": lambda d: _permission(d, "view")[
        "params"
    ].update(team={"value": "all"}),
    "spec.permissions<LlmPermission>.models": lambda d: _permission(d, "llm")["models"].append("b"),
    "spec.permissions<LlmPermission>.with_data": lambda d: _permission(d, "llm").update(
        with_data=True
    ),
    "spec.permissions<LlmPermission>.tool_use": lambda d: _permission(d, "llm").update(
        tool_use=True
    ),
    "spec.permissions<StorePermission>.tables": _second_table,
    "spec.permissions<ExportPermission>.formats": lambda d: _permission(d, "export")[
        "formats"
    ].append("pdf"),
    "spec.permissions<EgressPermission>.channel": lambda d: _permission(d, "egress").update(
        channel="mail"
    ),
    "spec.permissions<EgressPermission>.targets": lambda d: _permission(d, "egress")[
        "targets"
    ].append("payroll"),
    "spec.permissions<MediaPermission>.capture": lambda d: _permission(d, "media")[
        "capture"
    ].append("speech"),
    "spec.permissions<MediaPermission>.class_": lambda d: _permission(d, "media").update(
        {"class": "personal"}
    ),
    "spec.store.tables.name": _second_table,
    "spec.store.tables.class_": lambda d: _table(d).update({"class": "personal"}),
    "spec.store.tables.columns.name": lambda d: _table(d)["columns"].append(
        {"name": "phone", "type": "text"}
    ),
    "spec.store.tables.columns.type": lambda d: _table(d)["columns"][0].update(type="integer"),
    "spec.store.tables.columns.personal": lambda d: _table(d)["columns"][0].update(personal=True),
    "spec.store.tables.columns.class_": lambda d: _table(d)["columns"][0].update(
        {"class": "confidential"}
    ),
    "spec.store.tables.grants.who.kind": lambda d: _table(d)["grants"][1].update(
        who={"kind": "audience"}
    ),
    "spec.store.tables.grants.who.id": lambda d: _table(d)["grants"][1].update(who=_DRIVERS),
    "spec.store.tables.grants.read": lambda d: _table(d)["grants"].append(
        {"who": _DRIVERS, "read": True}
    ),
    "spec.store.tables.grants.insert": lambda d: _table(d)["grants"][1].update(insert=True),
    "spec.store.tables.grants.update": lambda d: _table(d)["grants"][1].update(update=False),
    "spec.store.tables.grants.delete": lambda d: _table(d)["grants"][1].update(delete=True),
    "spec.store.tables.grants.assign": lambda d: _table(d)["grants"][1].update(
        rows="all", assign=True
    ),
    "spec.store.tables.grants.rows": lambda d: _table(d)["grants"][1].update(rows="involved"),
    "spec.store.tables.assignment.confirm": lambda d: _table(d)["assignment"]["confirm"].append(
        "customer"
    ),
    "spec.llm.system_prompts": lambda d: d["spec"].update(llm={"system_prompts": ["p.md"]}),
    "spec.offline.tables": lambda d: d["spec"].update(offline={"tables": ["orders"]}),
    "spec.assistant.queries.name": lambda d: _query(d).update(name="all_orders"),
    "spec.assistant.queries.title.de": lambda d: _query(d)["title"].update(de="Alle"),
    "spec.assistant.queries.title.en": lambda d: _query(d)["title"].update(en="All"),
    "spec.assistant.queries.description.de": lambda d: _query(d).update(
        description={"de": "x", "en": "y"}
    ),
    "spec.assistant.queries.description.en": lambda d: _query(d).update(
        description={"de": "x", "en": "z"}
    ),
    "spec.assistant.queries.examples.de": lambda d: _query(d)["examples"]["de"].append("Alles?"),
    "spec.assistant.queries.examples.en": lambda d: _query(d)["examples"].update(en=["All?"]),
    "spec.assistant.queries.source.view": lambda d: _query(d).update(source={"view": "sales"}),
    "spec.assistant.queries.source.table": lambda d: _query(_second_table(d)).update(
        source={"table": "notes"}, columns=["a"]
    ),
    "spec.assistant.queries.params.from_claim": lambda d: _query(d).update(
        params={"customer": {"from_claim": "sub"}}
    ),
    "spec.assistant.queries.params.value": lambda d: _query(d).update(
        params={"customer": {"value": "a"}}
    ),
    "spec.assistant.queries.params.from_input": _with_input(),
    "spec.assistant.queries.columns": lambda d: _query(d)["columns"].append("done_at"),
    "spec.assistant.queries.max_rows": lambda d: _query(d).update(max_rows=50),
}
#: Parts of an assistant query. It is compared as a whole (``previous == query``).
QUERY_PARTS = ("spec.assistant.queries.inputs.", "spec.assistant.queries.group_summary.")


def _models(annotation: Any) -> list[type[BaseModel]]:
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return [annotation]
    return [m for part in typing.get_args(annotation) for m in _models(part)]


def _fields(model: type[BaseModel], prefix: str = "") -> set[str]:
    found: set[str] = set()
    for name, field in model.model_fields.items():
        path = f"{prefix}{name}"
        parts = _models(field.annotation)
        if not parts:
            found.add(path)
        for part in parts:
            found |= _fields(part, f"{path}{f'<{part.__name__}>' if len(parts) > 1 else ''}.")
    return found


def test_every_field_is_classified() -> None:
    known = set(NOT_COMPARED) | set(COMPARED)
    fields = {f for f in _fields(Manifest) if not f.startswith(QUERY_PARTS)}
    assert fields - known == set(), "decide whether a change of these fields needs a review"
    assert known - fields == set(), "these fields are gone"


@pytest.mark.parametrize("path", sorted(COMPARED))
def test_a_change_of_a_compared_field_needs_a_review(path: str) -> None:
    changed = copy.deepcopy(BASE)
    COMPARED[path](changed)
    old, new = (ReleaseSnapshot(manifest_from_mapping(d)) for d in (BASE, changed))
    if path == "spec.llm.system_prompts":
        # The paths alone say nothing; the content of the named files is compared.
        new = ReleaseSnapshot(new.manifest, prompt_digests={"p.md": "1"})
    assert capability_diff(old, new).requires_review


def test_nothing_changed_needs_no_review() -> None:
    old, new = (ReleaseSnapshot(manifest_from_mapping(copy.deepcopy(BASE))) for _ in range(2))
    assert not capability_diff(old, new).requires_review


# ------------------------------------------------------------ the screens file

#: Blocks whose fields reach further than the page: storing, handing over, reading, assigning.
REACHING = ("FormBlock", "DocumentBlock", "DocumentCheck", "DocumentLimits")
#: Fields of these blocks, and why a change of them needs no review.
LOOKS = {
    *(f"{b}.{f}" for b in ("FormBlock", "DocumentBlock") for f in ("id", "type", "width", "title")),
    *(f"{b}.submitLabel" for b in ("FormBlock", "DocumentBlock")),
    *(f"{b}.successMessage" for b in ("FormBlock", "DocumentBlock")),
    "FormBlock.fields",  # what a person types into columns the table declares
    "FormBlock.table",  # the right to write a table is a permission of the manifest
    "FormBlock.clearAfterSubmit",
    "FormBlock.offline",  # derived into spec.offline, compared there
    "DocumentLimits.title",
}
#: Everything else has a change here that the diff must show.
SCREEN_CHANGES: dict[str, dict[str, Any]] = {
    "FormBlock.process": {"process": {"target": "approval", "fields": [], "link": "url"}},
    "DocumentBlock.process": {"process": {"target": "approval", "fields": [], "link": "url"}},
    "DocumentBlock.model": {"model": "other"},
    "DocumentBlock.table": {"table": "notes"},
    "DocumentBlock.fields": {"fields": [{"column": "customer"}, {"column": "phone"}]},
    "DocumentBlock.input": {"input": "both"},
    "DocumentBlock.maxPages": {"maxPages": 8},
    "DocumentBlock.pageColumn": {"pageColumn": "page"},
    "DocumentBlock.morePageColumns": {"morePageColumns": ["page"]},
    "DocumentBlock.textColumn": {"textColumn": "copied"},
    "DocumentBlock.checks": {"checks": [{"kind": "hazardous_waste"}]},
    "DocumentBlock.limits": {"limits": {"rules": []}},
    "DocumentCheck.kind": {"checks": [{"kind": "hazardous_waste"}]},
    "DocumentCheck.resultColumn": {"checks": [{"kind": "dangerous_goods", "resultColumn": "r"}]},
    "DocumentCheck.signsColumn": {"checks": [{"kind": "dangerous_goods", "signsColumn": "r"}]},
    "DocumentCheck.articles": {
        "checks": [
            {
                "kind": "dangerous_goods",
                "articles": {"table": "a", "articleColumn": "b", "unColumn": "c"},
            }
        ]
    },
    "DocumentLimits.rules": {"limits": {"rules": []}},
    "DocumentLimits.resultColumn": {"limits": {"rules": [], "resultColumn": "r"}},
    "DocumentLimits.reasonColumn": {"limits": {"rules": [], "reasonColumn": "r"}},
}


def _screens(**changes: Any) -> bytes:
    kind = "form" if changes.pop("form", False) else "document"
    block = {"id": "b", "type": kind, "table": "orders", "fields": [{"column": "customer"}]}
    if kind == "document":
        block |= {"model": "vision", "checks": [{"kind": "dangerous_goods"}]}
    screen = {"id": "main", "title": "Main", "blocks": [{**block, **changes}]}
    return json.dumps({"version": 1, "screens": [screen]}).encode()


def test_every_field_of_a_reaching_block_is_classified() -> None:
    schema = screens_json_schema()["$defs"]
    fields = {f"{name}.{field}" for name in REACHING for field in schema[name]["properties"]}
    assert fields - LOOKS - set(SCREEN_CHANGES) == set(), "decide whether this needs a review"
    assert (LOOKS | set(SCREEN_CHANGES)) - fields == set(), "these fields are gone"


@pytest.mark.parametrize("path", sorted(SCREEN_CHANGES))
def test_a_change_of_a_reaching_block_needs_a_review(path: str) -> None:
    form = path.startswith("FormBlock.")
    manifest = manifest_from_mapping(BASE)
    old, new = (
        ReleaseSnapshot(manifest, screen_facts=reviewed_screen_facts(content))
        for content in (_screens(form=form), _screens(form=form, **SCREEN_CHANGES[path]))
    )
    diff = capability_diff(old, new)
    assert diff.requires_review
    assert diff.max_tier is not RiskTier.G


def test_a_dropped_check_and_a_dropped_confirmation_rate_like_the_table() -> None:
    manifest = manifest_from_mapping(BASE)
    old = ReleaseSnapshot(manifest, screen_facts=reviewed_screen_facts(_screens()))
    without = json.loads(_screens())
    del without["screens"][0]["blocks"][0]["checks"]
    facts = reviewed_screen_facts(json.dumps(without).encode())
    (change,) = capability_diff(old, ReleaseSnapshot(manifest, screen_facts=facts)).changes
    assert (change.subject, change.op.value, change.tier) == (
        "b:dangerous_goods",
        "removed",
        RiskTier.T,
    )
    fewer = copy.deepcopy(BASE)
    del _table(fewer)["assignment"]
    del _table(fewer)["grants"][0]["assign"]
    found = capability_diff(
        ReleaseSnapshot(manifest), ReleaseSnapshot(manifest_from_mapping(fewer))
    ).changes
    (gone,) = [c for c in found if c.subject == "orders:assignee"]
    assert (gone.op.value, gone.tier) == ("removed", RiskTier.T)
