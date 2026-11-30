"""Plain-language texts for server problem codes and HTTP failures (en, de).

The control plane answers every refusal with an RFC 9457 problem whose
``code`` is a stable machine identifier (for example ``draft_moved``) and,
for policy denials, a ``reason_code`` from :mod:`papaia_studio_core.decision`.
Policy reason codes are rendered by the shared core catalog so that the CLI,
the builder MCP server and the console use identical wording. The codes
below are the author- and administrator-facing ones the CLI meets; each text
says what happened and what to do next, and never names a resource the
caller might not be allowed to see (the same rule as the core catalog).

Unknown codes fall back to a text for the HTTP status; an unknown status
falls back to a generic sentence. The code itself is always shown next to
the message (``reason: <code>``) so that a helpdesk can look it up.
"""

from __future__ import annotations

from types import MappingProxyType
from typing import Final

__all__ = [
    "CODE_MESSAGES",
    "STATUS_MESSAGES",
    "SUPPORTED_LOCALES",
    "code_message",
    "normalize_locale",
    "status_message",
]

SUPPORTED_LOCALES: Final = ("en", "de")

_CODES: dict[str, tuple[str, str]] = {
    # -- drafts, commits, apps ---------------------------------------------------------------
    "draft_moved": (
        "Someone changed this draft in the meantime. Run the command again; it starts from the "
        "latest state.",
        "Jemand hat diesen Entwurf zwischenzeitlich geändert. Führen Sie den Befehl erneut aus; "
        "er beginnt dann beim neuesten Stand.",
    ),
    "draft_exists": (
        "A draft with this name already exists. Choose another name or push to that draft.",
        "Ein Entwurf mit diesem Namen existiert bereits. Wählen Sie einen anderen Namen oder "
        "übertragen Sie in diesen Entwurf.",
    ),
    "slug_taken": (
        "This app address is already used by another app. Change metadata.slug in "
        "papaia-studio.yaml.",
        "Diese App-Adresse wird bereits von einer anderen App verwendet. Ändern Sie "
        "metadata.slug in papaia-studio.yaml.",
    ),
    "slug_mismatch": (
        "The slug in papaia-studio.yaml does not match the app. Keep metadata.slug unchanged.",
        "Die Adresse in papaia-studio.yaml passt nicht zur App. Lassen Sie metadata.slug "
        "unverändert.",
    ),
    "app_not_changeable": (
        "This app cannot be changed right now (it is frozen, archived or switched off). Ask its "
        "owners or the platform team.",
        "Diese App kann gerade nicht geändert werden (eingefroren, archiviert oder abgeschaltet). "
        "Wenden Sie sich an die Verantwortlichen oder das Plattform-Team.",
    ),
    "team_membership_required": (
        "You can only create apps for a team you belong to. Check metadata.team in "
        "papaia-studio.yaml.",
        "Sie können Apps nur für ein Team anlegen, dem Sie angehören. Prüfen Sie metadata.team "
        "in papaia-studio.yaml.",
    ),
    "invalid_manifest": (
        "papaia-studio.yaml is not valid. Run 'papaia-studio check' for details.",
        "papaia-studio.yaml ist nicht gültig. Details zeigt 'papaia-studio check'.",
    ),
    "checks_blocked": (
        "The app has blocking findings. Run 'papaia-studio check' and fix them first.",
        "Die App hat blockierende Befunde. Beheben Sie diese zuerst ('papaia-studio check').",
    ),
    "invalid_change": (
        "A file in the change is not allowed (path or size). Run 'papaia-studio check' for "
        "details.",
        "Eine Datei der Änderung ist nicht erlaubt (Pfad oder Größe). Details zeigt "
        "'papaia-studio check'.",
    ),
    "not_current": (
        "Only the release that is currently live can be rolled back. Run 'papaia-studio versions'.",
        "Nur die aktuell aktive Version kann zurückgenommen werden. Siehe "
        "'papaia-studio versions'.",
    ),
    "no_rollback_target": (
        "There is no earlier approved release to return to.",
        "Es gibt keine frühere freigegebene Version, zu der zurückgekehrt werden kann.",
    ),
    "release_not_approved": (
        "This release has not been approved yet.",
        "Diese Version ist noch nicht freigegeben.",
    ),
    "invalid_state": (
        "This is not possible in the current state of the app.",
        "Das ist im aktuellen Zustand der App nicht möglich.",
    ),
    "not_found": (
        "This does not exist, or you cannot see it.",
        "Das existiert nicht, oder Sie können es nicht sehen.",
    ),
    # -- administration ----------------------------------------------------------------------
    "name_mismatch": (
        "The name in the document does not match its address. Check metadata.name.",
        "Der Name im Dokument passt nicht zu seiner Adresse. Prüfen Sie metadata.name.",
    ),
    "name_taken": (
        "This name is already in use. Choose another one.",
        "Dieser Name ist bereits vergeben. Wählen Sie einen anderen.",
    ),
    "four_eyes_required": (
        "A second administrator has to confirm this change.",
        "Eine zweite Administratorin oder ein zweiter Administrator muss diese Änderung "
        "bestätigen.",
    ),
    "legacy_passthrough_forbidden": (
        "legacy_passthrough is not allowed for tools with personal or more sensitive data.",
        "legacy_passthrough ist für Werkzeuge mit personenbezogenen oder sensibleren Daten nicht "
        "erlaubt.",
    ),
    "token_exchange_required": (
        "auth_mode token_exchange needs a token_exchange block in the connector document.",
        "auth_mode token_exchange braucht einen token_exchange-Block im Konnektor-Dokument.",
    ),
    "k_too_small": (
        "Views with employee data must aggregate over groups of at least the preset's minimum.",
        "Sichten mit Beschäftigtendaten müssen über Gruppen mindestens der Mindestgröße des "
        "Presets aggregieren.",
    ),
    "invalid_preset": (
        "The preset is not valid or weakens a fixed safety floor.",
        "Das Preset ist ungültig oder unterschreitet eine feste Schutzuntergrenze.",
    ),
    "reference_exists": (
        "This is still used elsewhere and cannot be removed yet.",
        "Das wird noch an anderer Stelle verwendet und kann noch nicht entfernt werden.",
    ),
    "source_unknown": (
        "The data source named in the view does not exist. Apply the DataSource document first.",
        "Die in der Sicht genannte Datenquelle existiert nicht. Wenden Sie zuerst das "
        "DataSource-Dokument an.",
    ),
    "role_required": (
        "You do not have the administrative role this needs.",
        "Ihnen fehlt die dafür nötige administrative Rolle.",
    ),
    # -- generic framework codes --------------------------------------------------------------
    "validation_failed": (
        "The server did not accept the request because a field is missing or has the wrong form.",
        "Der Server hat die Anfrage nicht angenommen, weil ein Feld fehlt oder falsch aufgebaut "
        "ist.",
    ),
    "forbidden": (
        "You are not allowed to do this. If you need it, ask your supervisor or the platform team.",
        "Das dürfen Sie nicht. Wenn Sie es benötigen, wenden Sie sich an Ihre Führungskraft oder "
        "das Plattform-Team.",
    ),
    "channel_forbidden": (
        "This action is only possible in the papaia Studio console in the browser, not from the "
        "command line or a chat client.",
        "Diese Aktion ist nur in der papaia Studio-Konsole im Browser möglich, nicht über die "
        "Kommandozeile oder einen Chat-Client.",
    ),
}

