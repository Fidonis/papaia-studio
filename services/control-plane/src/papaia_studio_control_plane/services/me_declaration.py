"""What Studio keeps for each person, declared for the personal area (S-23, contract version 2).

The add-on manifest carries the same mapping under ``personal_settings:``;
the personal area renders from it, and the control plane answers from this
module. ``deploy/tests/test_addon_me_section.py`` keeps both equal.

Groups:

``apps``
    Whether Studio keeps the person's list of recently used apps (ADR-0063).
    Switching it off empties the list and stops recording it.
``works_council_digest``
    The mail reminder of works-council members (ADR-0056): the same four
    choices as the console's digest settings. Only members see the group, and
    only while the operator has the digest switched on.

Data categories: favourites, recently used apps and the Flow processes the
person started from apps (the person deletes them), the processes they asked to
have enabled (closed and deleted after a fixed time),
owned apps (they stay with the team; ownership is handed over, not deleted),
rows in app stores that name the person (a request to the privacy
coordinators, who complete it with four eyes), and what the console's
"My data" page shows besides: the profile Studio keeps from the sign-in,
qualification evidence, legacy tools the person is accountable for or
deputy of, the problem reports they filed and their deputy designations.
These last five are shown and exported but not deleted here: the profile
follows the identity provider, evidence and responsibilities are records
the organisation keeps, reports belong to the app's history, and deputies
are changed in the console.
"""

from __future__ import annotations

from typing import Any, Final

__all__ = [
    "BASE_PATH",
    "DECLARATION",
    "EXPORT_PATH",
    "GROUP_IDS",
    "MODULE",
    "SUMMARY_PATH",
]

MODULE: Final = "papaia-studio"
#: Path of the ``exposes`` entry ``studio.me`` at the gateway.
BASE_PATH: Final = "/api/v1/me/section"
SUMMARY_PATH: Final = f"{BASE_PATH}/data/summary"
EXPORT_PATH: Final = f"{BASE_PATH}/data/export"

DECLARATION: Final[dict[str, Any]] = {
    "api": 2,
    "module": MODULE,
    "title": {"de": "Studio", "en": "Studio"},
    "exposes": "studio.me",
    "data": {
        "summary": SUMMARY_PATH,
        "export": EXPORT_PATH,
        "erasure": "self",
        "categories": [
            {
                "id": "favourites",
                "erasure": "self",
                "erasure_endpoint": f"{BASE_PATH}/data/favourites/erase",
            },
            {
                "id": "recent_apps",
                "erasure": "self",
                "erasure_endpoint": f"{BASE_PATH}/data/recent_apps/erase",
            },
            {
                "id": "started_processes",
                "erasure": "self",
                "erasure_endpoint": f"{BASE_PATH}/data/started_processes/erase",
            },
            {"id": "process_requests", "erasure": "none"},
            {"id": "owned_apps", "erasure": "none"},
            {
                "id": "app_rows",
                "erasure": "request",
                "erasure_endpoint": f"{BASE_PATH}/data/app_rows/erasure-request",
            },
            {"id": "profile", "erasure": "none"},
            {"id": "qualifications", "erasure": "none"},
            {"id": "legacy_tools", "erasure": "none"},
            {"id": "problem_reports", "erasure": "none"},
            {"id": "deputies", "erasure": "none"},
        ],
    },
    "groups": [
        {
            "id": "apps",
            "title": {"de": "Apps", "en": "Apps"},
            "description": {
                "de": "Was sich Studio über Ihre Nutzung von Apps merkt.",
                "en": "What Studio remembers about your use of apps.",
            },
            "data_class": "personal",
            "settings": [
                {
                    "key": "remember_recent",
                    "type": "boolean",
                    "default": True,
                    "title": {
                        "de": "Zuletzt genutzte Apps merken",
                        "en": "Remember recently used apps",
                    },
                    "hint": {
                        "de": "Ausgeschaltet leert Studio die Liste und führt sie nicht weiter.",
                        "en": "Switched off, Studio empties the list and stops keeping it.",
                    },
                }
            ],
        },
        {
            "id": "works_council_digest",
            "title": {"de": "Mail-Erinnerung Betriebsrat", "en": "Works council mail reminder"},
            "description": {
                "de": "Nur für Mitglieder des Betriebsrats: Mails zu vorgelegten Apps.",
                "en": "Works council members only: mails about apps presented to you.",
            },
            "data_class": "personal",
            "settings": [
                {
                    "key": "enabled",
                    "type": "boolean",
                    "default": True,
                    "title": {"de": "Mail-Erinnerung senden", "en": "Send mail reminders"},
                },
                {
                    "key": "cadence",
                    "type": "choice",
                    "default": "weekly",
                    "options": [
                        {"value": "weekly", "title": {"de": "Wöchentlich", "en": "Weekly"}},
                        {"value": "daily", "title": {"de": "Täglich", "en": "Daily"}},
                    ],
                    "title": {"de": "Übersicht", "en": "Overview"},
                },
                {
                    "key": "immediate",
                    "type": "boolean",
                    "default": True,
                    "title": {
                        "de": "Neue Vorlagen sofort melden",
                        "en": "Announce new items at once",
                    },
                },
                {
                    "key": "language",
                    "type": "choice",
                    "default": "auto",
                    "options": [
                        {
                            "value": "auto",
                            "title": {"de": "Wie meine Anmeldung", "en": "As my sign-in"},
                        },
                        {"value": "de", "title": {"de": "Deutsch", "en": "German"}},
                        {"value": "en", "title": {"de": "Englisch", "en": "English"}},
                    ],
                    "title": {"de": "Sprache der Mails", "en": "Language of the mails"},
                },
            ],
        },
    ],
}

GROUP_IDS: Final = frozenset(g["id"] for g in DECLARATION["groups"])
