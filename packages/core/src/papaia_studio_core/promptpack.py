"""Build rules for chat assistants (S3, ADR-0038).

The texts are written in ``templates/prompt-pack/`` of the repository and
copied here as package data, so the control plane
(``GET /api/v1/builder/prompt-pack``), the CLI and the builder MCP server
(``get_build_rules``) serve the same rules without a repository checkout. A
core test keeps the copy equal to the source.

The answer combines the rules in the requested language with the vetted
library list, because the rules tell the assistant to use only those
libraries and the list is what makes that instruction actionable.
"""

from __future__ import annotations

import functools
from importlib import resources
from typing import Any, Final, Literal

from papaia_studio_core.vetted import load_vetted_libraries

__all__ = ["PROMPT_PACK_LOCALES", "PromptPackLocale", "prompt_pack", "rules_markdown"]

PromptPackLocale = Literal["en", "de"]
PROMPT_PACK_LOCALES: Final[tuple[PromptPackLocale, ...]] = ("en", "de")


def _locale(value: str | None) -> PromptPackLocale:
    """``de`` for German locales (``de``, ``de-AT``), else English."""
    return "de" if (value or "").lower().split("-")[0].split("_")[0] == "de" else "en"


@functools.cache
def rules_markdown(locale: str | None = None) -> str:
    """The build rules in ``locale`` (English for anything but German)."""
    name = f"rules.{_locale(locale)}.md"
    return (
        resources.files("papaia_studio_core")
        .joinpath("prompt_pack", name)
        .read_text(encoding="utf-8")
    )


def prompt_pack(locale: str | None = None) -> dict[str, Any]:
    """``{"locale", "markdown", "libraries"}`` as served by the API and the builder tool."""
    resolved = _locale(locale)
    return {
        "locale": resolved,
        "markdown": rules_markdown(resolved),
        "libraries": [library.to_dict() for library in load_vetted_libraries()],
    }
