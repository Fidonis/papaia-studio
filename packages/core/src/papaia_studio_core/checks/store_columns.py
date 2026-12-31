"""Store columns whose names read like personal data (usability review).

The simple builder asks about every column whose label names a person
(SK-4). Apps written as code, or built through the CLI and the builder MCP
server, declare their tables in the manifest directly; this check gives them
the same question. A column named like a name, an e-mail address, a phone
number, an IBAN, a birth date, a postal address or a visitor or employee that
is neither marked ``personal`` nor declared ``not_personal`` is a warning with
the fix in its message: mark it, or say why it holds no personal data.

Number columns are left out ("visitor_count" counts people and names nobody),
and so are tables whose class already is ``personal`` or higher. A bare
``name`` is left out too: in code apps it mostly names a thing.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from papaia_studio_core.checks.findings import CheckCode, Finding, Severity
from papaia_studio_core.classes import DataClass
from papaia_studio_core.manifest import ColumnType, Manifest

__all__ = ["check_store_columns", "names_personal_data"]

#: Whole words of a column name (split at ``_`` and ``-``).
_WORDS = frozenset(
    {
        # names
        "vorname", "nachname", "familienname", "geburtsname", "surname", "firstname",
        "lastname", "fullname", "besuchername", "mitarbeitername", "kundenname", "fahrername",
        # contact
        "email", "mail", "telefon", "telefonnummer", "phone", "handy", "mobil", "mobile",
        "mobilnummer", "fax",
        # bank
        "iban",
        # birth
        "geburtsdatum", "geburtstag", "birthday", "birthdate", "dob",
        # address
        "adresse", "anschrift", "address", "strasse", "straße", "street", "wohnort",
        # people
        "besucher", "besucherin", "visitor", "mitarbeiter", "mitarbeiterin", "mitarbeitende",
        "beschäftigte", "employee", "staff", "personalnummer", "kontaktperson",
        "ansprechpartner", "ansprechpartnerin", "fahrer", "fahrerin", "driver",
        "antragsteller", "antragstellerin", "applicant", "unterschrift", "signature",
    }
)  # fmt: skip
#: Words of two parts, as they appear joined with ``_``.
_PHRASES = (
    "first_name", "last_name", "full_name", "given_name", "family_name", "e_mail",
    "phone_number", "date_of_birth", "birth_date", "staff_number", "employee_number",
    "personnel_number", "contact_person",
)  # fmt: skip
#: Ends of German compounds ("besuchername", "privatadresse").
_ENDINGS = (
    "vorname", "nachname", "telefon", "telefonnummer", "geburtsdatum", "adresse", "anschrift",
    "besucher", "mitarbeiter", "personalnummer", "unterschrift", "email",
)  # fmt: skip
_SPLIT = re.compile(r"[_\-\s]+")
_NUMBERS = frozenset({ColumnType.INTEGER, ColumnType.DECIMAL})


def names_personal_data(column: str) -> bool:
    """Whether the column name reads like data about a person."""
    lowered = column.lower()
    words = [w for w in _SPLIT.split(lowered) if w]
    joined = "_".join(words)
    if any(w in _WORDS for w in words):
        return True
    if any(f"_{p}_" in f"_{joined}_" for p in _PHRASES):
        return True
    return any(w.endswith(e) and w != e for w in words for e in _ENDINGS)


def check_store_columns(manifest: Manifest | None, manifest_path: str) -> list[Finding]:
    """One warning per undecided column that reads like personal data."""
    if manifest is None:
        return []
    return list(_undecided(manifest, manifest_path))


def _undecided(manifest: Manifest, manifest_path: str) -> Iterable[Finding]:
    for table in manifest.spec.store.tables:
        if table.class_ >= DataClass.PERSONAL:
            continue
        for column in table.columns:
            if column.type in _NUMBERS or column.personal or column.not_personal is not None:
                continue
            if column.class_ is not None and column.class_ >= DataClass.PERSONAL:
                continue
            if names_personal_data(column.name):
                yield Finding(
                    Severity.WARN,
                    CheckCode.STORE_PERSONAL_UNDECLARED,
                    manifest_path,
                    None,
                    f"{table.name}.{column.name}",
                )
