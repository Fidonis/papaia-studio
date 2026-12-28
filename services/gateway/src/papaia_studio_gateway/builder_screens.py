"""Describe -> block app: the builder writes ``app.screens.json`` (ADR-0058).

The model gets the screens JSON Schema, worked examples, the current screens
(for changes such as "add a column" or "make it bigger for gloves") and the
data sources the author may use, typed and with synthetic sample rows. It
answers with the screens document alone, constrained to the schema where the
backend supports it. Then the platform takes over; nothing of the answer is
trusted:

1. the document is validated (schema and the rules beyond it); on errors
   the model gets one repair round with the validation messages;
2. every data view a source names must be one the author may request (the
   same author-ceiling check as for the code chat); an unknown or forbidden
   view is replaced by an allowed view of the same normalised name or
   dropped together with the blocks that read it, and fields a view does not
   return are removed, with the filter fields, value formats and voice commands
   that lose their data; the summary says so; a tool source survives only for
   a read-only tool the author may request (ADR-0070), and a process start or
   a list of requests only for a flow target the app already uses or the
   author may request (ADR-0095);
3. the manifest is **derived** from the screens in Python
   (:func:`papaia_studio_core.screens.derive_manifest_spec`) and merged into
   the draft's manifest, so the permissions are exactly what the blocks use;
4. ``governance`` (tier, reasons, approvers) comes from the core risk
   classification of that manifest, never from the model;
5. the summary is written here from the difference between the old and the
   new document, so it describes what really changed.
"""

from __future__ import annotations

import copy
import json
import re
import secrets
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Final

from papaia_studio_core.approvals import (
    ApprovalEntry,
    ApprovalRules,
    effective_requirement,
    facts_from_manifest,
)
from papaia_studio_core.catalog import CatalogView
from papaia_studio_core.manifest import ManifestError, manifest_from_mapping
from papaia_studio_core.presets import Preset
from papaia_studio_core.principal import Principal
from papaia_studio_core.risk import ApproverRole, RiskTier, TriggerCode, classify
from papaia_studio_core.scopes import format_scope, scopes_from_manifest
from papaia_studio_core.screens import (
    apply_manifest_spec,
    derive_manifest_spec,
    is_valid,
    validate_screens,
)
from papaia_studio_gateway.builder import (
    DATA_RULE,
    Backend,
    BuilderError,
    BuilderService,
    BuilderTruncatedError,
    beyond_ceiling,
    block,
    extract_json,
)
from papaia_studio_gateway.builder_grounding import Grounding
from papaia_studio_gateway.builder_prompt import screens_response_schema, screens_system_prompt
from papaia_studio_gateway.controlplane import PolicyBundle

__all__ = [
    "ScreensInvalidError",
    "ScreensOutcome",
    "build_screens",
    "default_manifest",
    "governance",
    "summarize",
]

MAX_DESCRIPTION_CHARS = 4_000
_VALIDATION_REPAIRS: Final = 1
_MAX_LISTED = 3

