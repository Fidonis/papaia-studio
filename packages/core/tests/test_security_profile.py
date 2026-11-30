"""Security profile standard / kritis (ADR-0068)."""

from __future__ import annotations

import pytest

from papaia_studio_core.security_profile import (
    Finding,
    SecurityProfile,
    SecurityProfileError,
    enforce,
    insecure_url,
    resolve_profile,
    unverified_database_tls,
    weak_database_tls,
)

OWN = "PAPAIA_STUDIO_SECURITY_PROFILE"


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        ({}, SecurityProfile.STANDARD),
        ({"PAPAIA_SECURITY_PROFILE": "kritis"}, SecurityProfile.KRITIS),
        ({"PAPAIA_SECURITY_PROFILE": " KRITIS "}, SecurityProfile.KRITIS),
        ({OWN: "kritis"}, SecurityProfile.KRITIS),
        ({OWN: "kritis", "PAPAIA_SECURITY_PROFILE": "standard"}, SecurityProfile.KRITIS),
        ({OWN: "", "PAPAIA_SECURITY_PROFILE": "kritis"}, SecurityProfile.KRITIS),
    ],
)
def test_resolve(env: dict[str, str], expected: SecurityProfile) -> None:
    assert resolve_profile(env, OWN) is expected


@pytest.mark.parametrize(
    "env",
    [
        {OWN: "standard", "PAPAIA_SECURITY_PROFILE": "kritis"},
        {OWN: "kritisch"},
        {"PAPAIA_SECURITY_PROFILE": "strict"},
    ],
)
def test_weaker_or_unknown_profiles_refuse_the_start(env: dict[str, str]) -> None:
    with pytest.raises(SecurityProfileError):
        resolve_profile(env, OWN)


def test_enforce_names_every_finding_under_kritis_only() -> None:
    findings = [Finding("A", "one"), Finding("B", "two")]
    enforce(SecurityProfile.STANDARD, findings, service="x")
    enforce(SecurityProfile.KRITIS, [], service="x")
    with pytest.raises(SecurityProfileError, match="2 setting") as caught:
        enforce(SecurityProfile.KRITIS, findings, service="x")
    assert "A: one" in str(caught.value) and "B: two" in str(caught.value)


def test_url_and_database_rules() -> None:
    assert insecure_url("http://cp:8080")
    assert not insecure_url("https://cp")
    assert not insecure_url(None) and not insecure_url("")
    for weak in ("disable", "allow", "prefer"):
        assert weak_database_tls(f"postgresql://u@db/x?sslmode={weak}")
    assert weak_database_tls("postgresql+asyncpg://u@db/x?ssl=false")
    assert not weak_database_tls("postgresql://u@db/x?sslmode=verify-full")
    assert not weak_database_tls("postgresql://u@db/x")
    assert not weak_database_tls(None)


def test_kritis_demands_a_verified_database_certificate() -> None:
    """Only verify-full passes: no parameter, require and verify-ca are findings (ADR-0073)."""
    for url in (
        "postgresql://u@db/x",
        "postgresql://u@db/x?sslmode=require",
        "postgresql://u@db/x?sslmode=verify-ca",
        "postgresql+asyncpg://u@db/x?ssl=require",
        "postgresql://u@db/x?sslmode=verify-full&ssl=disable",
    ):
        assert unverified_database_tls(url), url
    for url in (
        "postgresql://u@db/x?sslmode=verify-full&sslrootcert=/etc/ca.crt",
        "postgresql+asyncpg://u@db/x?ssl=verify-full",
        "postgresql://u@db/x?sslmode=Verify-Full",
    ):
        assert not unverified_database_tls(url), url
    assert not unverified_database_tls(None)
