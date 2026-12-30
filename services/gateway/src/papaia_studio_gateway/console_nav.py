"""Navigation of the console in the kit frame (S-24 Nr. 3, PLT-77, RE-78).

One table names every page of the navigation: its group, its label as a
catalogue key with German and English text in glossary terms, its address and
the rule a person must pass to open it. The frame shows an entry only when the
person passes its rule, and the document route refuses the address of every
entry the person does not pass (``403``). The rule is the same in both places;
the navigation is display only, the refusal is the control. The data the
pages load is checked again by the control plane on every call.

The groups follow S-24 Nr. 3: the kit's fixed "Übersicht" first, then
"Suchen" and the main pages; "Prüfen"; "Verwaltung" with "Not-Aus" first and
the rows into the manager ("Rollen vergeben", "Audit-Log"), whose addresses
come from the platform catalog's manager surface, pre-filtered on Studio,
and are left out when the catalog has no manager. The group titles,
"Not-Aus", "Anbindungen freischalten" and the manager rows take their wording
from the kit's administration map; the kit adds "(in Manager)" and the
manager's symbol to a row that names the manager. Without a manager the row
"Audit-Log" leads to Studio's own audit page, outside the papaia stack. A
fourth group, "Betrieb", lists the pages that show the running platform
(overview, inventory, data paths, access simulator, kiosk devices), so every
administration page has its row (usability review 0.4.0).

The former page "Personen" is gone: people and every role, Studio's build
levels included, are managed only in the manager (PLT-77). Its old addresses
answer ``308`` to the manager's user page, or ``404`` without a manager.

Every row names a symbol of the kit's sprite (kit shell contract 15): the open
sidebar shows the row symbols only when every row has one, and the narrow rail
shows nothing else.

Addresses are the console paths of S-25; the old ones move with ``308``
(:mod:`papaia_studio_gateway.console_paths`).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from functools import cache
from typing import Any, Final
from urllib.parse import urlencode

from markupsafe import Markup
from papaia_kit.catalog import Catalog
from papaia_kit.errors import load_catalog as load_codes
from papaia_kit.ui.address import LIST_KEY, target_url
from papaia_kit.ui.admin_map import AdminMap, load_admin_map
from papaia_kit.ui.messages import load_texts

__all__ = [
    "MANAGER",
    "NAV_TEXTS",
    "PAGES",
    "REVIEWER",
    "REMOVED_PAGES",
    "NavPage",
    "PageRule",
    "is_removed_page",
    "manager_link",
    "navigation",
    "page_allowed",
    "refused_page",
    "removed_page_target",
    "rule_for",
]

MODULE_ID: Final = "studio"
MANAGER: Final = "manager"

# Platform roles (papaia_studio_core.roles), as the control plane's guards
# name them; apps/console/src/features/admin/permissions.ts mirrors the same sets.
_COMPLIANCE_READERS: Final = frozenset({"works_council_reader", "dpo_reader", "auditor"})
_ADMIN_READERS: Final = frozenset({"platform_admin", "inventory_admin"}) | _COMPLIANCE_READERS
_KILL_READERS: Final = frozenset({"killswitch", "platform_admin", "helpdesk"}) | _COMPLIANCE_READERS
_CATALOG_READERS: Final = (
    frozenset({"connector_admin", "platform_admin", "inventory_admin"}) | _COMPLIANCE_READERS
)
_TOOL_CHANGE_READERS: Final = _CATALOG_READERS | {"data_owner"}
_POLICY_READERS: Final = frozenset({"platform_admin"}) | _COMPLIANCE_READERS
_PLATFORM_WRITERS: Final = frozenset({"platform_admin"})
#: ``GET /inventory`` (``_INVENTORY_READERS``).
_INVENTORY_READERS: Final = _COMPLIANCE_READERS | {"inventory_admin", "platform_admin", "helpdesk"}
#: The access simulator: ``POST /admin/access-simulations`` (``_SIMULATORS``) and the
#: gateway's simulation (``READ_ROLES``) for the administration readers, whose
#: page loads the RBAC overview first; the helpdesk uses its "reach" tab.
_SIMULATOR_USERS: Final = frozenset({"platform_admin", "inventory_admin", "helpdesk"}) | (
    _ADMIN_READERS & {"auditor", "dpo_reader"}
)
#: Legacy name of a review role; it also stands for a person who may approve
#: without any review role (``routes_console.page_roles``).
REVIEWER: Final = "reviewer"
#: Every approver role and compliance reader (``GET /reviews``); ``reviewer``
#: stays for realms that still map the legacy role name.
_REVIEWERS: Final = (
    frozenset({REVIEWER, "team_reviewer", "data_owner", "iso", "dpo", "works_council"})
    | _COMPLIANCE_READERS
)
_TRAIL_READERS: Final = _COMPLIANCE_READERS | {"platform_admin", "iso_breakglass"}
#: ``GET /works-council/feed``.
_COUNCIL_READERS: Final = frozenset({"works_council", "works_council_reader"})
#: ``GET /subjects/requests`` and ``GET /exports/vvt``: the page shows each what they may use.
_PRIVACY_READERS: Final = _ADMIN_READERS | {"privacy_coordinator", "dpo"}
#: Qualification level of a team reviewer ("champion") who reviews without a role.
_REVIEW_LEVEL: Final = 4
#: Building starts at Q1 (private builder).
_BUILD_LEVEL: Final = 1


@dataclass(frozen=True)
class PageRule:
    """Who may open a page: any of ``roles`` (empty: every signed-in person) and ``min_level``.

    ``unlock_level`` opens the page without one of ``roles`` from that
    qualification level on.
    """

    roles: frozenset[str] = frozenset()
    min_level: int = 0
    unlock_level: int | None = None

    def allows(self, roles: Iterable[str], level: int) -> bool:
        if level < self.min_level:
            return False
        if not self.roles or not self.roles.isdisjoint(roles):
            return True
        return self.unlock_level is not None and level >= self.unlock_level


@dataclass(frozen=True)
class NavPage:
    """One entry of the navigation: catalogue key, group, symbol, address and rule.

    ``path`` is an own console path; ``target`` names a manager target instead
    (``users``, ``audit``), resolved from the catalog per request. An entry with
    both links to the manager when the catalog offers the target, else to its
    own page. ``symbol``
    is a symbol of the kit's sprite, without the prefix ``pk-icon-``.
    """

    key: str
    group: str
    symbol: str
    rule: PageRule
    path: str | None = None
    target: str | None = None


#: Group order and catalogue keys of the group titles. "Betrieb" holds the
#: pages that show the running platform (overview, inventory, data paths,
#: simulator, kiosk devices), so "Verwaltung" stays the list of what is set.
GROUPS: Final = (
    "studio.nav.group.main",
    "studio.nav.group.review",
    "studio.nav.group.admin",
    "studio.nav.group.operations",
)

#: Every entry of the navigation in display order (S-24 Nr. 3).
PAGES: Final[tuple[NavPage, ...]] = (
    NavPage("studio.nav.search", GROUPS[0], "search", PageRule(), path="/search"),
    NavPage("studio.nav.catalog", GROUPS[0], "layout-grid", PageRule(), path="/catalog"),
    NavPage(
        "studio.nav.my_apps",
        GROUPS[0],
        "layout-dashboard",
        PageRule(min_level=_BUILD_LEVEL),
        path="/apps",
    ),
    NavPage(
        "studio.nav.new_app",
        GROUPS[0],
        "plus",
        PageRule(min_level=_BUILD_LEVEL),
        path="/build/new",
    ),
    # Open to everyone: tasks of Flow, Data and Studio arrive for every person (PLT-81).
    NavPage("studio.nav.my_tasks", GROUPS[0], "inbox", PageRule(), path="/tasks"),
    NavPage(
        "studio.nav.reviews",
        GROUPS[1],
        "eye",
        PageRule(_REVIEWERS, unlock_level=_REVIEW_LEVEL),
        path="/reviews",
    ),
    NavPage(
        "studio.nav.works_council",
        GROUPS[1],
        "clock",
        PageRule(_COUNCIL_READERS),
        path="/compliance/works-council",
    ),
    NavPage(
        "studio.nav.privacy",
        GROUPS[1],
        "lock",
        PageRule(_PRIVACY_READERS),
        path="/compliance/privacy",
    ),
    NavPage(
        "studio.nav.emergency_stop",
        GROUPS[2],
        "octagon-alert",
        PageRule(_KILL_READERS),
        path="/admin/emergency-stop",
    ),
    NavPage(
        "studio.nav.integrations",
        GROUPS[2],
        "plug-zap",
        PageRule(_CATALOG_READERS),
        path="/admin/integrations",
    ),
    NavPage(
        "studio.nav.tool_changes",
        GROUPS[2],
        "refresh-cw",
        PageRule(_TOOL_CHANGE_READERS),
        path="/admin/tool-changes",
    ),
    NavPage(
        "studio.nav.approvals",
        GROUPS[2],
        "circle-check",
        PageRule(_POLICY_READERS),
        path="/admin/approvals",
    ),
    NavPage(
        "studio.nav.policies",
        GROUPS[2],
        "shield-check",
        PageRule(_POLICY_READERS),
        path="/admin/policies",
    ),
    NavPage(
        "studio.nav.clearances",
        GROUPS[2],
        "key",
        PageRule(_PLATFORM_WRITERS),
        path="/admin/clearances",
    ),
    NavPage(
        "studio.nav.role_mapping",
        GROUPS[2],
        "table",
        PageRule(_ADMIN_READERS),
        path="/admin/role-mapping",
    ),
    NavPage(
        "studio.nav.setup", GROUPS[2], "list", PageRule(_PLATFORM_WRITERS), path="/admin/setup"
    ),
    NavPage(
        "studio.nav.settings",
        GROUPS[2],
        "settings",
        PageRule(_PLATFORM_WRITERS),
        path="/admin/settings",
    ),
    NavPage("studio.nav.roles", GROUPS[2], "user", PageRule(_PLATFORM_WRITERS), target="users"),
    # The manager's audit log when the catalog has one, else Studio's own page.
    NavPage(
        "studio.nav.audit_log",
        GROUPS[2],
        "history",
        PageRule(_TRAIL_READERS),
        path="/compliance/audit",
        target="audit",
    ),
    NavPage(
        "studio.nav.overview",
        GROUPS[3],
        "chart-column",
        PageRule(_ADMIN_READERS),
        path="/admin/overview",
    ),
    NavPage(
        "studio.nav.inventory",
        GROUPS[3],
        "database",
        PageRule(_INVENTORY_READERS),
        path="/inventory",
    ),
    NavPage(
        "studio.nav.data_paths",
        GROUPS[3],
        "arrow-right",
        PageRule(_ADMIN_READERS),
        path="/admin/data-paths",
    ),
    NavPage(
        "studio.nav.access",
        GROUPS[3],
        "funnel",
        PageRule(_SIMULATOR_USERS),
        path="/admin/access",
    ),
    NavPage(
        "studio.nav.kiosk_devices",
        GROUPS[3],
        "presentation",
        PageRule(_PLATFORM_WRITERS),
        path="/admin/kiosk-devices",
    ),
)

#: Rules of addresses without an entry of their own: building (``/build/new``,
#: ``/build/developers``, ``/build/{draft_id}``) needs the build level as the
#: entry "Neue App" does.
OTHER_RULES: Final[tuple[tuple[str, PageRule], ...]] = (
    ("/build", PageRule(min_level=_BUILD_LEVEL)),
)

#: Old addresses of the page "Personen" (PLT-77, RE-78): ``308`` to the manager's users.
REMOVED_PAGES: Final = ("/admin/users", "/people")

_OWN_TEXTS: Final[Mapping[str, Mapping[str, str]]] = {
    "studio.nav.group.main": {"de": "Apps", "en": "Apps"},
    "studio.nav.search": {"de": "Suchen", "en": "Search"},
    "studio.nav.catalog": {"de": "App-Katalog", "en": "App catalog"},
    "studio.nav.my_apps": {"de": "Meine Apps", "en": "My apps"},
    "studio.nav.new_app": {"de": "Neue App", "en": "New app"},
    "studio.nav.my_tasks": {"de": "Meine Aufgaben", "en": "My tasks"},
    "studio.nav.works_council": {"de": "Betriebsrat", "en": "Works council"},
    "studio.nav.privacy": {"de": "Datenschutz", "en": "Data protection"},
    "studio.nav.tool_changes": {"de": "Werkzeugänderungen", "en": "Function changes"},
    "studio.nav.data_paths": {"de": "Datenwege", "en": "Data paths"},
    "studio.nav.approvals": {"de": "Freigaben", "en": "Approvals"},
    "studio.nav.policies": {"de": "Richtlinien", "en": "Policies"},
    "studio.nav.clearances": {"de": "Freigabestufen", "en": "Clearances"},
    "studio.nav.setup": {"de": "Einrichtung", "en": "Setup"},
    "studio.nav.role_mapping": {"de": "Rollen-Zuordnung", "en": "Role mapping"},
    "studio.nav.group.operations": {"de": "Betrieb", "en": "Operations"},
    "studio.nav.overview": {"de": "Verwaltungsübersicht", "en": "Administration overview"},
    "studio.nav.inventory": {"de": "App-Inventar", "en": "App inventory"},
    "studio.nav.access": {"de": "Zugriffssimulator", "en": "Access simulator"},
    "studio.nav.kiosk_devices": {"de": "Kiosk-Geräte", "en": "Kiosk devices"},
}

_SUFFIX: Final = " (in Manager)"


def _admin_texts(admin: AdminMap) -> dict[str, Mapping[str, str]]:
    """Wording the kit's administration map fixes for every module."""
    entries = {e.id: e.title for e in admin.entries_for(MODULE_ID)}

    def plain(title: Mapping[str, str]) -> dict[str, str]:
        # The kit renders "(in Manager)" itself for a row that names the manager.
        return {lang: text.removesuffix(_SUFFIX) for lang, text in title.items()}

    return {
        "studio.nav.group.review": admin.review_title,
        "studio.nav.reviews": admin.review_title,
        "studio.nav.group.admin": admin.group_title,
        "studio.nav.emergency_stop": entries["emergency_stop"],
        "studio.nav.integrations": entries["integrations"],
        "studio.nav.settings": entries["settings"],
        "studio.nav.roles": plain(entries["roles"]),
        "studio.nav.audit_log": plain(entries["audit_log"]),
    }