_TRIGGERS: Final[dict[TriggerCode, tuple[str, str]]] = {
    TriggerCode.CLASS_PARTNER_CONTACT: (
        "uses contact data of business partners",
        "nutzt Kontaktdaten von Geschäftspartnern",
    ),
    TriggerCode.REACH_TEAM: ("is shared with a team", "wird mit einem Team geteilt"),
    TriggerCode.CLASS_PERSONAL: ("holds personal data", "enthält personenbezogene Daten"),
    TriggerCode.CLASS_CONFIDENTIAL: ("uses confidential data", "nutzt vertrauliche Daten"),
    TriggerCode.WRITE_ACCESS: ("changes data in another system", "ändert Daten in einem System"),
    TriggerCode.EGRESS: ("sends data out", "sendet Daten nach außen"),
    TriggerCode.LLM_WITH_DATA: ("gives data to a language model", "gibt Daten an ein Sprachmodell"),
    TriggerCode.REACH_ORG: ("is shared with the whole organisation", "wird mit allen geteilt"),
    TriggerCode.REACH_THRESHOLD: ("reaches many people", "erreicht viele Personen"),
    TriggerCode.BEYOND_AUTHOR_RIGHTS: (
        "uses data you cannot open yourself",
        "nutzt Daten, die Sie selbst nicht öffnen dürfen",
    ),
    TriggerCode.LEGACY_PASSTHROUGH: (
        "uses a connector with a legacy sign-in",
        "nutzt eine Verbindung mit alter Anmeldung",
    ),
    TriggerCode.CLASS_EMPLOYEE: ("uses employee data", "nutzt Beschäftigtendaten"),
    TriggerCode.CLASS_SPECIAL: (
        "uses special categories of personal data",
        "nutzt besondere Kategorien personenbezogener Daten",
    ),
    TriggerCode.CLASS_PROFESSIONAL_SECRET: (
        "uses data under professional secrecy",
        "nutzt Daten unter Berufsgeheimnis",
    ),
    TriggerCode.LLM_WRITE_TOOLS: (
        "lets a language model change data",
        "lässt ein Sprachmodell Daten ändern",
    ),
    TriggerCode.REPORT_RELEVANT: ("feeds official reports", "fließt in Berichte ein"),
    TriggerCode.UNKNOWN_RESOURCE: (
        "names a data source the catalog does not know",
        "nennt eine Datenquelle, die der Katalog nicht kennt",
    ),
}
_ROLES: Final[dict[ApproverRole, tuple[str, str]]] = {
    ApproverRole.TEAM_REVIEWER: ("a team reviewer", "eine Prüferin oder ein Prüfer im Team"),
    ApproverRole.DATA_OWNER: ("the data owner", "die Datenverantwortlichen"),
    ApproverRole.ISO: ("information security", "die Informationssicherheit"),
    ApproverRole.DPO: ("data protection", "der Datenschutz"),
    ApproverRole.WORKS_COUNCIL: ("the works council", "der Betriebsrat"),
    ApproverRole.PEER: ("a colleague", "eine Kollegin oder ein Kollege"),
}
_BLOCK_NAMES: Final[dict[str, tuple[str, str]]] = {
    "heading": ("heading", "Überschrift"),
    "text": ("text", "Text"),
    "kpi": ("key figure", "Kennzahl"),
    "chart": ("chart", "Diagramm"),
    "table": ("table", "Tabelle"),
    "form": ("form", "Formular"),
    "checklist": ("checklist", "Checkliste"),
    "custom": ("custom block", "eigener Baustein"),
    "documents": ("document list", "Dokumentliste"),
    "page": ("page", "Seite"),
    "ask": ("question box", "Fragefeld"),
    "workflow": ("process start", "Prozessstart"),
    "filter": ("filter", "Filter"),
    "status": ("status list", "Statusliste"),
    "requests": ("list of own requests", "Liste der eigenen Anträge"),
    "document": ("document reader", "Dokument-Auslesen"),
    "assignments": ("list of assigned entries", "Liste zugewiesener Einträge"),
}


class ScreensInvalidError(BuilderError):
    """The model's screens stayed invalid after the repair round."""


@dataclass(slots=True)
class ScreensOutcome:
    """Result of one "describe -> block app" request."""

    screens: dict[str, Any]
    summary: str
    governance: dict[str, Any]
    manifest_spec: dict[str, Any]
    #: What the platform changed in the model's answer (dropped views, fields).
    notes: list[str] = field(default_factory=list)
    warnings: list[dict[str, str]] = field(default_factory=list)
    repair_rounds: int = 0


def _de(locale: str) -> bool:
    return locale.lower().startswith("de")


def _t(pair: tuple[str, str], locale: str) -> str:
    return pair[1] if _de(locale) else pair[0]


def default_manifest(screens: Mapping[str, Any]) -> dict[str, Any]:
    """Metadata for a block app without a draft yet (the settings form edits it later)."""
    title = str(screens.get("screens", [{}])[0].get("title") or "Block app")[:120]
    return {
        "apiVersion": "papaia-studio/v1",
        "kind": "App",
        "metadata": {"slug": "block-app", "name": title, "team": "team", "purpose": title},
        "spec": {"runtime": "static", "entry": "index.html", "visibility": {"reach": "private"}},
    }


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _drop_source(document: dict[str, Any], key: str) -> int:
    """Remove source ``key`` and every block reading it; returns the number of blocks."""
    document.get("sources", {}).pop(key, None)
    removed = 0
    for screen in document.get("screens", []):
        kept = []
        for item in screen.get("blocks", []):
            if item.get("source") == key:
                removed += 1
                continue
            if item.get("type") == "custom" and key in item.get("sources", []):
                item["sources"] = [s for s in item["sources"] if s != key]
            kept.append(item)
        screen["blocks"] = kept
    return removed


