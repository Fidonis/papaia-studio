---
status: accepted
date: 2026-12-24
decision-makers: platform product owner, papaia Studio maintainers
consulted: maintainers of the core, Flow, Data, Me and the workplace (their released code)
informed: operators through deploy/papaia-addon/README.md, docs/operations/configuration.md and the CHANGELOG
---

# Studio finds Flow and Data in the catalog, limits its callers by name and translates the base roles

## Context and problem statement

Studio can start Flow workflows, show Data figures and give its tasks to Me. In the delivered add-on
none of that worked: no Flow or Data setting was passed, no `exposes` entry carried the audience
`papaia-studio`, and nobody told the gateway's roles from those the core creates
(`studio-member`, `studio-author`, `studio-reviewer`, `studio-admin`). An operator had to type six
settings per neighbour that the core already publishes in `platform/services.json`.

## Decision drivers

- Installing a module and confirming its pairing is all an operator does.
- A missing, stopped or older neighbour is a quiet state, never an error page or a failed start.
- A person's token goes only to the module that owns the audience.
- What another module may read is decided by name and checked twice (SR-06).
- Administering Studio must not carry a duty that exists to check administrators.
- Installations with explicit settings keep working unchanged.

## Considered options

- The gateway derives its links from the platform catalog.
- The core writes the settings into the add-on's environment at install.
- The operator keeps typing the settings; the documentation explains them.

## Decision outcome

Chosen option: "the gateway derives its links from the platform catalog", because the file is
already mounted, is checked by the shared contract package and changes while Studio runs.

### Links

`papaia_studio_gateway.suite_links.SuiteLinks` answers at every use where Flow and Data are:

1. Explicit settings (`PAPAIA_STUDIO_FLOW_*`, `PAPAIA_STUDIO_DATA_*`) win.
2. An explicit off wins as well (`PAPAIA_STUDIO_FLOW_TASKS_ENABLED=false`,
   `PAPAIA_STUDIO_EGRESS_ENABLED=false`). The default `false` does not count as one.
3. Otherwise the catalog decides, in the mode `suite` only.

Flow is the entry with the audience `flow` that declares `GET /api/v1/me/tasks`, Data the entry with
the audience `papaia-data`. An entry counts only when the suite's register gives the audience to its
provider, or the core provides it. Address and scheme are taken as listed; under the profile `kritis`
Flow is listed with `https`, and `SuiteTransport` checks these hosts, and no others, against the
platform CA. The exchange uses the gateway's own sign-in client and asks for exactly one audience per
token. Web hooks and mail keep their own switches.

A listed module is treated as not connected, quietly for people and named by `doctor`, in two cases:

- its `azp` list, which the core renders from the confirmed pairings, does not name the gateway. Without
  a list nobody knows, and the identity provider decides: a refused exchange has the same effect and is
  tried again at the next use;
- the profile is `kritis` and the address is not `https`. A person's token never travels in clear. Typed
  addresses without `https` stop the start in this profile (ADR-0068).

### Callers

| Caller (`azp`) | Routes |
|---|---|
| `papaia-me`, `papaia-work`, `papaia-studio-gateway` | the two task routes |
| `flow-console` | the same, and `GET apps/catalog` with exactly `limit=200` |

The table is `papaia_studio_core.channels.CALLER_RULES`. The gateway refuses everything else with 403
and a security event; it passes the caller on in the signed claim `ty_caller`, and the control plane
checks caller, route and query again. Without the claim (a gateway of an older version, or a client the
operator added to `PAPAIA_STUDIO_TASK_SOURCE_CALLERS`) only the two task routes answer. The app list
for Flow is reduced to id, name and description and leaves out apps that exist as a preview only,
because a preview cannot serve a step.

Calls another module makes for a person no longer update that person's record in the control plane:
an exchanged token may lack groups or roles, and the sign-in in the console is what counts.