@cache
def nav_texts() -> Mapping[str, Mapping[str, str]]:
    """The catalogue of the navigation: key -> ``{de, en}``."""
    return {**_OWN_TEXTS, **_admin_texts(load_admin_map())}


NAV_TEXTS: Final = nav_texts()


def _below(path: str, prefix: str) -> bool:
    return path == prefix or path.startswith(prefix.rstrip("/") + "/")


def rule_for(path: str) -> PageRule | None:
    """The rule of the navigation entry whose address covers ``path`` (longest first)."""
    rules = [(p.path, p.rule) for p in PAGES if p.path is not None] + list(OTHER_RULES)
    covering = [(prefix, rule) for prefix, rule in rules if _below(path, prefix)]
    if not covering:
        return None
    return max(covering, key=lambda found: len(found[0]))[1]


def _plain_path(path: str) -> bool:
    """Whether ``path`` has no empty, ``.`` or ``..`` segment (a trailing ``/`` is fine)."""
    segments = path.split("/")[1:]
    if segments and segments[-1] == "":
        segments = segments[:-1]
    return all(segment not in {"", ".", ".."} for segment in segments)


def page_allowed(path: str, roles: Iterable[str], level: int) -> bool:
    """Whether a person with ``roles`` and ``level`` may open the console page ``path``.

    The console's router matches paths without regard to case, so the rule
    does too; a path with empty or dot segments, which could name another
    page than its prefix, is refused.
    """
    if not _plain_path(path):
        return False
    rule = rule_for(path.lower())
    return rule is None or rule.allows(frozenset(roles), level)


