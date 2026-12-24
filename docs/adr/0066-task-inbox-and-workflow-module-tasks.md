---
status: accepted
date: 2026-11-20
decision-makers: papaia Studio maintainers
consulted: ADR-0035 (four eyes for catalog entries), ADR-0065 (governance workspace), proposal STUDIO-P01 of the workflow module, suite format papaia.task-item/1
informed: console, gateway and control-plane maintainers, operators of suite installations with the workflow module
---

# Task inbox and tasks of the workflow module

## Context and problem statement

Second-person work is spread over many pages: reviews, kill-switch confirmations, rule-set and
configuration proposals, branding changes, catalog entries, tool changes and data-subject
requests. People who hold one of these roles only learn about pending work from a notification or
by looking at each page. In suite installations the workflow module (papaia Flow) also has
approvals and form tasks for the same people, and proposes (STUDIO-P01) that both modules show each
other's open items in the shared format `papaia.task-item/1`.

STUDIO-P01 also asks that no connector reaches the workflow module's MCP surface with
`legacy_passthrough`: the person's token would arrive with this platform's audience, and the
workflow module would have to accept a foreign audience.

## Decision drivers

* One place that answers "what waits for me?", without moving any decision out of the page that
  shows the facts and records a reason.
* The list never widens what a person may see: the same rules decide as on the deciding pages.
* Data minimisation: an item carries ids, a title from fixed sentences, an app or entry name and a
  link; no content of a change, no person data of a subject request, no subject ids.
* A token minted for one audience never reaches another service.
* The workflow module may be absent, slow or down; the inbox must not break or mislead.

## Considered options

* Notifications only (status quo).
* A task inbox fed by Studio's own `GET /me/tasks`, with the workflow module's items fetched by the
  browser directly from the workflow module.
* A task inbox fed by Studio's own `GET /me/tasks`, with the workflow module's items fetched by the
  gateway with an exchanged token (chosen).

## Decision outcome

Chosen option: the gateway fetches the workflow module's items, because the browser holds no
token for the workflow module and must not get one, and because the gateway already performs
RFC 8693 exchanges through the token-endpoint allowlist.

### Studio's items: `GET /api/v1/me/tasks`

Answers `{"format": "papaia.task-item/1", "tasks": [...]}` with at most 2000 items, due ones
first (amended below: Studio as a task source). Each item has `id`, `source: "studio"`, `kind`, `title{de,en}`, `subject`,
`folder`, `href` (a console path), `created_at`, `due_at`, `risk_level`, `ref` (ids only) and
`decide{where: "studio", max_age_s, one_click: false}`. The endpoint needs no role; what it lists
follows from the caller's rights:

| Kind | Who gets it | Never |
|---|---|---|
| `review` | Open reviews where `my_roles` is not empty (ADR-0065), or claimed by the caller | The requester |
| `deputy_review` | Overdue reviews claimed by someone the caller currently stands in for | Anyone without a deputy record |
| `kill_confirmation` | Holders of `killswitch`, for unconfirmed active switches | The person who triggered it |
| `policy_change` | Platform administrators, for proposed rule sets | The proposer |
| `config_change`, `branding_change`, `catalog_change` | Platform administrators; data owners for catalog collections only | The proposer |
| `tool_change` | Data owners, for pending tool changes | The proposer |
| `privacy_request` | Privacy coordinators, for exports and erasures waiting for a second person | The person who started that step |

A data-subject request is listed without `subject`: its reference may name the person concerned,
and stays on the privacy page.

### The workflow module's items: `GET /gw/v1/me/tasks/flow`

Off unless `PAPAIA_STUDIO_FLOW_TASKS_ENABLED` is set together with the workflow module's API URL,
console URL, token endpoint, client id and client-secret reference (the settings refuse a partial
configuration). Then the gateway:

1. exchanges the session's IdP token for the audience `flow` (configurable) through the
   token-endpoint allowlist; Studio's own tokens never leave;
