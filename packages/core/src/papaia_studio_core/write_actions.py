"""Write actions of connector functions (S-04 no. 1 and 3, STU-03, PLT-72).

A connector function that changes data at the source is declared once per
connector as a *write action*: what it does (``effect``), how the shell names
it to the person (``title``), which argument names the object it changes
(``resource``), which function reverses it (``undo``) and whom the change
reaches besides the person (``affects``). The declaration comes from the
platform catalog where it can (title, effect, resource) and from the
connector administrator otherwise (undo, affects).

Three rules follow from it:

* **Enabled for apps.** The pinned access of a function is the
  administration's release for apps. A function whose effect needs more
  (a write pinned for reading, a delete pinned for writing) is neither
  offered in the builder nor called by the gateway (STU-03-A5).
* **Confirmation.** Every call of a write action waits for the shell's
  confirmation dialog (pattern 4, or pattern 5 for deletes).
* **Class** (``ui/write-actions.yaml``, PLT-72): a delete is *final*, a
  write with a declared undo is *reversible*, every other write *affects
  others*.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from enum import StrEnum
from typing import Annotated, Any, Final, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from papaia_studio_core.manifest import NAME_PATTERN, Access

__all__ = [
    "MAX_WRITE_ACTIONS",
    "WriteAction",
    "WriteClass",
    "actions_from_operations",
    "parse_write_actions",
    "required_access",
]

#: Upper bound of declared write actions per connector.
MAX_WRITE_ACTIONS: Final = 200
_ARG_PATTERN: Final = r"^[A-Za-z_][A-Za-z0-9_]{0,63}$"
_LANG_PATTERN: Final = r"^[a-z]{2}$"


class WriteClass(StrEnum):
    """The three classes of writing actions (UXA-B08, PLT-59-A1)."""

    #: "Undo" is offered for at least 10 seconds after the action.
    REVERSIBLE = "reversible"
    #: A dialog names the object and says "final" before anything happens.
    FINAL = "final"
    #: The dialog names whom the change reaches.
    AFFECTS_OTHERS = "affects_others"


class WriteAction(BaseModel):
    """How one function writes (wire model shared by control plane and gateway)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    effect: Literal["write", "send", "delete"]
    #: Display name per language (``de``, ``en``); the tool name when empty.
    title: dict[
        Annotated[str, Field(pattern=_LANG_PATTERN)],
        Annotated[str, Field(min_length=1, max_length=120)],
    ] = Field(default_factory=dict, max_length=8)
    #: Argument that names the changed object (the catalog's ``resource.id_field``).
    resource: Annotated[str, Field(pattern=_ARG_PATTERN)] | None = None
    #: Function that reverses this one when called with the same arguments.
    undo: Annotated[str, Field(pattern=NAME_PATTERN)] | None = None
    #: Who else the change reaches (groups, workflows, dashboards), by name.
    affects: tuple[Annotated[str, Field(min_length=1, max_length=120)], ...] = Field(
        default=(), max_length=20
    )

    @model_validator(mode="after")
    def _no_undo_for_deletes(self) -> WriteAction:
        if self.undo is not None and self.effect == "delete":
            raise ValueError("a delete is final and declares no undo")
        return self

    @property
    def write_class(self) -> WriteClass:
        """The class of the action (PLT-72)."""
        if self.effect == "delete":
            return WriteClass.FINAL
        if self.undo is not None:
            return WriteClass.REVERSIBLE
        return WriteClass.AFFECTS_OTHERS

    @property
    def access(self) -> Access:
        """Pinned access the function needs before apps may call it."""
        return required_access(self.effect)

    def display_title(self, language: str | None, fallback: str) -> str:
        """Title in ``language``, else German, else English, else ``fallback``."""
        for lang in (language, "de", "en"):
            if lang is not None and lang in self.title:
                return self.title[lang]
        return fallback


def required_access(effect: str) -> Access:
    """Access a function with ``effect`` must be pinned with to be callable by apps."""
    if effect == "delete":
        return Access.DELETE
    if effect in {"write", "send"}:
        return Access.WRITE
    return Access.READ


def parse_write_actions(raw: Mapping[str, Any] | None) -> dict[str, WriteAction]:
    """Validate a ``write_actions`` mapping (tool name -> declaration)."""
    if not raw:
        return {}
    if len(raw) > MAX_WRITE_ACTIONS:
        raise ValueError(f"at most {MAX_WRITE_ACTIONS} write actions")
    return {str(name): WriteAction.model_validate(value) for name, value in raw.items()}


def actions_from_operations(operations: Iterable[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """Write actions declared by catalog operations (``effect`` write, send or delete).

    Title and resource come from the catalog; undo and affects are the
    connector administrator's to add.
    """
    actions: dict[str, dict[str, Any]] = {}
    for op in operations:
        effect = op.get("effect")
        if effect not in {"write", "send", "delete"}:
            continue
        action: dict[str, Any] = {"effect": effect}
        title = op.get("title")
        if isinstance(title, Mapping):
            action["title"] = {
                str(k): str(v)[:120] for k, v in title.items() if re.match(_LANG_PATTERN, str(k))
            }
        resource = op.get("resource")
        if isinstance(resource, Mapping) and isinstance(resource.get("id_field"), str):
            action["resource"] = resource["id_field"]
        actions[str(op["name"])] = WriteAction.model_validate(action).model_dump(
            mode="json", exclude_defaults=True
        )
    return actions
