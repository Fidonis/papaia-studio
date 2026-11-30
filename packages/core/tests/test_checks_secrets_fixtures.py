"""Secret scan and fixture personal-data scan."""

from __future__ import annotations

import pytest

from papaia_studio_core.checks.findings import CheckCode, Severity
from papaia_studio_core.checks.personal_data import (
    iban_is_valid,
    is_fixture_path,
    scan_personal_data,
)
from papaia_studio_core.checks.secrets import is_sensitive_filename, scan_secrets, shannon_entropy

FAKE_JWT = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.c2lnbmF0dXJlLXZhbHVlLWhlcmU"


@pytest.mark.parametrize(
    "text",
    [
        "const k = 'AKIAABCDEFGHIJKLMNOP';",
        "-----BEGIN RSA PRIVATE KEY-----\nMIIE...\n-----END RSA PRIVATE KEY-----",
        "-----BEGIN OPENSSH PRIVATE KEY-----",
        "token: ghp_" + "a1B2" * 9,
        "glpat-abcdefghij1234567890",
        "xoxb-1234567890-abcdefghij",
        "sk_live_" + "a" * 24,
        "AIza" + "B" * 35,
        "Authorization: Bearer " + FAKE_JWT,
        "key = 'sk-" + "Ab1" * 12 + "'",
        "DefaultEndpointsProtocol=https;AccountKey=" + "A" * 44,
        "//registry.npmjs.org/:_authToken=npm_" + "a" * 36,
    ],
)
def test_known_secret_formats_block(text: str) -> None:
    findings = scan_secrets(text, "app.js")
    assert any(
        f.code is CheckCode.SECRET_PATTERN and f.severity is Severity.BLOCK for f in findings
    )
    assert all(f.detail is None or "AKIA" not in f.detail for f in findings)


def test_credentials_in_url() -> None:
    assert scan_secrets("const db = 'postgres://app:S3cr3tPw@db.internal:5432/x'", "a.js")[
        0
    ].code is (CheckCode.SECRET_URL_CREDENTIALS)
    assert scan_secrets("const db = 'postgres://app:changeme@db/x'", "a.js") == []


def test_assignment_and_entropy_warn() -> None:
    findings = scan_secrets('const password = "Winter2026!x";', "a.js")
    assert [f.code for f in findings] == [CheckCode.SECRET_ASSIGNMENT]
    assert scan_secrets('const password = "${PASSWORD}";', "a.js") == []
    assert scan_secrets('api_key: "<your-key>"', "config.yaml") == []
    random_token = "'Zx8Qp2Lm9Vt4Rk7Wd1Hs6Yb3'"
    assert [f.code for f in scan_secrets(f"const t = {random_token};", "a.js")] == [
        CheckCode.SECRET_HIGH_ENTROPY
    ]
    hexy = "'" + "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08" + "'"
    assert [f.code for f in scan_secrets(hexy, "a.js")] == [CheckCode.SECRET_HIGH_ENTROPY]
    assert scan_secrets("'abcdefghijklmnopqrstuvwxyzABCD'", "a.js") == []  # no digits
    assert scan_secrets("'" + "sha512-" + "Ab1" * 20 + "'", "package-lock.json") == []


def test_no_duplicate_warning_for_known_secret() -> None:
    findings = scan_secrets(
        "const k = 'AKIAABCDEFGHIJKLMNOP' + 'Zx8Qp2Lm9Vt4Rk7Wd1Hs6Yb3';", "a.js"
    )
    assert [f.code for f in findings] == [CheckCode.SECRET_PATTERN]


@pytest.mark.parametrize(
    ("path", "sensitive"),
    [
        (".env", True),
        ("config/.env.production", True),
        (".env.example", False),
        ("keys/server.pem", True),
        ("id_ed25519", True),
        (".git/config", True),
        ("assets/key.png", False),
        ("src/keyboard.js", False),
    ],
)
def test_sensitive_files(path: str, sensitive: bool) -> None:
    assert is_sensitive_filename(path) is sensitive


def test_entropy() -> None:
    assert shannon_entropy("") == 0.0
    assert shannon_entropy("aaaa") == 0.0
    assert shannon_entropy("ab") == 1.0


# --- personal data in fixtures --------------------------------------------------


@pytest.mark.parametrize(
    ("path", "fixture"),
    [
        ("fixtures/customers.json", True),
        ("mock/data/a.csv", True),
        ("tests/expectations.csv", True),
        ("src/app.js", False),
        ("fixtures/logo.png", False),
        ("data.csv", False),
    ],
)
def test_fixture_paths(path: str, fixture: bool) -> None:
    assert is_fixture_path(path) is fixture
    assert is_fixture_path("data.csv", ["data.csv"])


def test_iban_validation() -> None:
    assert iban_is_valid("DE89 3704 0044 0532 0130 00")
    assert iban_is_valid("FR1420041010050500013M02606")
    assert not iban_is_valid("DE89370400440532013001")  # checksum
    assert not iban_is_valid("DE8937040044053201300")  # length
    assert not iban_is_valid("XX")


def test_personal_data_scan() -> None:
    text = """{
  "contacts": [
    {"name": "Max", "email": "max.mustermann@firma.zz", "iban": "DE75512108001245126199",
     "phone": "+49 170 1234567", "birthdate": "1984-03-12"},
    {"name": "Demo", "email": "demo@example.com", "iban": "DE89370400440532013000"},
    {"office": "0851 123456", "date": "2026-01-15"}
  ]
}
"""
    findings = scan_personal_data(text, "fixtures/contacts.json")
    by_code = {(f.code, f.line) for f in findings}
    assert (CheckCode.FIXTURE_EMAIL, 3) in by_code
    assert (CheckCode.FIXTURE_IBAN, 3) in by_code
    assert (CheckCode.FIXTURE_PHONE, 4) in by_code
    assert (CheckCode.FIXTURE_BIRTHDATE, 4) in by_code
    assert (CheckCode.FIXTURE_PHONE, 6) in by_code
    assert not any(f.line == 5 for f in findings)  # example domain and specimen IBAN
    assert all(f.detail is None for f in findings)
    assert all(f.severity is Severity.WARN for f in findings)


def test_csv_birth_column_and_severity() -> None:
    csv_text = "name,Geburtsdatum,city\nA,01.02.1990,X\nB,,Y\nC,3/4/1985,Z\n"
    findings = scan_personal_data(csv_text, "fixtures/staff.csv", Severity.BLOCK)
    assert sorted((f.code, f.line) for f in findings) == [
        (CheckCode.FIXTURE_BIRTHDATE, 2),
        (CheckCode.FIXTURE_BIRTHDATE, 4),
    ]
    assert all(f.severity is Severity.BLOCK for f in findings)
    assert scan_personal_data("", "fixtures/empty.csv") == []
    tsv = "dob\tx\n1999-09-09\t1\n"
    assert len(scan_personal_data(tsv, "fixtures/a.tsv")) == 1


def test_digits_inside_iban_are_not_phones() -> None:
    findings = scan_personal_data("acct: DE75 5121 0800 1245 1261 99", "fixtures/a.yaml")
    assert {f.code for f in findings} == {CheckCode.FIXTURE_IBAN}