def _known_fields(view: Mapping[str, Any]) -> set[str]:
    return {str(c["name"]) for c in view.get("columns", [])}


#: Declared column types a period can use; months come as ``2026-05``.
_PERIOD_TYPES: Final = frozenset({"date", "datetime", "timestamp", "month"})
#: Fields without which a block shows nothing.
_NEEDED: Final = ("field", "x", "y", "labelField", "valueField")


def _not_periods(view: Mapping[str, Any]) -> set[str]:
    """Columns whose **declared** type is no date; an inferred type proves nothing."""
    return {
        str(c["name"])
        for c in view.get("columns", [])
        if not c.get("type_inferred") and c.get("type") and c["type"] not in _PERIOD_TYPES
    }


def _trim_block(
    item: dict[str, Any], view: Mapping[str, Any], known: set[str], locale: str
) -> list[str]:
    """Take out the optional parts of a block that ``view`` has no (date) field for."""
    label = _label(item, locale)
    no_period = _not_periods(view)
    notes: list[str] = []

    def drop(part: str, english: str, german: str) -> None:
        item.pop(part)
        notes.append(
            f"{german} bei {label} entfernt: {view['view']!r} liefert dafür kein passendes Feld."
            if _de(locale)
            else f"Removed the {english} of {label}: {view['view']!r} has no suitable field."
        )

    for part, english, german in (
        ("compare", "comparison", "Vergleich"),
        ("spark", "trend line", "Verlaufslinie"),
    ):
        if part in item and (item[part]["field"] not in known or item[part]["field"] in no_period):
            drop(part, english, german)
    if "series" in item and item["series"] not in known:
        drop("series", "data sets", "Datenreihen")
    if "dateGroup" in item and item.get("x") in no_period:
        drop("dateGroup", "grouping by period", "Gruppierung nach Zeitraum")
    return notes


def _check_fields(
    document: dict[str, Any], key: str, view: Mapping[str, Any], locale: str
) -> list[str]:
    """Remove references to fields a view does not return (when its columns are known)."""
    known = _known_fields(view)
    if not known:
        return []
    notes: list[str] = []
    for screen in document.get("screens", []):
        kept = []
        for item in screen.get("blocks", []):
            if item.get("source") != key:
                kept.append(item)
                continue
            if item.get("type") == "table" and "columns" in item:
                columns = [c for c in item["columns"] if c.get("field") in known]
                if len(columns) != len(item["columns"]):
                    notes.append(
                        f"Spalten ohne Daten in {view['view']!r} entfernt."
                        if _de(locale)
                        else f"Removed columns that {view['view']!r} does not return."
                    )
                if columns:
                    item["columns"] = columns
                else:
                    item.pop("columns")
            refs = [item.get(k) for k in _NEEDED if item.get(k) is not None]
            if any(ref not in known for ref in refs):
                notes.append(
                    f"Baustein {item.get('id')!r} entfernt: "
                    f"{view['view']!r} liefert das Feld nicht."
                    if _de(locale)
                    else f"Removed block {item.get('id')!r}: {view['view']!r} has no such field."
                )
                continue
            notes.extend(_trim_block(item, view, known, locale))
            kept.append(item)
        screen["blocks"] = kept
    return notes


def _fields_of(
    document: Mapping[str, Any], blocks: Sequence[Mapping[str, Any]], grounding: Grounding
) -> set[str] | None:
    """Fields of the rows ``blocks`` show; ``None`` when one source does not tell its fields."""
    sources = document.get("sources") or {}
    tables = {t["name"]: {"id", *(c["name"] for c in t["columns"])} for t in _tables(document)}
    fields: set[str] = set()
    for item in blocks:
        for key in [item["source"]] if "source" in item else item.get("sources", []):
            source = sources.get(key) or {}
            if source.get("kind") == "table":
                fields |= tables.get(source["table"], set())
                continue
            view = grounding.allowed_views.get(str(source.get("view")))
            known = _known_fields(view) if view is not None else set()
            if not known:
                return None
            fields |= known
    return fields


