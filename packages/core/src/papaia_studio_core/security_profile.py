"""Security profile ``standard`` or ``kritis`` (ADR-0068).

The suite has one platform-wide switch, ``PAPAIA_SECURITY_PROFILE``. papaia
Studio reads its own ``PAPAIA_STUDIO_SECURITY_PROFILE`` (control plane:
``PAPAIA_STUDIO_CP_SECURITY_PROFILE``) and falls back to the platform value.
The own setting may be stricter than the platform, never weaker: ``standard``
under a ``kritis`` platform stops the start. Any other value stops the start
in every profile, so a typing error never falls back to ``standard``.

Under ``kritis`` every service refuses to start while a setting weakens
transport security or a check the platform otherwise enforces, and names
every finding at once (the lists are in ADR-0068 and in the services'
``security_findings`` functions). ``standard`` changes nothing.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from urllib.parse import parse_qsl, urlsplit

__all__ = [
    "Finding",
    "SecurityProfile",
    "SecurityProfileError",
    "enforce",
    "unverified_database_tls",
    "insecure_url",
    "resolve_profile",
    "weak_database_tls",
]

PLATFORM_VARIABLE = "PAPAIA_SECURITY_PROFILE"


class SecurityProfile(StrEnum):
    """How strict the installation is."""

    STANDARD = "standard"
    KRITIS = "kritis"

    @property
    def strict(self) -> bool:
        """True under ``kritis``."""
        return self is SecurityProfile.KRITIS


class SecurityProfileError(ValueError):
    """The profile is invalid, or a setting weakens it (the start is refused)."""


@dataclass(frozen=True, slots=True)
class Finding:
    """One setting that the profile refuses, and why it weakens security."""

    setting: str
    reason: str

    def __str__(self) -> str:
        return f"{self.setting}: {self.reason}"


def _parse(value: str, variable: str) -> SecurityProfile:
    try:
        return SecurityProfile(value.strip().lower())
    except ValueError:
        raise SecurityProfileError(
            f"{variable} must be 'standard' or 'kritis', not {value.strip()!r}"
        ) from None


def resolve_profile(env: Mapping[str, str], variable: str) -> SecurityProfile:
    """The effective profile from the service's own and the platform-wide variable."""
    platform_raw = env.get(PLATFORM_VARIABLE, "")
    own_raw = env.get(variable, "")
    platform = _parse(platform_raw, PLATFORM_VARIABLE) if platform_raw.strip() else None
    own = _parse(own_raw, variable) if own_raw.strip() else None
    if own is None:
        return platform or SecurityProfile.STANDARD
    if platform is SecurityProfile.KRITIS and own is SecurityProfile.STANDARD:
        raise SecurityProfileError(
            f"{variable}=standard is weaker than {PLATFORM_VARIABLE}=kritis; "
            "a module may only be stricter than the platform"
        )
    return own


def enforce(profile: SecurityProfile, findings: Iterable[Finding], *, service: str) -> None:
    """Refuse the start under ``kritis`` when any finding exists, naming all of them."""
    if not profile.strict:
        return
    found = list(findings)
    if found:
        lines = "\n".join(f"  - {f}" for f in found)
        raise SecurityProfileError(
            f"{service}: security profile kritis refuses {len(found)} setting(s):\n{lines}"
        )


def insecure_url(value: str | None) -> bool:
    """True for a set URL that is not ``https`` (plain text on the wire)."""
    if value is None or not value.strip():
        return False
    return urlsplit(value.strip()).scheme.lower() != "https"


_WEAK_SSLMODES = frozenset({"disable", "allow", "prefer"})


def weak_database_tls(url: str | None) -> bool:
    """True when the database URL explicitly chose no or optional TLS.

    Only an explicit choice counts; :func:`unverified_database_tls` is the
    stricter rule the profile ``kritis`` applies.
    """
    if not url:
        return False
    params = dict(parse_qsl(urlsplit(url).query, keep_blank_values=True))
    for key in ("sslmode", "ssl"):
        value = params.get(key, "").strip().lower()
        if value in _WEAK_SSLMODES or (key == "ssl" and value in {"false", "0"}):
            return True
    return False


def unverified_database_tls(url: str | None) -> bool:
    """True when the database URL does not demand TLS with a verified server name.

    ``kritis`` accepts only ``sslmode=verify-full`` (libpq) or its asyncpg
    spelling ``ssl=verify-full``: the server certificate must chain to a trusted
    CA *and* name the host (ADR-0073). A URL without the parameter falls back
    to the driver default ``prefer``, which neither requires nor verifies TLS.
    ``None`` (no database) is not a TLS finding.
    """
    if not url:
        return False
    params = dict(parse_qsl(urlsplit(url).query, keep_blank_values=True))
    modes = {params.get(key, "").strip().lower() for key in ("sslmode", "ssl")}
    return "verify-full" not in modes or bool(modes & _WEAK_SSLMODES)