2. calls `GET /api/v1/me/tasks` of the workflow module, without following redirects;
3. passes on only the fields of `papaia.task-item/1`; an item without id, title or a relative
   `href` is dropped; `decide.one_click` is always false and `decide.where` is `flow`;
4. remembers the answer of a session for one minute and asks again only after that; nothing is
   stored beyond that minute or sent back.

Any failure answers `{"enabled": true, "reachable": false, "tasks": []}` and the console says
"Flow ist gerade nicht erreichbar". The console opens a Flow item in a new tab only when its link
stays below the configured https console URL, and shows no action for it.

### Console

"Meine Aufgaben" (`/inbox`) in the review section of the menu, for every role that can be the
second person (and Q4 champions), with the number of open items next to the entry (refreshed every
two minutes while the console is visible). The page lists Studio's items with kind, tier and
deadline and links to the deciding page; a second card lists the workflow module's items when it
is configured.

### No passthrough to the workflow module

`legacy_passthrough` is refused for a connector whose URL path is or ends with `/mcp/use` or
`/mcp/admin`, whatever the data class: by the control plane (422
`connector.passthrough_to_flow_refused`), by `papaia-studio admin apply` (shared core check) and by
the config-as-code test. Such connectors use `token_exchange` to the workflow module's audience.

### Consequences

* Good, because people see all their second-person work in one list without any new way to decide.
* Good, because the workflow module never receives a token for another audience, neither from the
  inbox nor from a connector.
* Bad, because the item list is computed on each call (reviews run the eligibility check of
  ADR-0065); capped at 2000 items and acceptable at current volumes.
* Neutral, because the path rule may also refuse passthrough to another server that uses the same
  paths; such a server can use `gateway_sts` or `token_exchange`.

### Confirmation

* `services/control-plane/tests/test_my_tasks.py`: per kind who sees an item and who does not
  (requester, triggering person, proposer, readers without a deciding role), no subject reference
  of a data-subject request in the item.
* `services/gateway/tests/test_flow_tasks.py` (replaced by `test_my_tasks.py`, see the amendment
  "one list through the collector").
* `test_subjects_and_catalog.py`, `test_release_02_rules.py`, `test_templates_configdocs.py` and
  `deploy/tests/test_config_as_code.py` for the passthrough refusal.
* Console `test/features/inbox.test.tsx`: links, no actions, Flow links only below the console URL,
  the "not reachable" note, the menu badge and the menu entry per role.

## Amendment: Studio as a task source (2026-11-23)

The list "Meine Aufgaben" is one list with one count in the personal area, Flow and Studio.
Flow, Data and Studio are its task sources; the contract package merges them
(`papaia.task-item/1`, contract `tasks.md`). Studio's part:

* `GET /api/v1/me/tasks` answers exactly `#/$defs/list` of the shared schema: no `truncated`
  flag (the console shows "there may be more" when the list holds 2000 items), texts made one
  line of at most 200 characters, names and ids reduced to the shared patterns, timestamps with an
  offset.
* `GET /api/v1/me/tasks/summary` answers `{"open", "overdue", "revision"}`: `overdue` counts items
  due before now, `revision` is a SHA-256 over the person and the list as listed, so it changes
  whenever the list changes and not when only time passes.
* Only the person's own tasks: who asks comes from the signed principal assertion alone; both
  routes refuse every query parameter (422 `query_not_allowed`). A review someone else has claimed
  is that person's task and leaves everybody else's list; an overdue one reaches the deputy.
* Other modules call these routes through the gateway with the person's token, exchanged for
  Studio's audience (`papaia-studio` by default). The gateway's channel `tasks`
  (`PAPAIA_STUDIO_TASK_SOURCE_ENABLED`, off by default) checks signature, issuer, the one
  audience, lifetime and `azp` against the allow list `papaia-me`, `flow-console`,
  `papaia-studio-gateway`; a service account's token is refused. Such a caller reaches the two task
  routes and nothing else: the gateway answers every other route with 403 and the security event
  `task_source_route_refused`, and the control plane checks `ty_channel: tasks` against the same
  shared table (`papaia_studio_core.channels.TASK_RULES`, SR-06).
