"""``doctor studio_app_domain``: operating mode and platform cookies (S-08 Nr. 7, E-20).

Studio runs in one of two operating modes (:mod:`papaia_studio_core.app_origin`).
This module turns the mode, and the cookies the platform hosts set, into the
result of the doctor check ``studio_app_domain``:

- ``ok``: the app host is on a second domain;
- ``warn``: the app host lies below the base domain (single-domain mode,
  allowed by E-20). The message is the fixed wording of the console notice
  (modul-studio S-08 Nr. 7): title and risk, then remedy and handbook;
- ``fail``: a platform cookie carries a ``Domain`` attribute that covers an
  app host (security §4.1 (1)), or the app origin cannot be derived.

Operator texts are German, as the console notice. Cookie values never appear
in a result; only the cookie name, the host that set it and its ``Domain``.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Final
from urllib.parse import urlsplit

from papaia_studio_core.app_origin import OriginMode, origin_mode

__all__ = [
    "CHECK_NAME",
    "HANDBOOK_URL",
    "NOTICE",
    "AppDomainNotice",
    "CheckResult",
    "CheckStatus",
    "ObservedCookie",
    "check_app_domain",
    "cookie_covering_app_hosts",
]

CHECK_NAME: Final = "studio_app_domain"

#: Operations handbook section on the app domain; the console links the same page.
HANDBOOK_URL: Final = (
    "https://github.com/Fidonis/papaia-studio/blob/main/docs/operations/app-domain.md"
)

_MAX_NAMED: Final = 5
_MAX_NAME: Final = 64


class CheckStatus(StrEnum):
    """Outcome of a doctor check, as the platform's ``doctor`` reports it."""

    OK = "ok"
    WARN = "warn"
    FAIL = "fail"


@dataclass(frozen=True, slots=True)
class AppDomainNotice:
    """The fixed wording of the single-domain notice (S-08 Nr. 7)."""

    title: str
    risk: str
    remedy: str


NOTICE: Final = AppDomainNotice(
    title="Studio-Apps laufen unter Ihrer Hauptdomain",
    risk=(
        "Apps teilen sich die Website mit papaia. Sandbox und Sicherheitsrichtlinie schützen "
        "weiter, doch Apps sind von Anmeldung und Verwaltung schwächer getrennt als mit einer "
        "eigenen Domain."
    ),
    remedy=(
        "Richten Sie eine zweite Domain nur für Studio-Apps ein (z. B. <name>-apps.<tld>) und "
        "tragen Sie sie in der Installation als Domain für Studio-Apps ein."
    ),
)


@dataclass(frozen=True, slots=True)
class ObservedCookie:
    """One ``Set-Cookie`` header as a platform host sent it."""

    host: str
    header: str


@dataclass(frozen=True, slots=True)
class CheckResult:
    """One doctor line: name, status, message and the next step."""

    name: str
    status: CheckStatus
    message: str
    hint: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """JSON form for ``--json``."""
        return {
            "name": self.name,
            "status": self.status.value,
            "message": self.message,
            "hint": self.hint,
        }


def _cookie_name_and_domain(header: str) -> tuple[str, str] | None:
    """Name and effective ``Domain`` of a ``Set-Cookie`` header (RFC 6265 §5.2-5.3)."""
    parts = header.split(";")
    pair = parts[0]
    if "=" not in pair:
        return None
    name = pair.split("=", 1)[0].strip()
    if not name:
        return None
    domain = ""
    for attribute in parts[1:]:
        key, _, value = attribute.partition("=")
        if key.strip().lower() == "domain":
            # The last Domain attribute wins; a leading dot is ignored; an
            # empty value means no Domain (host-only cookie).
            domain = value.strip().lstrip(".").lower()
    return (name[:_MAX_NAME], domain) if domain else None


def cookie_covering_app_hosts(header: str, app_host: str) -> tuple[str, str] | None:
    """``(name, domain)`` when the cookie's ``Domain`` covers an app host, else ``None``.

    App hosts are ``app_host`` itself and every per-app host below it
    (``<app>.apps.<domain>``, S-08 Nr. 1). A ``Domain`` covers them when it
    is ``app_host``, a parent of it, or one of the per-app hosts.
    """
    parsed = _cookie_name_and_domain(header)
    if parsed is None:
        return None
    name, domain = parsed
    host = app_host.lower().rstrip(".")
    if host == domain or host.endswith("." + domain) or domain.endswith("." + host):
        return name, domain
    return None


def _named(items: Sequence[str]) -> str:
    shown = ", ".join(items[:_MAX_NAMED])
    return shown + (f" und {len(items) - _MAX_NAMED} weitere" if len(items) > _MAX_NAMED else "")


def check_app_domain(
    public_url: str,
    app_origin: str | None,
    observed: Iterable[ObservedCookie],
    *,
    unreachable: Sequence[str] = (),
    problem: str | None = None,
) -> CheckResult:
    """The result of ``studio_app_domain``.

    ``observed`` are the ``Set-Cookie`` headers of the platform hosts,
    ``unreachable`` the hosts whose cookies could not be read and ``problem``
    why the app origin could not be derived (then ``app_origin`` is ``None``).
    """
    if app_origin is None:
        return CheckResult(
            CHECK_NAME,
            CheckStatus.FAIL,
            f"Die Adresse der Studio-Apps ist ungültig: {problem or 'unbekannt'}.",
            "PAPAIA_STUDIO_PUBLIC_URL und PAPAIA_STUDIO_USERCONTENT_URL prüfen "
            f"(Handbuch: {HANDBOOK_URL}).",
        )
    app_host = (urlsplit(app_origin).hostname or "").lower()
    covering = sorted(
        {
            f"{found[0]} von {cookie.host} (Domain={found[1]})"
            for cookie in observed
            if (found := cookie_covering_app_hosts(cookie.header, app_host)) is not None
        }
    )
    if covering:
        return CheckResult(
            CHECK_NAME,
            CheckStatus.FAIL,
            "Plattform-Cookies gelten auch für die App-Hosts unter "
            f"{app_host}: {_named(covering)}.",
            "Diese Cookies hostgebunden setzen: ohne Domain-Attribut, wo möglich mit dem "
            f"Präfix __Host- (Handbuch: {HANDBOOK_URL}).",
        )
    unread = (
        f" Cookies nicht gelesen, Host nicht erreichbar: {_named(sorted(set(unreachable)))}."
        if unreachable
        else ""
    )
    if origin_mode(public_url, app_origin) is OriginMode.TWO_ORIGINS:
        return CheckResult(
            CHECK_NAME,
            CheckStatus.OK,
            f"Studio-Apps laufen auf einer eigenen Domain ({app_host}).{unread}",
        )
    return CheckResult(
        CHECK_NAME,
        CheckStatus.WARN,
        f"{NOTICE.title}. {NOTICE.risk}{unread}",
        f"{NOTICE.remedy} Handbuch: {HANDBOOK_URL}",
    )