_STATUS: dict[int, tuple[str, str]] = {
    401: (
        "Your sign-in has expired or is missing. Run 'papaia-studio login' and try again.",
        "Ihre Anmeldung ist abgelaufen oder fehlt. Führen Sie 'papaia-studio login' aus und "
        "versuchen Sie es erneut.",
    ),
    403: _CODES["forbidden"],
    404: _CODES["not_found"],
    409: (
        "Someone changed this in the meantime. Fetch the latest state and try again.",
        "Jemand hat das zwischenzeitlich geändert. Laden Sie den neuesten Stand und versuchen "
        "Sie es erneut.",
    ),
    410: _CODES["not_found"],
    412: (
        "Someone changed this in the meantime. Fetch the latest state and try again.",
        "Jemand hat das zwischenzeitlich geändert. Laden Sie den neuesten Stand und versuchen "
        "Sie es erneut.",
    ),
    413: (
        "The upload is too large. Remove large files from the app and try again.",
        "Die Übertragung ist zu groß. Entfernen Sie große Dateien aus der App.",
    ),
    422: _CODES["validation_failed"],
    429: (
        "Too many requests in a short time. Wait a moment and try again.",
        "Zu viele Anfragen in kurzer Zeit. Warten Sie einen Moment und versuchen Sie es erneut.",
    ),
    500: (
        "The papaia Studio server had a problem. Please try again later; if it keeps happening, "
        "contact the platform team.",
        "Der papaia Studio-Server hatte ein Problem. Bitte versuchen Sie es später erneut; wenn es "
        "wieder auftritt, wenden Sie sich an das Plattform-Team.",
    ),
}

_GENERIC: Final = (
    "The request could not be completed.",
    "Die Anfrage konnte nicht ausgeführt werden.",
)

CODE_MESSAGES: Final = MappingProxyType(_CODES)
STATUS_MESSAGES: Final = MappingProxyType(_STATUS)


def normalize_locale(locale: str | None) -> str:
    """``de_DE.UTF-8`` / ``de-AT`` -> ``de``; anything unsupported -> ``en``."""
    if not locale:
        return "en"
    lang = locale.replace("-", "_").split("_", 1)[0].split(".", 1)[0].lower()
    return lang if lang in SUPPORTED_LOCALES else "en"


def _pick(entry: tuple[str, str], locale: str | None) -> str:
    return entry[SUPPORTED_LOCALES.index(normalize_locale(locale))]


def code_message(code: str | None, locale: str | None) -> str | None:
    """Text for a problem ``code``, or ``None`` when the code is not in the catalog."""
    if code is None or code not in _CODES:
        return None
    return _pick(_CODES[code], locale)


def status_message(status: int, locale: str | None) -> str:
    """Text for an HTTP status (5xx share one text); generic for anything else."""
    if status >= 500:  # noqa: PLR2004 - HTTP server error class
        return _pick(_STATUS[500], locale)
    entry = _STATUS.get(status)
    return _pick(entry if entry is not None else _GENERIC, locale)
