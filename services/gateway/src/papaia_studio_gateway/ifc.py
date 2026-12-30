"""Information flow control: data labels, clearances and field masking (ADR-0020).

The core policy (:func:`papaia_studio_core.policy.evaluate`) decides whether one
*call* is allowed. That is not enough to stop data from leaving through an
app: an app that may read HR data and may write to a shared table could copy
the HR data into the table, where a colleague without HR rights reads it back.
Information flow control closes that gap by following the data instead of the
call:

* Every result an app receives carries a :class:`Label`: the highest data
  class of the returned fields plus the *reader clauses* of its sources (the
  ``required_groups`` of the connector tool or view that produced it).
* Each running app instance has a frame label (:mod:`papaia_studio_gateway.frames`)
  that is the join of every label it received. Labels only rise; transforming
  data inside the app cannot lower it, because the gateway never trusts the app
  to say what a value contains.
* Every sink checks the label: store rows are written with it and read back
  only by readers who satisfy it, LLM calls are routed by it, exports and
  egress compare it with the preset's rules.

A reader *satisfies* a label when their clearance is at least the label's
class and they hold at least one group of every reader clause (conjunctive
normal form: ``[[hr], [finance, controlling]]`` means "in hr AND in finance or
controlling"). Clauses come from the catalog only, never from the app.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from papaia_studio_core.classes import DataClass, parse_data_class
from papaia_studio_core.manifest import Manifest, ToolPermission, ViewPermission

__all__ = [
    "BOTTOM",
    "MODEL_OUTPUT",
    "IfcReason",
    "Label",
    "MaskResult",
    "app_ceiling_label",
    "classes_up_to",
    "clearance_of",
    "mask_rows",
    "mask_structured",
    "result_bound",
    "source_gate",
]


class IfcReason(StrEnum):
    """Reason codes of the information-flow layer (in addition to the core's).

    They appear in denial envelopes (``reason_codes``), in the decision log
    and in security events. Values are stable public identifiers.
    """

    #: Data of this class is above the reader's clearance.
    LABEL_ABOVE_CLEARANCE = "ifc_label_above_clearance"
    #: The reader does not hold a group the data's source requires.
    READER_GROUPS_MISSING = "ifc_reader_groups_missing"
    #: Store rows were withheld from a reader (visibility, not an error).
    ROWS_WITHHELD = "ifc_rows_withheld"
    #: Fields above the reader's clearance were removed from a result.
    FIELDS_MASKED = "ifc_fields_masked"
    #: The frame label is too high for the LLM model or route.
    LLM_LABEL = "ifc_llm_label"
    #: The label of the export is above the preset's export rule.
    EXPORT_LABEL = "ifc_export_label"
    #: The label is above what the egress channel or target may receive.
    EGRESS_LABEL = "ifc_egress_label"
    #: Group-restricted data cannot leave through an egress target.
    EGRESS_RESTRICTED = "ifc_egress_restricted"
    #: The egress target is not on the administrator's allowlist.
    EGRESS_TARGET = "ifc_egress_target"
    #: The frame token is unknown or expired.
    FRAME_UNKNOWN = "ifc_frame_unknown"
    #: The frame belongs to another session (replay of a stolen frame id).
    FRAME_FOREIGN_SESSION = "ifc_frame_foreign_session"
    #: The frame belongs to another app or release.
    FRAME_FOREIGN_RELEASE = "ifc_frame_foreign_release"
    #: Calls without a frame are disabled in this deployment.
    FRAME_REQUIRED = "ifc_frame_required"
    #: Arguments or parameters would carry the frame's data to a less protected source.
    TOOL_ARGUMENT_LABEL = "ifc_tool_argument_label"
    #: An update or delete would change rows readable below the frame label.
    STORE_WRITE_DOWN = "ifc_store_write_down"
    #: A write would label a row above what its own writer may read (nothing is stored).
    STORE_ABOVE_CLEARANCE = "ifc_store_above_clearance"
    #: The daily data volume of the user or app is used up.
    VOLUME_BUDGET = "volume_budget"
    #: The app was frozen automatically after a volume anomaly.
    VOLUME_FROZEN = "volume_frozen"


Clause = frozenset[str]


def _clauses(raw: Iterable[Iterable[str]]) -> frozenset[Clause]:
    """Normalise reader clauses; an empty clause would be unsatisfiable, so it is dropped
    only when it came from an empty ``required_groups`` (meaning "everyone")."""
    return frozenset(frozenset(str(g) for g in clause) for clause in raw if clause)


@dataclass(frozen=True, slots=True)
class Label:
    """A data label: class plus reader clauses (CNF over group names)."""

    data_class: DataClass = DataClass.PUBLIC
    readers: frozenset[Clause] = frozenset()
    #: The holder has received an answer of a language model (PLT-60). Model
    #: output is data, never an instruction: while this is set, every write,
    #: send or delete needs a confirmation of the person (``model_output_effect``).
    model: bool = False

    @classmethod
    def of_source(cls, data_class: DataClass, required_groups: Iterable[str] = ()) -> Label:
        """Label of data produced by one catalog source."""
        groups = frozenset(required_groups)
        return cls(data_class, frozenset({groups}) if groups else frozenset())

    def join(self, other: Label) -> Label:
        """Least upper bound: higher class, all clauses of both."""
        return Label(
            max(self.data_class, other.data_class),
            self.readers | other.readers,
            self.model or other.model,
        )

    def dominates(self, other: Label) -> bool:
        """``True`` when this label is at least as restrictive as ``other``."""
        return self.data_class >= other.data_class and other.readers <= self.readers

    def flows_to(self, destination: Label) -> bool:
        """``True`` when data labelled ``self`` may go to a place labelled ``destination``.

        The destination must be at least as sensitive, and everyone who can
        read the destination must also be allowed to read this data: every
        clause of ``self`` must be *implied* by a clause of the destination
        (a destination clause ``{hr}`` implies a data clause ``{hr, finance}``,
        because each ``hr`` member satisfies "hr or finance"). A destination
        without clauses is readable by everyone at its class, so it only
        accepts data without clauses.
        """
        if self.data_class > destination.data_class:
            return False
        return all(
            any(target <= clause for target in destination.readers) for clause in self.readers
        )

    def check_reader(self, clearance: DataClass, groups: frozenset[str]) -> IfcReason | None:
        """``None`` when a reader with ``clearance`` and ``groups`` may see the data."""
        if self.data_class > clearance:
            return IfcReason.LABEL_ABOVE_CLEARANCE
        if any(clause.isdisjoint(groups) for clause in self.readers):
            return IfcReason.READER_GROUPS_MISSING
        return None

    def readers_json(self) -> list[list[str]]:
        """Clauses as sorted lists (deterministic for storage and comparison)."""
        return sorted(sorted(clause) for clause in self.readers)

    def to_json(self) -> dict[str, Any]:
        """Wire and storage form."""
        result: dict[str, Any] = {"class": self.data_class.value, "readers": self.readers_json()}
        if self.model:
            result["model"] = True
        return result

    @classmethod
    def from_json(cls, value: Any) -> Label:
        """Parse a stored label; anything malformed becomes the most restrictive class.

        A corrupt label must never make data *more* visible, so unknown
        classes and broken clause lists fail towards ``professional_secret``.
        """
        if not isinstance(value, Mapping):
            return cls(DataClass.highest())
        readers = value.get("readers", [])
        if not isinstance(readers, list) or not all(
            isinstance(c, list) and all(isinstance(g, str) for g in c) for c in readers
        ):
            return cls(DataClass.highest())
        model = value.get("model", False)
        if not isinstance(model, bool):
            return cls(DataClass.highest(), model=True)
        return cls(parse_data_class(value.get("class")), _clauses(readers), model)

    def describe(self) -> str:
        """Short form for logs: ``employee[hr]``; group names are configuration, not people."""
        mark = "+model" if self.model else ""
        if not self.readers:
            return self.data_class.value + mark
        clauses = "|".join("+".join(c) for c in self.readers_json())
        return f"{self.data_class.value}[{clauses}]{mark}"


#: The label an answer of a language model adds to a frame (PLT-60).
MODEL_OUTPUT = Label(model=True)


BOTTOM = Label()


def classes_up_to(clearance: DataClass) -> list[str]:
    """Wire names of every class at or below ``clearance`` (for SQL filters)."""
    return [c.value for c in DataClass.ordered() if c <= clearance]


@dataclass(frozen=True, slots=True)
class ClearanceRule:
    """Explicit clearance: members of any of ``groups`` may see data up to ``max_class``."""

    groups: frozenset[str]
    max_class: DataClass


def clearance_of(
    groups: frozenset[str],
    *,
    baseline: DataClass,
    rules: Iterable[ClearanceRule] | None,
    sources: Iterable[tuple[DataClass, frozenset[str]]],
) -> DataClass:
    """The highest class a person may see in apps.

    With explicit ``rules`` (administrator-defined, from the policy bundle)
    the clearance is the baseline raised by every matching rule. Without
    rules it is *derived* from the catalog: a person may see the classes of
    every source they are entitled to use directly. Deriving keeps the model
    consistent with the core policy (a user who may call an HR tool sees HR
    data anyway) and needs no extra administration.
    """
    result = baseline
    if rules is not None:
        for rule in rules:
            if not rule.groups or not rule.groups.isdisjoint(groups):
                result = max(result, rule.max_class)
        return result
    for data_class, required in sources:
        if not required or not required.isdisjoint(groups):
            result = max(result, data_class)
    return result


def app_ceiling_label(
    manifest: Manifest,
    classes: Mapping[str, tuple[DataClass, frozenset[str]]],
    *,
    store_class: DataClass,
) -> Label:
    """The most restrictive label an app could hold: all its declared sources joined.

    ``classes`` maps ``"tool:<connector>/<tool>"`` and ``"view:<name>"`` to
    the catalog class and required groups. Unknown sources count as the
    highest class (spec section 5.1). The admin simulator shows it as the
    app's worst case: the label any frame of this app can reach at most.
    """
    label = Label(store_class)
    for permission in manifest.permissions_of(ToolPermission):
        for tool in permission.tools:
            entry = classes.get(f"tool:{permission.connector}/{tool}")
            label = label.join(
                Label(DataClass.highest()) if entry is None else Label.of_source(entry[0], entry[1])
            )
    for view_permission in manifest.permissions_of(ViewPermission):
        entry = classes.get(f"view:{view_permission.view}")
        label = label.join(
            Label(DataClass.highest()) if entry is None else Label.of_source(entry[0], entry[1])
        )
    return label


@dataclass(frozen=True, slots=True)
class MaskResult:
    """Outcome of field masking."""

    value: Any
    masked: int
    label_class: DataClass


def _field_class(
    name: str, field_classes: Mapping[str, DataClass], default: DataClass
) -> DataClass:
    return field_classes.get(name, default)


def mask_rows(
    columns: list[str],
    rows: list[dict[str, Any]],
    *,
    field_classes: Mapping[str, DataClass],
    default: DataClass,
    clearance: DataClass,
) -> tuple[list[str], list[dict[str, Any]], int, DataClass]:
    """Remove columns above ``clearance``; returns columns, rows, masked count, label class.

    Columns without a declared class carry the source's class (``default``),
    so a partly labelled view never claims to be lower than it is.
    """
    # Keys a row carries beyond the declared columns are columns too: a
    # source that returns more than it declares must not bypass masking.
    names = list(dict.fromkeys([*columns, *(str(k) for row in rows for k in row)]))
    keep = [c for c in names if _field_class(c, field_classes, default) <= clearance]
    masked = len(names) - len(keep)
    label_class = DataClass.PUBLIC if names else default
    for column in keep:
        label_class = max(label_class, _field_class(column, field_classes, default))
    allowed = set(keep)
    rows = [{k: v for k, v in row.items() if k in allowed} for row in rows]
    return [c for c in columns if c in allowed], rows, masked, label_class


def _mask_mapping(
    row: Mapping[str, Any],
    field_classes: Mapping[str, DataClass],
    default: DataClass,
    clearance: DataClass,
    seen: set[str],
) -> tuple[dict[str, Any], int]:
    kept: dict[str, Any] = {}
    masked = 0
    for key, value in row.items():
        cls = _field_class(str(key), field_classes, default)
        if isinstance(value, Mapping | list):
            # Field classes name top-level fields only; whatever is nested
            # inside carries the source's class (it may hide masked fields).
            cls = max(cls, default)
        if cls > clearance:
            masked += 1
            continue
        seen.add(str(key))
        kept[str(key)] = value
    return kept, masked


def mask_structured(  # noqa: PLR0912 - one branch per result shape
    payload: Any,
    *,
    field_classes: Mapping[str, DataClass],
    default: DataClass,
    clearance: DataClass,
) -> MaskResult:
    """Mask fields of a structured tool result.

    Without field classes the whole result has the tool's class. With field
    classes, the fields of the top-level object and of objects in top-level
    lists (the ``{"rows": [...]}`` and ``[{...}]`` shapes) are filtered by
    name; anything nested deeper keeps the tool's class, which is the safe
    direction.
    """
    if not field_classes:
        return MaskResult(payload, 0, default)
    seen: set[str] = set()
    masked = 0
    deep = False

    def rows_of(items: list[Any]) -> list[Any]:
        nonlocal masked, deep
        out: list[Any] = []
        for item in items:
            if isinstance(item, Mapping):
                kept, count = _mask_mapping(item, field_classes, default, clearance, seen)
                masked += count
                out.append(kept)
            elif default > clearance:
                masked += 1
            else:
                deep = True
                out.append(item)
        return out

    if isinstance(payload, list):
        value: Any = rows_of(payload)
    elif isinstance(payload, Mapping):
        value = {}
        for key, item in payload.items():
            name = str(key)
            if isinstance(item, list) and not (
                name in field_classes and field_classes[name] > clearance
            ):
                # A list of records (``{"rows": [...]}``): its items are masked
                # field by field below; the list key itself is only a container.
                value[name] = rows_of(item)
                continue
            cls = _field_class(name, field_classes, default)
            if isinstance(item, Mapping):
                cls = max(cls, default)
            if cls > clearance:
                masked += 1
            else:
                seen.add(name)
                if isinstance(item, Mapping):
                    deep = True
                value[name] = item
    elif default > clearance:
        # A text or scalar result has no fields to mask: it carries the
        # source's class, so a reader below that class gets nothing.
        return MaskResult(None, 1, DataClass.PUBLIC)
    else:
        return MaskResult(payload, 0, default)
    # The label follows the *schema* the reader is cleared for, not the
    # values that happen to be present: an empty answer to an HR question is
    # HR information too. Declared fields within the clearance always count;
    # undeclared fields and deeper structures carry the tool's class.
    label_class = DataClass.PUBLIC
    for cls in field_classes.values():
        if cls <= clearance:
            label_class = max(label_class, cls)
    if deep or any(name not in field_classes for name in seen):
        label_class = max(label_class, default)
    return MaskResult(value, masked, label_class)


def source_gate(
    source_class: DataClass, field_classes: Mapping[str, DataClass], required_groups: Iterable[str]
) -> Label:
    """What a reader must satisfy before a source is queried at all.

    Without per-field classes the whole source has its class. With them,
    fields above the reader's clearance are masked instead, so only the
    source's required groups gate the call. The real handlers and the admin
    simulator use this same function, so they cannot disagree (RT-8).
    """
    return Label.of_source(DataClass.PUBLIC if field_classes else source_class, required_groups)


def result_bound(
    source_class: DataClass, field_classes: Mapping[str, DataClass], clearance: DataClass
) -> DataClass:
    """Highest class a masked result of this source can carry for a reader.

    Used to raise the frame *before* the source answers: success, failure and
    the shape of the answer all depend on the source's data.
    """
    if not field_classes:
        return source_class
    bound = DataClass.PUBLIC
    for cls in (*field_classes.values(), source_class):
        if cls <= clearance:
            bound = max(bound, cls)
    return bound