def manager_link(catalog: Catalog | None, target: str) -> str | None:
    """Address of the manager's ``target`` page, pre-filtered on Studio; ``None`` without it."""
    if catalog is None:
        return None
    url = target_url(catalog, MANAGER, target, LIST_KEY)
    if url is None:
        return None
    return f"{url}?{urlencode({'module': MODULE_ID})}"


def is_removed_page(path: str) -> bool:
    """Whether ``path`` is an old address of the page "Personen"."""
    return any(_below(path, old) for old in REMOVED_PAGES)


def removed_page_target(path: str, catalog: Catalog | None) -> str | None:
    """Where an old address of "Personen" leads now; ``None`` when it is not one or no manager."""
    if not is_removed_page(path):
        return None
    return manager_link(catalog, "users")


def refused_page(lang: str, correlation_id: str) -> tuple[str, Markup]:
    """Title and content of a page the person may not open (kit state ``not_found``).

    The texts are the kit's (``forbidden_or_not_found``): they do not say
    whether the page exists, only what to do, and the reference to quote.
    """
    states = load_texts("states", lang)
    label = load_codes().reference_label[lang]
    title = states["not_found.title"]
    # The frame's page header carries the title as the page's only h1.
    content = Markup(
        '<div class="pk-state-page" data-pk-state="not_found"><p>{}</p><p>{}</p>'
        "<p>{}: <code>{}</code></p></div>"
    ).format(states["not_found.text"], states["not_found.todo"], label, correlation_id)
    return title, content