def _tables(document: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return list(document.get("tables") or [])


def _check_filters(document: dict[str, Any], grounding: Grounding, locale: str) -> list[str]:
    """Drop filter fields that no row of their screen has, and filters left without a field."""
    notes: list[str] = []
    for screen in document.get("screens", []):
        fields = _fields_of(document, screen.get("blocks", []), grounding)
        if fields is None:
            continue
        kept = []
        for item in screen.get("blocks", []):
            if item.get("type") == "filter":
                gone = [f["field"] for f in item["fields"] if f["field"] not in fields]
                item["fields"] = [f for f in item["fields"] if f["field"] in fields]
                if gone:
                    names = ", ".join(repr(g) for g in gone)
                    notes.append(
                        f"Filter {names} entfernt: Auf der Seite gibt es dazu keine Daten."
                        if _de(locale)
                        else f"Removed the filter {names}: the screen has no data for it."
                    )
                if not item["fields"]:
                    continue
            kept.append(item)
        screen["blocks"] = kept
    return notes


def _check_formats(document: dict[str, Any], grounding: Grounding) -> None:
    """Drop the formats of fields that are gone; the note about the field says enough."""
    formats = document.get("formats")
    if not formats:
        return
    fields = _fields_of(document, list(_blocks(document).values()), grounding)
    if fields is None:
        return
    fields |= {str(c["name"]) for t in _tables(document) for c in t["columns"]}
    kept = {name: entry for name, entry in formats.items() if name in fields}
    if kept:
        document["formats"] = kept
    else:
        document.pop("formats")


def _command_holds(action: Mapping[str, Any], blocks: Mapping[str, Mapping[str, Any]]) -> bool:
    if action["kind"] == "filter":
        fields = (blocks.get(str(action["filter"])) or {}).get("fields", [])
        return any(f.get("field") == action["field"] for f in fields)
    return action["kind"] not in {"read", "fill"} or str(action["block"]) in blocks


def _check_commands(document: dict[str, Any], locale: str) -> list[str]:
    """Drop voice commands whose block or filter field was removed above."""
    voice = document.get("voice") or {}
    commands = voice.get("commands") or []
    blocks = _blocks(document)
    kept = [c for c in commands if _command_holds(c["action"], blocks)]
    if len(kept) == len(commands):
        return []
    voice["commands"] = kept
    removed = len(commands) - len(kept)
    return [
        f"{removed} Sprachbefehl(e) entfernt, deren Baustein es nicht mehr gibt."
        if _de(locale)
        else f"Removed {removed} voice command(s) whose block is gone."
    ]


def _check_tool(
    document: dict[str, Any],
    key: str,
    source: Mapping[str, Any],
    grounding: Grounding,
    locale: str,
) -> list[str]:
    """Keep a tool source only for a read-only tool the author may request."""
    name = f"{source.get('connector')}/{source.get('tool')}"
    if name in grounding.allowed_tools:
        return []
    removed = _drop_source(document, key)
    return [
        f"Das Werkzeug {name!r} steht Ihnen für Bausteine nicht zur Verfügung; "
        f"{removed} Baustein(e) entfernt."
        if _de(locale)
        else f"The tool {name!r} is not available to you for blocks; removed {removed} block(s)."
    ]


def _flow_targets(document: Mapping[str, Any] | None) -> set[str]:
    blocks = _blocks(document or {}).values()
    return {
        str(b["target"] if b.get("type") in {"workflow", "requests"} else b["process"]["target"])
        for b in blocks
        if b.get("type") in {"workflow", "requests"} or "process" in b
    }


def _check_processes(
    document: dict[str, Any], grounding: Grounding, known: set[str], locale: str
) -> list[str]:
    """Keep process blocks only for a target the app uses already or the author may request."""
    allowed = known | set(grounding.allowed_processes)
    gone = sorted(_flow_targets(document) - allowed)
    if not gone:
        return []
    for screen in document.get("screens", []):
        screen["blocks"] = [
            b
            for b in screen.get("blocks", [])
            if b.get("type") not in {"workflow", "requests"} or b["target"] in allowed
        ]
        for form in screen["blocks"]:
            # The form stays: it saves its entries, only the hand-over goes.
            if "process" in form and form["process"]["target"] not in allowed:
                del form["process"]
    names = ", ".join(repr(name) for name in gone)
    return [
        f"Der Ablauf {names} steht für Apps nicht zur Verfügung; der Baustein wurde entfernt. "
        "Fügen Sie „Ablauf starten“ im Baukasten hinzu und wählen Sie dort einen Ablauf."
        if _de(locale)
        else f"The process {names} is not available to apps; its block was removed. "
        "Add “Start process” in the builder and choose a process there."
    ]


def _image_models(document: Mapping[str, Any] | None) -> set[str]:
    blocks = _blocks(document or {}).values()
    return {str(b["model"]) for b in blocks if b.get("type") == "document"}


def _check_image_models(
    document: dict[str, Any], grounding: Grounding, known: set[str], locale: str
) -> list[str]:
    """Keep document blocks only for a model that reads images (ADR-0103).

    With exactly one such model a wrong name is corrected; otherwise the block goes.
    """
    allowed = known | set(grounding.image_models)
    wrong = sorted(_image_models(document) - allowed)
    if not wrong:
        return []
    names = ", ".join(repr(name) for name in wrong)
    if len(grounding.image_models) == 1:
        (only,) = grounding.image_models
        for screen in document.get("screens", []):
            for block in screen.get("blocks", []):
                if block.get("type") == "document" and block["model"] in wrong:
                    block["model"] = only
        return [
            f"Das Modell {names} liest keine Bilder; verwendet wird {only!r}."
            if _de(locale)
            else f"The model {names} does not read images; {only!r} is used."
        ]
    for screen in document.get("screens", []):
        screen["blocks"] = [
            b
            for b in screen.get("blocks", [])
            if b.get("type") != "document" or b["model"] in allowed
        ]
    return [
        f"Das Modell {names} liest keine Bilder; der Baustein zum Auslesen wurde entfernt. "
        "Fügen Sie ihn im Baukasten hinzu, sobald die Verwaltung ein Modell dafür eingerichtet hat."
        if _de(locale)
        else f"The model {names} does not read images; the block that reads documents was "
        "removed. Add it in the builder once the administration has set up such a model."
    ]


def check_sources(
    document: dict[str, Any],
    grounding: Grounding,
    locale: str,
    current: Mapping[str, Any] | None = None,
) -> tuple[dict[str, Any], list[str]]:
    """Keep only views and tools the author may request; never trust a name from the model."""
    result = copy.deepcopy(document)
    notes: list[str] = []
    allowed = grounding.allowed_views
    by_norm = {_norm(name): name for name in allowed}
    for key, source in list(result.get("sources", {}).items()):
        if source.get("kind") == "tool":
            notes.extend(_check_tool(result, key, source, grounding, locale))
            continue
        if source.get("kind") != "view":
            continue
        name = str(source.get("view"))
        if name not in allowed:
            replacement = by_norm.get(_norm(name))
            if replacement is not None:
                source["view"] = replacement
                notes.append(
                    f"Datensicht {name!r} heißt {replacement!r}; korrigiert."
                    if _de(locale)
                    else f"Data view {name!r} is called {replacement!r}; corrected."
                )
                name = replacement
            else:
                removed = _drop_source(result, key)
                why = grounding.unavailable_views.get(name)
                if why == "qualification_required":
                    why_text = (
                        " (dafür fehlt Ihnen noch eine Qualifikation)"
                        if _de(locale)
                        else " (it needs a qualification you do not have yet)"
                    )
                else:
                    why_text = ""
                notes.append(
                    f"Die Datensicht {name!r} steht Ihnen nicht zur Verfügung{why_text}; "
                    f"{removed} Baustein(e) entfernt."
                    if _de(locale)
                    else f"The data view {name!r} is not available to you{why_text}; "
                    f"removed {removed} block(s)."
                )
                continue
        notes.extend(_check_fields(result, key, allowed[name], locale))
    notes.extend(_check_processes(result, grounding, _flow_targets(current), locale))
    notes.extend(_check_image_models(result, grounding, _image_models(current), locale))
    notes.extend(_check_filters(result, grounding, locale))
    _check_formats(result, grounding)
    notes.extend(_check_commands(result, locale))
    return result, list(dict.fromkeys(notes))


@dataclass(frozen=True, slots=True)
class Approvals:
    """The administrators' approval rules and what their conditions need (ADR-0109)."""

    rules: ApprovalRules | None = None
    #: Data view to the data source behind it.
    view_sources: Mapping[str, str] = field(default_factory=dict)

    @classmethod
    def of(cls, bundle: PolicyBundle) -> Approvals:
        """From the tenant's policy bundle."""
        return cls(bundle.parsed_rules(), {v.name: v.source for v in bundle.views})


def _entry_text(entry: ApprovalEntry, locale: str) -> str:
    """The alternatives of one entry in words: "A or B"."""
    lang = "de" if _de(locale) else "en"
    names = [
        _t(_ROLES[ApproverRole(a.id)], locale)
        if a.kind == "role"
        else (a.id if a.label is None else getattr(a.label, lang))
        for a in entry.alternatives
    ]
    return (" oder " if _de(locale) else " or ").join(names)


def governance(
    manifest: Mapping[str, Any],
    *,
    catalog: CatalogView,
    author: Principal,
    preset: Preset,
    now: datetime,
    locale: str,
    approvals: Approvals | None = None,
) -> dict[str, Any]:
    """What publishing would need: tier, plain reasons and approvers (core risk logic)."""
    approvals = approvals or Approvals()
    model = manifest_from_mapping(manifest)
    assessment = classify(model, catalog, author, preset=preset)
    reasons = [
        ("Die App " if _de(locale) else "The app ") + _t(_TRIGGERS[t.code], locale)
        for t in assessment.triggers
        if t.code in _TRIGGERS
    ]
    reasons = list(dict.fromkeys(reasons))
    context = preset.author_context(now)
    for scope in sorted(scopes_from_manifest(model), key=format_scope):
        reason = beyond_ceiling(scope, author, catalog, context, model)
        if reason is not None:
            reasons.append(
                f"Sie dürfen {format_scope(scope)} noch nicht selbst anfordern ({reason})."
                if _de(locale)
                else f"You may not request {format_scope(scope)} yourself yet ({reason})."
            )
    if not reasons:
        reasons.append(
            "Privat und nur mit internen Daten: ohne Prüfung nutzbar."
            if _de(locale)
            else "Private and internal data only: usable without review."
        )
    result: dict[str, Any] = {
        "tier": assessment.tier.value,
        "reasons": reasons,
        "data_class": assessment.data_class.value,
    }
    needed = effective_requirement(
        assessment,
        preset,
        approvals.rules,
        facts_from_manifest(model, approvals.view_sources),
    )
    if needed.entries:
        joiner = " und " if _de(locale) else " and "
        result["approver"] = joiner.join(_entry_text(e, locale) for e in needed.entries)
    elif assessment.tier is not RiskTier.G:
        reasons.append(
            "Nach den Freigaberegeln muss niemand diese App freigeben."
            if _de(locale)
            else "The approval rules ask nobody to approve this app."
        )
    if assessment.blocked:
        result["blocked"] = True
    return result


def _blocks(document: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    return {
        str(b.get("id")): b
        for screen in document.get("screens") or []
        for b in screen.get("blocks") or []
    }


def _label(item: Mapping[str, Any], locale: str) -> str:
    kind = _t(_BLOCK_NAMES.get(str(item.get("type")), ("block", "Baustein")), locale)
    title = item.get("title") or item.get("label") or item.get("text")
    return (
        f"{kind} „{title}“" if title and _de(locale) else (f"{kind} '{title}'" if title else kind)
    )


def _listing(items: Sequence[str], locale: str) -> str:
    shown = list(items[:_MAX_LISTED])
    more = len(items) - len(shown)
    if more > 0:
        shown.append(f"{more} weitere" if _de(locale) else f"{more} more")
    return ", ".join(shown)


#: Sections of the document that change what kind of app it is.
_SECTIONS: Final[dict[str, tuple[str, str]]] = {
    "display": (
        "It only shows data and suits a screen on the wall",
        "Sie zeigt nur an und eignet sich für einen Bildschirm an der Wand",
    ),
    "voice": (
        "It can be operated by voice or typed commands",
        "Sie lässt sich mit gesprochenen oder getippten Befehlen bedienen",
    ),
}
_SECTION_NAMES: Final[dict[str, tuple[str, str]]] = {
    "display": ("display view", "Anzeige"),
    "voice": ("voice commands", "Sprachbefehle"),
}


def _section_changes(
    before: Mapping[str, Any], after: Mapping[str, Any], locale: str
) -> list[tuple[str, str]]:
    """``(what happened, section)`` for ``display`` and ``voice``."""
    words = {
        "added": ("added ", "neu: "),
        "removed": ("removed ", "entfernt: "),
        "changed": ("changed ", "geändert: "),
    }
    changes = []
    for key, name in _SECTION_NAMES.items():
        old, new = before.get(key), after.get(key)
        if old == new:
            continue
        what = "added" if old is None else "removed" if new is None else "changed"
        changes.append((_t(words[what], locale), _t(name, locale)))
    return changes


def summarize(before: Mapping[str, Any] | None, after: Mapping[str, Any], locale: str) -> str:
    """One or two plain sentences of what was built or changed."""
    de = _de(locale)
    new_blocks = _blocks(after)
    views = sorted(
        {
            str(s["view"]) if s.get("kind") == "view" else f"{s['connector']}/{s['tool']}"
            for s in (after.get("sources") or {}).values()
            if s.get("kind") in ("view", "tool")
        }
    )
    tables = [str(t["name"]) for t in after.get("tables") or []]
    if before is None:
        counts: dict[str, int] = {}
        for item in new_blocks.values():
            name = _t(_BLOCK_NAMES.get(str(item.get("type")), ("block", "Baustein")), locale)
            counts[name] = counts.get(name, 0) + 1
        kinds = _listing([f"{n}× {k}" for k, n in counts.items()], locale)
        screens = len(after.get("screens") or [])
        first = (
            f"Block-App mit {screens} Seite(n) gebaut: {kinds}."
            if de
            else f"Built a block app with {screens} screen(s): {kinds}."
        )
        data: list[str] = []
        if views:
            data.append(("Daten aus: " if de else "Data from: ") + ", ".join(views))
        if tables:
            data.append(("eigene Tabelle(n): " if de else "own table(s): ") + ", ".join(tables))
        sentences = [first]
        if data:
            sentence = "; ".join(data)
            sentences.append(f"{sentence[0].upper()}{sentence[1:]}.")
        sentences += [f"{_t(text, locale)}." for key, text in _SECTIONS.items() if key in after]
        return " ".join(sentences)
    old_blocks = _blocks(before)
    added = [_label(b, locale) for k, b in new_blocks.items() if k not in old_blocks]
    removed = [_label(b, locale) for k, b in old_blocks.items() if k not in new_blocks]
    changed = [
        _label(b, locale)
        for k, b in new_blocks.items()
        if k in old_blocks
        and json.dumps(b, sort_keys=True) != json.dumps(old_blocks[k], sort_keys=True)
    ]
    old_tables = {str(t["name"]): t for t in before.get("tables") or []}
    table_changes = [
        str(t["name"])
        for t in after.get("tables") or []
        if json.dumps(t, sort_keys=True)
        != json.dumps(old_tables.get(str(t["name"])), sort_keys=True)
    ]
    old_modes = {s.get("id"): s.get("mode", "normal") for s in before.get("screens") or []}
    mode_changes = [
        str(s.get("title"))
        for s in after.get("screens") or []
        if s.get("id") in old_modes and s.get("mode", "normal") != old_modes[s.get("id")]
    ]
    parts: list[str] = []
    if added:
        parts.append(("neu: " if de else "added ") + _listing(added, locale))
    if changed:
        parts.append(("geändert: " if de else "changed ") + _listing(changed, locale))
    if removed:
        parts.append(("entfernt: " if de else "removed ") + _listing(removed, locale))
    if table_changes:
        parts.append(("Tabelle " if de else "table ") + _listing(table_changes, locale))
    if mode_changes:
        parts.append(
            ("Hallenmodus geändert: " if de else "shop-floor mode changed: ")
            + _listing(mode_changes, locale)
        )
    parts += [what + name for what, name in _section_changes(before, after, locale)]
    if not parts:
        return "Keine Änderung nötig." if de else "Nothing needed to change."
    text = "; ".join(parts)
    return (("Änderungen – " if de else "Updated: ") + text + ".")[:600]


def _messages(
    description: str,
    current: Mapping[str, Any] | None,
    grounding: Grounding,
) -> list[dict[str, str]]:
    nonce = secrets.token_hex(16)
    tools = list(grounding.allowed_tools.values())
    processes = grounding.allowed_processes
    sources: dict[str, Any] = {"views": list(grounding.allowed_views.values()), "tools": tools}
    if len(grounding.allowed_views) > len(grounding.views):
        # Describe the best matches in full, name the rest.
        described = {v["view"] for v in grounding.views}
        sources = {
            "tools": tools,
            "views": grounding.views,
            "other_views": [
                {"view": name, "columns": [c["name"] for c in v.get("columns", [])]}
                for name, v in grounding.allowed_views.items()
                if name not in described
            ],
        }
    if processes:
        sources["processes"] = [{"target": name} for name in processes]
    if grounding.image_models:
        sources["image models"] = [{"model": name} for name in grounding.image_models]
    parts = [
        DATA_RULE.format(nonce=nonce),
        block(
            nonce,
            "data sources you may use (sample_rows are invented)",
            json.dumps(sources, ensure_ascii=False),
        ),
    ]
    if current is not None:
        parts.append(
            block(nonce, "current app.screens.json", json.dumps(current, ensure_ascii=False))
        )
        task = "Change the current app as described. Answer with the complete new document."
    else:
        task = "Build a new block app as described. Answer with the complete document."
    return [
        {"role": "system", "content": screens_system_prompt()},
        {"role": "system", "content": "\n\n".join(parts)},
        {
            "role": "user",
            "content": f"{task}\n\nDescription: {description[:MAX_DESCRIPTION_CHARS]}",
        },
    ]


def _feedback(issues: Sequence[Mapping[str, str]]) -> str:
    lines = [f"- {i['path'] or '/'}: {i['message']} ({i['code']})" for i in issues[:20]]
    return (
        "The document is not valid:\n"
        + "\n".join(lines)
        + "\n\nAnswer again with the complete corrected app.screens.json and nothing else."
    )


async def build_screens(
    service: BuilderService,
    *,
    backend: Backend,
    description: str,
    current: Mapping[str, Any] | None,
    grounding: Grounding,
    manifest: Mapping[str, Any] | None,
    author: Principal,
    catalog: CatalogView,
    preset: Preset,
    now: datetime,
    locale: str,
    approvals: Approvals | None = None,
) -> ScreensOutcome:
    """Ask for screens, validate (one repair round), post-check, derive and classify."""
    messages = _messages(description, current, grounding)
    schema = ("app_screens", screens_response_schema(), False)
    rounds = 0
    while True:
        completion = await service.complete(messages, backend=backend, schema=schema)
        if completion.truncated:
            raise BuilderTruncatedError("screens answer was cut off at the token limit")
        document, _ = extract_json(completion.text)
        issues = (
            [i.to_dict() for i in validate_screens(document)]
            if document is not None
            else [{"code": "not_json", "path": "", "message": "Not a JSON object.",
                   "severity": "error"}]
        )  # fmt: skip
        errors = [i for i in issues if i["severity"] == "error"]
        if not errors:
            break
        if rounds >= _VALIDATION_REPAIRS:
            raise ScreensInvalidError(f"screens invalid after repair: {errors[0]['code']}")
        rounds += 1
        messages = [
            *messages,
            {"role": "assistant", "content": completion.text[:200_000]},
            {"role": "user", "content": _feedback(errors)},
        ]
    assert isinstance(document, dict)  # noqa: S101 - validated above
    checked, notes = check_sources(document, grounding, locale, current)
    final_issues = validate_screens(checked)
    if not is_valid(final_issues):
        raise ScreensInvalidError("screens invalid after removing unavailable sources")
    spec = derive_manifest_spec(checked)
    base = manifest if manifest is not None else default_manifest(checked)
    merged = apply_manifest_spec(base, spec)
    try:
        facts = governance(
            merged,
            catalog=catalog,
            author=author,
            preset=preset,
            now=now,
            locale=locale,
            approvals=approvals,
        )
    except (ManifestError, ValueError) as exc:
        raise BuilderError("derived manifest is not valid") from exc
    summary = summarize(current, checked, locale)
    if notes:
        summary = f"{summary} {' '.join(notes)}"
    return ScreensOutcome(
        screens=checked,
        summary=summary,
        governance=facts,
        manifest_spec=spec,
        notes=notes,
        warnings=[i.to_dict() for i in final_issues if i.severity == "warning"],
        repair_rounds=rounds,
    )