An exchange maps the claims of the exchanging client. The clients of Me and the workplace send no groups,
`flow-console` sends full paths where Studio's own client sends names. The gateway therefore adds the name
of every group given as a path, and takes the groups of the person's last console sign-in for a token
without any (`claims.complete_groups`). Roles always come from the token. The price: a group the person
lost since that sign-in still shows its apps by name in Me and the workplace; opening an app needs a
console session, which has the current groups. The level works the same way: the control plane keeps the one
of the last console sign-in with the person (`principals.qualification`, migration 0035) and uses it for a call
of another module whose token names none. Without it a reviewer saw every review in Studio and none in Me or
the workplace. The person reads the kept level under "My data".

### Roles

`papaia_studio_gateway.claims.BASE_ROLES`, applied before anything else sees the roles:

| Role in the token | Studio's roles |
|---|---|
| `studio-reviewer`, and in the mode `suite` also `reviewer` (older name) | `team_reviewer` |
| `studio-admin` | `platform_admin`, `connector_admin`, `inventory_admin` |
| `papaia-auditor` | `auditor` |
| `studio-member`, `studio-author` | none |

`reviewer` is too general a name for a company's own identity provider, where it would silently become
the right to approve releases; stand-alone it stays without effect, as before.

The original names stay in the set; all mapped names and their results are kept out of downstream
tokens. `studio-admin` never gives `killswitch`, `iso`, `iso_breakglass`, `dpo`, `dpo_reader`,
`privacy_coordinator`, `works_council`, `works_council_reader`, `data_owner` or `auditor`. Until the
suite's register knows them, these duty roles are created and mapped by hand.

### Network

The add-on offers the internal network `<project>-papaia-studio-modules`; the gateway is Studio's only
member. The gateway joins Flow's offered network while Flow is there. The range from which forwarding
headers are believed stays the app network. Data offers no internal network, and the gateway does not
join Data's app network, which has a route off the host (STU-13); Data stays unreachable until it
offers one.

### Consequences

- Good, because a fresh installation needs no setting for Flow, Data, Me or the workplace.
- Good, because a removed module disappears within 30 seconds, without a restart.
- Bad, because every platform administrator (`papaia-admin`) becomes a Studio administrator.
- Bad, because the core's realm sync takes the duty roles out of the gateway's token scope at every run;
  the operator has to map them again until the register names them.
- Bad, because Flow reaches Studio only once Flow joins the offered network, and until then its task list
  names Studio as not reachable: the shared collector finds the entry by its audience, and Studio cannot
  offer it to Me without offering it to Flow.

### Confirmation

- `services/gateway/tests/test_suite_links.py`: absent, stopped, running, explicit settings,
  explicit off, foreign providers, start without neighbours.
- `services/gateway/tests/test_task_source.py`, `services/control-plane/tests/test_task_source.py`
  and `packages/core/tests/test_channels.py`: every caller against the routes, in both services.
- `services/gateway/tests/test_role_mapping.py`: the role table and downstream tokens.
- `deploy/tests/test_addon_suite_links.py`: manifest, networks and README.
- `papaia-ctl addon run papaia-studio doctor`: one line each for Flow, Data and the task source.

## Pros and cons of the options

### The gateway derives its links from the platform catalog

- Good, because one checked file is the truth for every module and follows the running state.
- Bad, because the gateway has to judge which entry may receive a person's token.

### The core writes the settings into the add-on's environment

- Good, because the gateway would not change.
- Bad, because every installed, stopped or removed module would need a restart of Studio.

### The operator types the settings

- Good, because nothing changes.
- Bad, because the features stay off in practice, as they were.

## More information

[ADR-0066](0066-task-inbox-and-workflow-module-tasks.md) (task list and task source),
[ADR-0070](0070-every-papaia-connection-is-a-studio-source.md) (catalog),
[ADR-0071](0071-apps-start-flow-workflows-as-the-person.md) (starting workflows). Revisit when Data
offers a network, and when the suite's register names the duty roles.