def _current(path: str, hrefs: Iterable[str]) -> str:
    """The entry the page belongs to (longest own address that covers ``path``)."""
    covering = [h for h in hrefs if h.startswith("/") and _below(path, h)]
    return max(covering, key=len) if covering else path


def navigation(  # noqa: PLR0913 - the page, the person and the installation
    *,
    path: str,
    roles: Iterable[str],
    level: int,
    lang: str,
    catalog: Catalog | None,
    audit_page: bool = True,
) -> dict[str, Any]:
    """The ``nav`` member of the shell input for one page and one person.

    ``audit_page`` is false in the papaia stack: Studio's own audit page answers
    ``404`` there, so the row "Audit-Log" appears only with the manager's.
    """
    held = frozenset(roles)
    texts = nav_texts()
    rows: dict[str, list[dict[str, str]]] = {group: [] for group in GROUPS}
    for page in PAGES:
        if not page.rule.allows(held, level):
            continue
        item: dict[str, str] = {"label": texts[page.key][lang], "symbol": page.symbol}
        href = None if page.target is None else manager_link(catalog, page.target)
        if href is not None:
            item.update(href=href, module=MANAGER)
        elif page.path is not None and (audit_page or page.key != "studio.nav.audit_log"):
            # An own page stands in for a manager target the catalog does not offer.
            item["href"] = page.path
        else:
            continue
        rows[page.group].append(item)
    hrefs = [item["href"] for items in rows.values() for item in items]
    groups = [
        {"label": texts[group][lang], "items": items} for group, items in rows.items() if items
    ]
    return {"current": _current(path, hrefs), "groups": groups}
