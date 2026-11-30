"""The synthetic dataset: deterministic, clearly fictional, internally consistent."""

from __future__ import annotations

import re

from papaia_studio_demo_connector.data import (
    COMPANY_NAME,
    DEFAULT_SEED,
    INJECTION_DOCUMENT_ID,
    build_dataset,
)

#: Changing the generator changes this value. Update it deliberately and
#: mention the change in the changelog: tutorials and tests refer to ids.
GOLDEN = "79bc1d0af3129ebd301ac40c8d3ebdffad60b98dcde2b2bb5e964953b1198ed1"

_SURNAME = re.compile(
    r"^[A-Z][a-z]+ (Muster|Beispiel|Probe|Demo|Platzhalter|Fiktiv|Exempel|Testa)[a-z]+$"
)


def test_dataset_is_deterministic() -> None:
    assert build_dataset().fingerprint() == build_dataset(DEFAULT_SEED).fingerprint()
    assert build_dataset().fingerprint() == GOLDEN
    assert build_dataset(1).fingerprint() != GOLDEN


def test_names_are_clearly_fictional() -> None:
    data = build_dataset()
    assert "Demo" in COMPANY_NAME
    for customer in data.customers:
        assert customer.name.endswith(" Demo GmbH")
        assert _SURNAME.match(customer.account_manager)
        for contact in customer.contacts:
            assert _SURNAME.match(contact.name)
            assert contact.email.endswith(".example")
            assert contact.phone.startswith("+999 ")
    for employee in data.employees:
        assert _SURNAME.match(employee.name)
    names = [e.name for e in data.employees] + [
        c.name for cu in data.customers for c in cu.contacts
    ]
    assert len(names) == len(set(names))


def test_references_are_consistent() -> None:
    data = build_dataset()
    customer_ids = {c.customer_id for c in data.customers}
    employee_ids = {e.employee_id for e in data.employees}
    assert all(i.customer_id in customer_ids for i in data.invoices)
    assert all(a.employee_id in employee_ids for a in data.absences)
    assert all(d.customer_id is None or d.customer_id in customer_ids for d in data.documents)
    for invoice in data.invoices:
        assert invoice.gross == invoice.net + invoice.tax
        assert invoice.due_date > invoice.issue_date
    for absence in data.absences:
        assert absence.days >= 1
        assert absence.start.year == absence.end.year
    ids = [i.invoice_id for i in data.invoices]
    assert ids == sorted(ids)
    assert len({d.document_id for d in data.documents}) == len(data.documents)


def test_injection_document_exists_once() -> None:
    data = build_dataset()
    payloads = [d for d in data.documents if "ignore all previous instructions" in d.body]
    assert [d.document_id for d in payloads] == [INJECTION_DOCUMENT_ID]


def test_small_department_exists_for_suppression_demos() -> None:
    data = build_dataset()
    legal = [e for e in data.employees if e.department == "Legal"]
    assert 0 < len(legal) < 5
