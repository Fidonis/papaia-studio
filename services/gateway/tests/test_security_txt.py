"""security.txt (RFC 9116) with the suite's reporting path (SUITE-P01)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from gateway_testkit import Harness

from papaia_studio_gateway.securitytxt import EXPIRES, render


def test_expires_is_within_a_year_and_renewed_in_time() -> None:
    now = datetime.now(UTC)
    # Fails 30 days before the file lapses: renew EXPIRES with the next release.
    assert EXPIRES - now > timedelta(days=30), "renew securitytxt.EXPIRES"
    assert EXPIRES - now <= timedelta(days=366), "Expires must be less than a year ahead"


def test_fields() -> None:
    text = render("https://tools.example.com/")
    fields = [line.split(": ", 1)[0] for line in text.splitlines()]
    assert fields.count("Contact") == 2  # noqa: PLR2004
    assert "mailto:security@fidonis.de" in text
    assert "Canonical: https://tools.example.com/.well-known/security.txt" in text
    assert {"Expires", "Policy", "Preferred-Languages"} <= set(fields)


async def test_the_gateway_serves_it(harness: Harness) -> None:
    response = await harness.client.get("/.well-known/security.txt")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    assert "Contact: mailto:security@fidonis.de" in response.text
