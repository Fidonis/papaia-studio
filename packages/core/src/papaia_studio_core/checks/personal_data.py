"""Personal data in fixtures (spec section 12).

Fixtures, mock responses and expectation tables are reviewed and versioned
with the app and are visible to every builder of the team. They must contain
synthetic data only. This scan finds the common shapes of real personal data:

* e-mail addresses (reserved example domains per RFC 2606/6761 are fine),
* IBANs that pass the ISO 13616 mod-97 checksum (documentation IBANs are fine),
* phone numbers in international or German national notation,
* birth dates, recognised by the key or CSV column they appear under.

Findings never repeat the matched value.
"""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Iterable
from pathlib import PurePosixPath

from papaia_studio_core.checks.findings import CheckCode, Finding, Severity

__all__ = ["FIXTURE_DIRECTORIES", "is_fixture_path", "iban_is_valid", "scan_personal_data"]

FIXTURE_DIRECTORIES = frozenset(
    {
        "fixtures",
        "fixture",
        "mock",
        "mocks",
        "demo",
        "testdata",
        "test-data",
        "seed",
        "seeds",
        "samples",
        "tests",
    }
)
_FIXTURE_SUFFIXES = frozenset(
    {".json", ".csv", ".tsv", ".yaml", ".yml", ".txt", ".ndjson", ".jsonl", ".xml"}
)

_EMAIL = re.compile(
    r"(?<![\w.+-])[A-Za-z0-9._%+-]{1,64}@([A-Za-z0-9-]{1,63}(?:\.[A-Za-z0-9-]{1,63})+)"
)
_RESERVED_DOMAINS = ("example.com", "example.org", "example.net")
_RESERVED_TLDS = (".example", ".test", ".invalid", ".localhost", ".local")

_IBAN = re.compile(r"\b([A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]{4}){2,7}(?:[ ]?[A-Z0-9]{1,3})?)\b")
_IBAN_LENGTHS = {
    "AT": 20, "BE": 16, "CH": 21, "CZ": 24, "DE": 22, "DK": 18, "ES": 24, "FI": 18, "FR": 27,
    "GB": 22, "IE": 22, "IT": 27, "LI": 21, "LU": 20, "NL": 18, "NO": 15, "PL": 28, "PT": 25,
    "SE": 24, "SI": 19, "SK": 24,
}  # fmt: skip
#: Published specimen IBANs used in documentation and tests.
_SPECIMEN_IBANS = frozenset(
    {"DE89370400440532013000", "GB82WEST12345698765432", "DE02120300000000202051"}
)

_PHONE_INTL = re.compile(
    r"(?<![\w+])(?:\+|00)[1-9]\d{0,2}[\s./-]?(?:\(0\)[\s./-]?)?\d{2,5}(?:[\s./-]?\d{2,8}){1,3}(?!\w)"
)
_PHONE_NATIONAL = re.compile(r"(?<![\w.:/-])0\d{2,5}[\s/-]\d{3,10}(?:[\s-]\d{1,6})?(?![\w.:/-])")
_DATE = r"(?:\d{4}-\d{2}-\d{2}|\d{1,2}\.\d{1,2}\.\d{4}|\d{1,2}/\d{1,2}/\d{4})"
_BIRTH_KEY = r"(?:birth\w*|date_?of_?birth|dob|geburt\w*|geb_?datum|geboren)"
_BIRTH_KV = re.compile(r"(?i)[\"']?" + _BIRTH_KEY + r"[\"']?\s*[:=]\s*[\"']?" + _DATE)
_BIRTH_HEADER = re.compile(r"(?i)^\s*" + _BIRTH_KEY + r"\s*$")
_DATE_ONLY = re.compile(r"^\s*" + _DATE + r"\s*$")


def is_fixture_path(path: str, extra_paths: Iterable[str] = ()) -> bool:
    """Whether a bundle path holds fixture-like data."""
    if path in set(extra_paths):
        return True
    pure = PurePosixPath(path)
    return pure.suffix.lower() in _FIXTURE_SUFFIXES and any(
        part.lower() in FIXTURE_DIRECTORIES for part in pure.parts[:-1]
    )


def iban_is_valid(candidate: str) -> bool:
    """ISO 13616 length (for known countries) and mod-97 checksum."""
    iban = candidate.replace(" ", "").upper()
    if not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{11,30}", iban):
        return False
    expected = _IBAN_LENGTHS.get(iban[:2])
    if expected is not None and len(iban) != expected:
        return False
    rearranged = iban[4:] + iban[:4]
    digits = "".join(str(int(ch, 36)) for ch in rearranged)
    return int(digits) % 97 == 1


def _reserved_domain(domain: str) -> bool:
    lowered = domain.lower()
    return lowered in _RESERVED_DOMAINS or lowered.endswith(
        tuple("." + d for d in _RESERVED_DOMAINS) + _RESERVED_TLDS
    )


def _digit_count(value: str) -> int:
    return sum(ch.isdigit() for ch in value)


def _csv_birth_columns(text: str, path: str, severity: Severity) -> list[Finding]:
    dialect = "excel-tab" if path.lower().endswith(".tsv") else "excel"
    try:
        rows = list(csv.reader(io.StringIO(text), dialect=dialect))
    except csv.Error:
        return []
    if not rows:
        return []
    columns = [i for i, name in enumerate(rows[0]) if _BIRTH_HEADER.match(name)]
    findings: list[Finding] = []
    for line_no, row in enumerate(rows[1:], start=2):
        if any(i < len(row) and _DATE_ONLY.match(row[i]) for i in columns):
            findings.append(Finding(severity, CheckCode.FIXTURE_BIRTHDATE, path, line_no))
    return findings


def scan_personal_data(text: str, path: str, severity: Severity = Severity.WARN) -> list[Finding]:
    """Scan one fixture file for personal data shapes."""
    findings: list[Finding] = []

    def line_of(offset: int) -> int:
        return text.count("\n", 0, offset) + 1

    for match in _EMAIL.finditer(text):
        if not _reserved_domain(match.group(1)):
            findings.append(
                Finding(severity, CheckCode.FIXTURE_EMAIL, path, line_of(match.start()))
            )
    iban_spans: list[tuple[int, int]] = []
    for match in _IBAN.finditer(text):
        iban_spans.append(match.span())
        compact = match.group(1).replace(" ", "")
        if compact not in _SPECIMEN_IBANS and iban_is_valid(compact):
            findings.append(Finding(severity, CheckCode.FIXTURE_IBAN, path, line_of(match.start())))
    for regex in (_PHONE_INTL, _PHONE_NATIONAL):
        for match in regex.finditer(text):
            start, end = match.span()
            if any(start < b and a < end for a, b in iban_spans):
                continue  # digits inside an account number are not a phone number
            if 8 <= _digit_count(match.group(0)) <= 15:  # noqa: PLR2004 - E.164 bounds
                findings.append(
                    Finding(severity, CheckCode.FIXTURE_PHONE, path, line_of(match.start()))
                )
    for match in _BIRTH_KV.finditer(text):
        findings.append(
            Finding(severity, CheckCode.FIXTURE_BIRTHDATE, path, line_of(match.start()))
        )
    if path.lower().endswith((".csv", ".tsv")):
        findings.extend(_csv_birth_columns(text, path, severity))
    return findings
