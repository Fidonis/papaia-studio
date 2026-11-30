---
status: proposed
date: 2026-11-14
decision-makers: papaia Studio maintainers
consulted: specification §8, §11; ADR-0008, ADR-0013, ADR-0018; internal security review 2026-11 (finding L4)
informed: maintainers of the gateway, the control plane and the console
---

# CLI and builder MCP server follow the services' contracts; console-only actions stay in the console

## Context and problem statement

ADR-0013 sketched the routes the CLI and the builder MCP server would call
(draft bundles, `:diff`, `:restore`, `:request-review`, server-side dry run).
The control plane implemented a different, smaller API (ADR-0018: the
services own their contracts): apps, named drafts, commits with a parent,
per-file reads, releases. Both clients still called the ADR-0013 routes and
were tested only against hand-written mocks, so nothing showed that they
would fail against the real server.

Two security properties also depended on the clients behaving:

- `POST /apps/{id}/releases` (request a release) promotes automatically when
  the capability diff is empty. A client that "requests review" this way can
  publish without a human click, against spec principle 8.
- Before this change the builder MCP server accepted any introspected token
  with the right audience and ceiling. A command-line token replayed against
  it, or a builder token against the CLI routes, was not distinguishable
  (security review finding L4, `ty_channel`).

How do the clients follow the real contracts, which actions do they leave to
the console, and what must the gateway provide?

## Decision drivers

- No data leaves through a client: effective rights stay
  user ∩ app ∩ data-class policy, and the builder ceiling stays `internal`.
- Publishing, promoting, rolling back and approving are human clicks in the
  console with a fresh sign-in, never a client call.
- A contract change on the server side must fail a client test immediately.
- No fake implementations: a missing server feature is named, not mocked
  into existence.

## Considered options

- Ask the control plane to add the ADR-0013 routes.
- Implement diff, restore and dry run in the clients over the existing
  routes, and test every request against `openapi.json`.

## Decision outcome

Chosen option: "implement in the clients over the existing routes", because
the needed information is already there (file sizes and contents per
commit), it adds no new server attack surface, and the OpenAPI document is
the single source of truth the tests can read.

### Client behaviour

- **push**: a new app is created with its files in one `POST /apps`
  (`via: cli|builder`); an existing draft gets one commit with the minimal
  change set (sizes compared first, same-size files compared by content).
  `parent` is the draft head; a moved draft answers `409 draft_moved`.
- **diff**, **restore**, **log**, **drafts**, **pull**: built from
  `GET .../commits`, `.../commits/{sha}/files` and `.../files/{path}`.
  Restore writes a new commit on top; history is never rewritten.
- **request-review** (CLI) and `request_publish` (builder) only read. They
  run the core checks locally against the live release to show the
  capability diff and risk tier, then print the console link
  `<server>/builder/<app_id>?draft=<name>&action=request-publish`.
- **rollback** shows which version would become live and prints
  `<server>/my-apps/<app_id>/versions?action=rollback`. The rollback itself
  needs the step-up sign-in of the console (gateway channel rules).
- **admin apply** reads server state, plans per document (create, update,
  unchanged, propose) and prints a unified YAML diff; `--dry-run` stops
  there. Presets go through `POST /policies` (four eyes) and end as
  `pending_confirmation`. Role mappings and builder clients are not managed
  by the API and are refused with an explanation (they are deployment
  configuration). `LlmBackend` documents are converted to `LlmModel` entries
  per alias.
- **Errors**: RFC 9457 problems are shown in plain language (en, de) with the
  reason code; `--json` prints `{"error": {message, code, status}}` on stdout.
  Exit codes: 1 user error, 2 server or environment error.

### Sign-in and channel

- The CLI signs in with the device authorization grant (RFC 8628) as public
  client `papaia-studio-cli`. Tokens go to the OS keychain; without one, to a
  `0600` file with a visible warning. `logout` revokes (RFC 7009) before it
  deletes. `doctor` checks keychain, file permissions, reachability, clock
  skew, login metadata, session and API access.
- The builder MCP server requires `ty_channel == "builder"` in the
  introspection response, in addition to `active`, `exp`, `iss`, `aud`,
  `sub`, `client_id` and `ty_class_ceiling`; calls to the control plane use a
  token exchanged for audience `papaia-studio-api` (RFC 8693).
- The channel is derived by the gateway from the registered client, never
  sent by a client. The gateway refuses console-only routes for `cli` and
  `builder` tokens before they reach the control plane.

### Consequences

- Good, because every client request in the tests is validated against
  `openapi.json` (path, query, body) and every fake response against the
  response schema; a route or schema change fails the client suite.
- Good, because no client code path can publish, promote, roll back or
  approve, and three independent guards say so: the route set test, a
  source scan for `:promote|:rollback|:approve`, and the gateway allowlist.
- Bad, because diff and restore need more requests than a server-side
  endpoint would (bounded by eight parallel reads).
- Bad, because `admin apply --dry-run` compares client-side projections; a
  server default the projection does not know shows as a spurious update
  until the projection learns it.

### Confirmation

`packages/cli/tests/test_contract.py` reads the control-plane OpenAPI
document, the gateway's OAuth metadata and route definitions, and the
channel allowlist on every run. Gaps that other components still have to
close are listed exactly (`KNOWN_ROUTE_GAPS`, `KNOWN_CHANNEL_GAPS`), so closing
a gap fails the test until the list is trimmed.

## More information

Open integration items at the time of writing:

- The gateway's OAuth server (`oauth.py`) is not yet routed in `app.py`
  (`/.well-known/oauth-authorization-server`, `/gw/v1/oauth/*`).
- The `cli` channel allowlist does not yet admit `PUT /connectors/{name}/tools`
  and `POST /policies`, which `admin apply` needs; it lists
  `role-mappings` and `builder-clients`, which the control plane does not
  offer.
- The console route `builder/:appId` does not yet read `draft` and `action`
  from the query; `my-apps/:appId/versions` does not yet read
  `action=rollback`.

Deferred: full German translation of all CLI output (problem messages are
translated; table headers and progress lines are English), and a server-side
dry run for configuration documents.
