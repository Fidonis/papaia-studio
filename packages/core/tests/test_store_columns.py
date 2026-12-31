"""Store columns named like personal data are asked about in code apps too (usability review)."""

from __future__ import annotations

from typing import Any

import pytest
import yaml

from papaia_studio_core.checks import Bundle, CheckCode, Severity, run_checks
from papaia_studio_core.checks.store_columns import names_personal_data
from papaia_studio_core.messages import message


def _manifest(columns: list[dict[str, Any]], table_class: str = "internal") -> dict[str, Any]:
    return {
        "apiVersion": "papaia-studio/v1",
        "kind": "App",
        "metadata": {"slug": "visits", "name": "Visits", "team": "ops", "purpose": "Visits"},
        "spec": {
            "visibility": {"reach": "private"},
            "permissions": [{"kind": "store", "tables": ["visits"]}],
            "store": {"tables": [{"name": "visits", "class": table_class, "columns": columns}]},
        },
    }


def _undeclared(manifest: dict[str, Any]) -> list[str]:
    bundle = Bundle.from_mapping(
        {"papaia-studio.yaml": yaml.safe_dump(manifest), "index.html": "<!doctype html><p>x</p>"}
    )
    report = run_checks(bundle)
    found = [f for f in report.findings if f.code is CheckCode.STORE_PERSONAL_UNDECLARED]
    assert all(f.severity is Severity.WARN for f in found)
    return sorted(f.detail or "" for f in found)


@pytest.mark.parametrize(
    "name",
    [
        "first_name",
        "nachname",
        "besuchername",
        "email",
        "e_mail",
        "telefon",
        "phone_number",
        "iban",
        "geburtsdatum",
        "date_of_birth",
        "visitor",
        "mitarbeiter",
        "employee_number",
        "privatadresse",
    ],
)
def test_names_that_read_like_personal_data(name: str) -> None:
    assert names_personal_data(name)


@pytest.mark.parametrize("name", ["name", "title", "note", "device", "mailbox_size", "status"])
def test_names_that_do_not(name: str) -> None:
    assert not names_personal_data(name)


def test_undecided_columns_are_warned_with_the_fix() -> None:
    columns: list[dict[str, Any]] = [
        {"name": "visitor", "type": "text"},
        {"name": "email", "type": "text", "personal": True},
        {"name": "iban", "type": "text", "not_personal": "Account of the company itself"},
        {"name": "visitor_count", "type": "integer"},
        {"name": "note", "type": "text"},
    ]
    assert _undeclared(_manifest(columns)) == ["visits.visitor"]
    assert "personal: true" in message("check.store.personal_undeclared", "en")
    assert "Abhilfe" in message("check.store.personal_undeclared", "de")


def test_a_personal_table_is_not_asked_again() -> None:
    assert _undeclared(_manifest([{"name": "visitor", "type": "text"}], "personal")) == []
