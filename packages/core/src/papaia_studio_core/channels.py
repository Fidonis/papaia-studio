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
  nothing else (security 1.4, "Aufgabenquellen").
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
from collections.abc import Sequence

__all__ = ["STEP_UP_RULES", "TASK_RULES", "channel_allows", "needs_step_up"]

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
#: weakening of tenant settings only *proposes*: a second person approves in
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

#: The two routes of a task source (``papaia.task-item/1``); a caller of the
#: channel ``tasks`` reaches no other route.
TASK_RULES = _rules((("GET", r"me/tasks"), ("GET", r"me/tasks/summary")))

#: The module API for the personal area (contract version 2): channel ``me`` only.
_ME_SECTION = re.compile(r"me/section(?:/[^/]+){0,4}")

#: Shell routes that need a recent sign-in.
STEP_UP_RULES = _rules(
    (
        # Making a change live or approving someone else's request.
        ("POST", rf"apps/{_ID}/releases/{_ID}:(?:promote|rollback|restore)"),
        ("POST", rf"reviews/{_ID}:approve"),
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
        # Redirecting or widening a data flow, or granting power (SR-02, SR-03).
        ("PUT", r"admin/settings"),
        ("PUT", rf"(?:connectors|data-sources|views|llm-models)/{_ID}"),
        ("PUT", rf"connectors/{_ID}/tools"),
        ("POST", rf"connectors/{_ID}/tools/{_ID}:pin"),
        ("PUT", rf"config/{_ID}/{_ID}"),
        ("POST", rf"admin/users/{_ID}/qualifications(?:/{_ID}:revoke)?"),
        ("POST", r"qualifications:import(?:-csv)?"),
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


def channel_allows(channel: str, method: str, path: str) -> bool:
    """Whether ``channel`` (``shell``, ``cli``, ``builder``, ``tasks``, ``me``) may send ``method``.

    ``me/section`` belongs to the channel ``me`` alone, and ``me`` reaches nothing else.
    """
    if _ME_SECTION.fullmatch(path):
        return channel == "me"
    if channel == "shell":
        return True
    if channel == "tasks":
        return _matches(TASK_RULES, method, path)
    if channel not in {"cli", "builder"}:
        return False
    if _matches(_SHARED, method, path):
        return True
    return channel == "cli" and _matches(_CLI_ONLY, method, path)


def needs_step_up(method: str, path: str) -> bool:
    """Whether a request must come from a recent interactive sign-in."""
    return _matches(STEP_UP_RULES, method, path)
