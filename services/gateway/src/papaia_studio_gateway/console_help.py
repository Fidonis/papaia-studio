"""The help page ``/help`` of the console (oberflaeche 3.5, PLT-80, UXA-N02, S-25).

Content of ``main`` in the kit frame, rendered by the gateway as Data and Flow
render theirs: Studio's terms with the definitions of the kit glossary (never
an own wording of a term), the module version and the contact point of the
installation from the platform catalog (``branding.contact.name``, PLT-82).
The markup uses the kit's classes of the lead, section, card and description
list; every text is escaped.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Final

from markupsafe import Markup
from papaia_kit.catalog import Catalog
from papaia_kit.ui.glossary import load_glossary

from papaia_studio_gateway import __version__

__all__ = ["HELP_TERMS", "TEXTS", "contact_of", "help_content"]

#: Glossary entries the page explains, in this order: what a person meets in Studio.
HELP_TERMS: Final = (
    "app",
    "app_katalog",
    "vorlage",
    "entwurf",
    "bauhilfe",
    "version",
    "teilen",
    "pruefen",
    "freigabe",
    "aufgabe",
    "dashboard",
    "anbindung",
    "funktion",
    "freischalten",
    "datenweg",
    "not_aus",
)

#: Own texts of the page; the terms themselves come from the glossary.
TEXTS: Final[Mapping[str, Mapping[str, str]]] = {
    "de": {
        "intro": (
            "Hier stehen die Begriffe, die Ihnen in Studio begegnen, und wer Ihnen weiterhilft."
        ),
        "topics": "Begriffe und Ansprechstelle",
        "terms": "Begriffe in Studio",
        "contact_title": "Ansprechstelle",
        "contact": "Bei Fragen zu Studio hilft Ihnen: {contact}.",
        "contact_missing": "Ihre Verwaltung nennt Ihnen die Ansprechstelle für Studio.",
        "version": "Studio, Version {version}",
    },
    "en": {
        "intro": "These are the terms you meet in Studio, and who can help you.",
        "topics": "Terms and contact point",
        "terms": "Terms in Studio",
        "contact_title": "Contact point",
        "contact": "For questions about Studio, ask: {contact}.",
        "contact_missing": "Your administration names the contact point for Studio.",
        "version": "Studio, version {version}",
    },
}

MAX_CONTACT: Final = 200
_CONTROL: Final = re.compile(r"[\x00-\x1f\x7f]")


def contact_of(catalog: Catalog | None) -> str | None:
    """Name of the installation's contact point (``branding.contact.name``), if usable."""
    branding = catalog.branding if catalog is not None else None
    contact = (branding or {}).get("contact")
    name = contact.get("name") if isinstance(contact, Mapping) else None
    if not isinstance(name, str):
        return None
    name = name.strip()
    if not 0 < len(name) <= MAX_CONTACT or _CONTROL.search(name):
        return None
    return name


def help_content(lang: str, catalog: Catalog | None) -> tuple[str, Markup]:
    """Title and ``main`` of ``/help`` in ``lang`` (``de`` or ``en``)."""
    lang = "en" if lang == "en" else "de"
    words = TEXTS[lang]
    glossary = load_glossary()
    title = glossary.by_id["hilfe"].lang(lang).term
    terms = Markup("").join(
        Markup("<dt>{}</dt><dd>{}</dd>").format(part.term, part.definition)
        for part in (glossary.by_id[key].lang(lang) for key in HELP_TERMS)
    )
    contact = contact_of(catalog)
    asks = (
        words["contact"].replace("{contact}", contact)
        if contact is not None
        else words["contact_missing"]
    )
    content = Markup(
        '<p class="pk-lead">{intro}</p>'
        '<section aria-labelledby="studio-help-terms">'
        '<div class="pk-section-head"><h2 id="studio-help-terms">{topics}</h2></div>'
        '<div class="pk-stack" data-pk-gap="md">'
        '<article class="pk-card" aria-labelledby="studio-help-glossary">'
        '<div class="pk-card-head"><h3 id="studio-help-glossary">{terms_title}</h3></div>'
        '<div class="pk-card-body"><dl class="pk-dl">{terms}</dl></div></article>'
        '<article class="pk-card" aria-labelledby="studio-help-contact">'
        '<div class="pk-card-head"><h3 id="studio-help-contact">{contact_title}</h3></div>'
        '<div class="pk-card-body"><p>{asks}</p><p>{version}</p></div></article>'
        "</div></section>"
    ).format(
        intro=words["intro"],
        topics=words["topics"],
        terms_title=words["terms"],
        terms=terms,
        contact_title=words["contact_title"],
        asks=asks,
        version=words["version"].replace("{version}", __version__),
    )
    return title, content
