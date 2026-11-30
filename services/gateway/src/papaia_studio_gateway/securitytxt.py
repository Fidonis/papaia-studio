"""``/.well-known/security.txt`` (RFC 9116) of the suite's one reporting path (SUITE-P01).

It names both intakes of the suite (the security mailbox and the private
advisories), the policy and the languages. ``EXPIRES`` lies less than a year
ahead; a test fails 30 days before it lapses, so a release renews it in time.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Final

__all__ = ["EXPIRES", "render"]

#: Renew with every release; at most one year ahead (RFC 9116, section 2.5.5).
EXPIRES: Final = datetime(2027, 10, 31, tzinfo=UTC)

CONTACTS: Final = (
    "mailto:security@fidonis.de",
    "https://github.com/Fidonis/papaia-studio/security/advisories/new",
)
POLICY: Final = "https://github.com/Fidonis/papaia-studio/blob/main/SECURITY.md"


def render(public_url: str) -> str:
    """The file for the installation at ``public_url``."""
    lines = [f"Contact: {contact}" for contact in CONTACTS]
    lines += [
        f"Expires: {EXPIRES.strftime('%Y-%m-%dT%H:%M:%SZ')}",
        "Preferred-Languages: de, en",
        f"Canonical: {public_url.rstrip('/')}/.well-known/security.txt",
        f"Policy: {POLICY}",
    ]
    return "\n".join(lines) + "\n"
