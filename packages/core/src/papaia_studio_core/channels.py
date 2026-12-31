"""Which control-plane routes each sign-in channel may reach (ADR-0021, ADR-0030).

One rule table, used twice: the gateway refuses a request before it leaves
the gateway, and the control plane checks the same table again from the
signed principal assertion (``ty_channel``, ``auth_time``), so a gateway route
that forgets a check cannot open a hole (defence in depth, SR-06).

* **shell** (cookie session): every route. Routes that make a change live,
  approve someone else's request, re-enable an app, change owners, redirect a
  data flow or grant power additionally need a recent sign-in (*step-up*).
* **cli** and **builder** (bearer tokens from the device grant): a closed
  allowlist. They read the catalog view they are entitled to, create apps,
  drafts and commits, and (CLI only) apply configuration documents, which the
  control plane routes through its four-eyes procedure. Anything that
  publishes, promotes, rolls back, approves, changes reach or owners, or reads
  production data is refused, whatever the token's roles.
* **tasks** (the person's token, exchanged by another module of the suite for
  "Meine Aufgaben"): reads the person's own open tasks and their counts, and
  nothing else (security 1.4, "Aufgabenquellen"). One caller reads one route
  more: the workflow module's console lists the person's apps so that an author
  can choose the app that serves a step (ADR-0091). Who calls is the token's
  ``azp``; the gateway passes it on in the signed claim ``ty_caller``.
* **me** (a person token of the personal area for the audience
  ``papaia-studio-me``, S-23): the module API ``me/section`` and nothing
  else. No other channel reaches that API, the shell included: the personal
  area's contract (ETags, idempotency, receipts) is its own surface, and a
  console session never acts through it.

Paths are relative to ``/api/v1/`` and already validated (no dot segments,
no encoded separators).

Release 0.2 rows follow the route registry of the release contract
(docs/architecture/backlog-0.2-contract.md, section 2.7): route owners
implement the routes, this table decides who may reach them.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from enum import StrEnum
from types import MappingProxyType

__all__ = [
    "APP_LIST_CALLER",
    "APP_LIST_PATH",
    "APP_LIST_QUERY",
    "BUILTIN_BUILDER_CLIENT",
    "CALLER_RULES",
    "RESERVED_BUILDER_CLIENTS",
    "RUN_CALLER",
    "STEP_UP_RULES",
    "TASK_RULES",
    "WORKPLACE_CALLER",
    "BuilderClients",
    "builder_reads",
    "caller_query_allowed",
    "channel_allows",
    "needs_step_up",
]

_ID = r"[^/:]+"
_CONFIG_COLLECTIONS = (
    "presets|connectors|views|llm-models|data-sources|role-mappings|builder-clients"
)

Rule = tuple[str, re.Pattern[str]]


def _rules(items: Sequence[tuple[str, str]]) -> tuple[Rule, ...]:
    return tuple((method, re.compile(pattern)) for method, pattern in items)


#: (method, pattern) pairs both bearer channels may use.
_SHARED = _rules(
    (
        ("GET", r"me"),
        ("GET", r"qualifications/me"),
        ("GET", r"apps"),
        ("POST", r"apps"),
        ("GET", rf"apps/{_ID}"),
        ("GET", rf"apps/{_ID}/drafts"),
        ("POST", rf"apps/{_ID}/drafts"),
        ("GET", rf"apps/{_ID}/drafts/{_ID}"),
        ("GET", rf"apps/{_ID}/drafts/{_ID}/bundle"),
        ("GET", rf"apps/{_ID}/drafts/{_ID}/files"),
        # Read-only: the server's tier, approvers and check report of a draft
        # (`papaia-studio request-review`); requesting the release stays console-only.
        ("GET", rf"apps/{_ID}/drafts/{_ID}/publish-preview"),
        ("POST", rf"apps/{_ID}/drafts/{_ID}/commits"),
        ("GET", rf"apps/{_ID}/commits"),
        ("POST", rf"apps/{_ID}/commits"),
        ("GET", rf"apps/{_ID}/commits/{_ID}/files(/.+)?"),
        ("GET", rf"apps/{_ID}/releases"),
        ("GET", rf"apps/{_ID}/releases/{_ID}"),
        ("GET", r"connectors"),
        ("GET", rf"connectors/{_ID}/tools"),
        ("GET", r"views"),
        ("GET", r"llm-models"),
        ("GET", r"presets"),
        ("GET", r"templates"),
        # Release 0.2: the build rules and vetted libraries for chat assistants (S3).
        ("GET", r"builder/prompt-pack"),
        # Read-only, author-scoped choices of the manifest form; the server-side
        # builder grounds its proposals in them (ADR-0058).
        ("GET", r"builder/manifest-options"),
    )
)

#: Configuration-as-code for ``papaia-studio admin export|apply`` (CLI only). A
#: change of an existing catalog entry, of power-granting documents or a
#: weakening of tenant settings only *proposes*: it is approved in
#: the browser, which needs a step-up sign-in (ADR-0030).
_CLI_ONLY = _rules(
    (
        ("GET", rf"(?:{_CONFIG_COLLECTIONS})"),
        ("PUT", rf"(?:{_CONFIG_COLLECTIONS})/{_ID}"),
        ("PUT", rf"connectors/{_ID}/tools"),
        ("POST", r"policies"),
        ("GET", rf"config/{_ID}"),
        ("PUT", rf"config/{_ID}/{_ID}"),
        ("GET", r"config-changes"),
        # Release 0.2: upload files into a draft (M5; an ordinary commit, never a
        # release), offline preset validation and policy diffs (C6, read-only).
        ("POST", rf"apps/{_ID}/drafts/{_ID}:import"),
        ("POST", r"presets:validate"),
        ("GET", rf"policies/{_ID}/diff"),
    )
)

#: What the builder server reads beyond the shared table, for the tools
#: ``list_my_apps`` and ``list_my_tasks``: the person's own lists, no content.
_BUILDER_ONLY = _rules((("GET", r"me/apps"), ("GET", r"me/tasks")))

#: The suite's workplace. It calls the builder server for a signed-in person
#: (ADR-0094) and is a task source caller.
WORKPLACE_CALLER = "papaia-work"

#: What the workplace still reads while ``builder_clients_enabled`` is off, for the
#: tools ``find_apps``, ``list_my_apps`` and ``list_my_tasks``: nothing of it builds.
_WORKPLACE_READS = _rules(
    (("GET", r"apps/similar"), ("GET", r"me/apps"), ("GET", r"me/tasks")),
)


#: The program every chat client may sign in as without a registration of its own.
#: A registration of this name switches it off or lowers its ceiling (ADR-0099).
BUILTIN_BUILDER_CLIENT = "papaia-studio-builder"

#: Client ids of the platform itself: no registration may take one of these names.
RESERVED_BUILDER_CLIENTS = frozenset(
    {"papaia-studio-cli", "papaia-studio-builder-mcp", WORKPLACE_CALLER}
)


class BuilderClients(StrEnum):
    """Whether a tenant lets an external program build, as the gateway knows it.

    ``ON``, ``OFF`` and ``UNKNOWN`` answer for the preset's ``builder_clients_enabled``;
    asked for one program, its registration can also answer ``CLIENT_OFF`` (ADR-0099).
    """

    ON = "on"
    OFF = "off"
    #: This one program is switched off or not registered; others go on working.
    CLIENT_OFF = "client_off"
    #: Policy or registry cannot be read; treated like ``OFF``.
    UNKNOWN = "unknown"

    @property
    def message_key(self) -> str:
        """Key of the refusal text (every state but ``ON``)."""
        return f"builder_clients.{self.value}"


#: The two routes of a task source (``papaia.task-item/1``), open to every
#: caller of the channel ``tasks``.
TASK_RULES = _rules((("GET", r"me/tasks"), ("GET", r"me/tasks/summary")))

#: The one caller that also lists the person's apps, the route and its query.
APP_LIST_CALLER = "flow-console"
APP_LIST_PATH = "apps/catalog"
APP_LIST_QUERY = "limit=200"

#: Caller table of the channel ``tasks`` (ADR-0091): client id to routes. A
#: caller that is not listed reaches nothing.
CALLER_RULES: Mapping[str, tuple[Rule, ...]] = MappingProxyType(
    {
        "papaia-me": TASK_RULES,
        "papaia-studio-gateway": TASK_RULES,
        WORKPLACE_CALLER: TASK_RULES,
        APP_LIST_CALLER: TASK_RULES + _rules((("GET", re.escape(APP_LIST_PATH)),)),
    }
)

#: The client of papaia Flow whose exchanged token a step of a run carries
#: (ADR-0113). It reaches no route of the proxy, only the gateway's own route
#: for assigning an entry (``routes_runs``).
RUN_CALLER = "flow-engine"

#: The module API for the personal area (contract version 2): channel ``me`` only.
_ME_SECTION = re.compile(r"me/section(?:/[^/]+){0,4}")

#: Shell routes that need a recent sign-in.
STEP_UP_RULES = _rules(
    (
        # Making a change live or approving someone else's request.
        ("POST", rf"apps/{_ID}/releases/{_ID}:(?:promote|rollback|restore)"),
        ("POST", rf"reviews/{_ID}:approve"),
        ("POST", rf"reviews/{_ID}:reassign"),
        # Handing one's decision to another person is a reassignment too.
        ("POST", rf"reviews/{_ID}:delegate"),
        ("POST", rf"policies/{_ID}:approve"),
        ("POST", rf"connectors/{_ID}/tools/{_ID}:approve-change"),
        ("POST", rf"subjects/requests/{_ID}:approve(?:-erasure|-export)?"),
        ("POST", rf"config-changes/{_ID}:approve"),
        ("POST", r"admin/settings/preset"),
        ("POST", r"trail:reidentify"),
        # Re-enabling an app or changing who controls it (SR-03).
        ("POST", rf"killswitches/{_ID}:lift"),
        ("POST", rf"apps/{_ID}:(?:unfreeze|restore)"),
        # Deleting an app and its data for good.
        ("POST", rf"apps/{_ID}:erase"),
        ("PUT", rf"apps/{_ID}/owners"),
        # The deputy picker's choice is an owner change too (ADR-0060).
        ("PUT", rf"apps/{_ID}/deputy"),
        # Handing the accountability to another person is an owner change as well (ADR-0060).
        ("PUT", rf"apps/{_ID}/accountable"),
        # Redirecting or widening a data flow, or granting power (SR-02, SR-03).
        ("PUT", r"admin/settings"),
        ("PUT", rf"(?:connectors|data-sources|views|llm-models)/{_ID}"),
        ("PUT", rf"connectors/{_ID}/tools"),
        ("POST", rf"connectors/{_ID}/tools/{_ID}:pin"),
        ("PUT", rf"config/{_ID}/{_ID}"),
        ("DELETE", rf"config/{_ID}/{_ID}"),
        ("POST", rf"admin/users/{_ID}/qualifications(?:/{_ID}:revoke)?"),
        ("POST", r"qualifications:import(?:-csv)?"),
        # Importing a catalog file replaces what people can take over (ADR-0120).
        ("POST", rf"app-catalog/sources/{_ID}:import"),
        # Reading or erasing personal data across apps.
        ("POST", r"subjects/(?:search|erase|journal:reapply)"),
        # Release 0.2 (contract section 2.7).
        ("POST", rf"admin/users/{_ID}:revoke-access"),
        ("POST", rf"works-council/feed/{_ID}:(?:object|withdraw-objection|record-agreement)"),
        ("PUT", r"admin/profile"),
        ("POST", r"me/deputies"),
        ("POST", r"me/data/requests"),
        ("POST", rf"apps/{_ID}:set-audit-relevant"),
        ("POST", r"admin/kiosk-devices"),
        ("PATCH", rf"admin/kiosk-devices/{_ID}"),
        ("POST", rf"admin/kiosk-devices/{_ID}:(?:revoke|enrolment-code)"),
    )
)


def _matches(rules: Sequence[Rule], method: str, path: str) -> bool:
    verb = "GET" if method.upper() == "HEAD" else method.upper()
    return any(verb == m and p.fullmatch(path) for m, p in rules)


def _caller_rules(caller: str | None) -> tuple[Rule, ...]:
    # Without a caller: a gateway of an older version during an update, or a
    # client the operator added to the callers. Both read tasks, nothing else.
    return TASK_RULES if caller is None else CALLER_RULES.get(caller, ())


def channel_allows(channel: str, method: str, path: str, *, caller: str | None = None) -> bool:
    """Whether ``channel`` (``shell``, ``cli``, ``builder``, ``tasks``, ``me``) may send ``method``.

    ``me/section`` belongs to the channel ``me`` alone, and ``me`` reaches nothing else.
    ``caller`` is the calling module of the channel ``tasks`` and counts nowhere else.
    """
    if _ME_SECTION.fullmatch(path):
        return channel == "me"
    if channel == "shell":
        return True
    if channel == "tasks":
        return _matches(_caller_rules(caller), method, path)
    if channel not in {"cli", "builder"}:
        return False
    if _matches(_SHARED, method, path):
        return True
    return _matches(_CLI_ONLY if channel == "cli" else _BUILDER_ONLY, method, path)


def builder_reads(caller: str, method: str, path: str) -> bool:
    """Whether ``caller`` may send this request while builder clients are switched off.

    Only the workplace, and only the routes that read without building.
    """
    return caller == WORKPLACE_CALLER and _matches(_WORKPLACE_READS, method, path)


def caller_query_allowed(channel: str, path: str, query: str) -> bool:
    """Whether the channel ``tasks`` may send this raw ``query`` with an allowed ``path``.

    The app list takes exactly one query; a search or a next page is nobody's
    need. The task routes refuse every query themselves.
    """
    return channel != "tasks" or path != APP_LIST_PATH or query == APP_LIST_QUERY


def needs_step_up(method: str, path: str) -> bool:
    """Whether a request must come from a recent interactive sign-in."""
    return _matches(STEP_UP_RULES, method, path)