* No new client, scope, role, network or volume. The realm must let `papaia-me` and
  `flow-console` exchange a person's token for Studio's audience (core allow list, security 1.4).

Confirmation: `services/control-plane/tests/test_task_source.py` (schema conformance, other
persons' tasks, overdue, revision, no query parameters, channel), `services/gateway/tests/
test_task_source.py` (the three callers, 403 on every other route, token checks, rate limit) and
`packages/core/tests/test_channels.py`.

The caller table changed since: `papaia-work` reads the task routes as well, `flow-console` also
lists the person's apps, and the add-on switches the channel on
([ADR-0091](0091-suite-connections-and-roles-from-the-catalog.md)).

## Amendment: one list through the collector (2026-11-23)

"Meine Aufgaben" in the console is now the same list with the same count as in the personal area
and Flow (STU-22, PLT-81, RE-71). The section "The workflow module's items" and the second card are
replaced:

* The gateway answers `GET /gw/v1/me/tasks` (session, same site, no query parameters, not for kiosk
  sessions, 20 calls per person and minute). It merges with the kit collector
  `papaia_kit.tasks.collect()` and nothing else. Studio's own tasks are read in process: the
  control plane's `GET /api/v1/me/tasks` and `/summary` with the principal assertion of the
  session, so the control plane still decides what the person sees. Flow and Data are read where
  the platform catalog (`PAPAIA_STUDIO_PLATFORM_SERVICES_FILE`) lists them, with the session's
  token exchanged for exactly `flow` or `papaia-data` (any other audience is refused before the
  issuer is asked) through the token-endpoint allowlist and the per-session cache of every
  exchange. `PAPAIA_STUDIO_FLOW_TASKS_ENABLED` and its exchange settings switch this on; without
  them, or without a catalog, the list is Studio's own and no hint is shown.
* The answer carries the items (title in both languages, module, kind, workflow, folder, created,
  due, tier), the collector's `count` and `overdue` (the sum of the sources' summaries) and its
  hint line per module that did not answer ("Flow ist gerade nicht erreichbar. Aufgaben aus Flow
  sind gerade nicht abrufbar."). Nothing is cached between requests; a stopped or unreachable
  module shows no older items.
* Where an item opens: Studio's own items at their console path; a build request at the Manager's
  role page; a Flow step served by a Studio app (`open_in` Studio, target `task`) at `/tasks/<id>`;
  any other item in its module's interface, from the catalog's `https` interface address, in a new
  tab. Without such an address the item names the module ("zu erledigen in Flow") instead of a
  link. No item carries `ref` or a deciding action.
* The console shows one card and puts the collector's count next to the menu entry, refreshed
  every 30 seconds while the console is visible and on every visit, so a task done elsewhere
  leaves within 60 seconds. `GET /gw/v1/me/tasks/flow` and the per-session minute of Flow answers
  are gone.

Confirmation: `services/gateway/tests/test_my_tasks.py` (Anna sees her Flow tasks, Ben and Carla
none; the count equals the one the collector gives Flow's console; links; Flow stopped or down;
no Flow; completion on the next read; one exchanged token per audience; revoked sign-in; session,
same-site, parameter and kiosk checks) and the console tests `test/features/inbox.test.tsx` and
`test/features/buildRight.test.tsx`.

## More information

The workflow module's proposal STUDIO-P02 (works-council items from modules) is not part of this
decision.

## Amendment: sources from the catalog (2026-12-24)

In the papaia stack nobody sets addresses any more: the gateway takes the exchange and the sources
from the platform catalog, and every module that declares the task routes is a source under its own
name. Data is left out without a hint while its host name does not resolve, because no network
joins the two yet. A task held for an absent person opens at `/tasks/<id>?deputy=1`. See
[ADR-0091](0091-suite-connections-and-roles-from-the-catalog.md).
