---
status: accepted
date: 2026-11-14
decision-makers: papaia Studio maintainers
consulted: ADR-0020, ADR-0021, ADR-0025; internal security review 2026-11 (second round)
informed: maintainers of the gateway, control plane, console, SDK and deployment artefacts
---

# Closing label oracles and single-person redirects

## Context and problem statement

The second review round attacked the running platform with the goal of
moving HR data to a person outside HR, or out of the platform. It found
three groups of weaknesses that the information-flow model of ADR-0020 did
not cover:

1. **Oracles.** Answers that depend on protected rows did not raise the frame
   label: the row count of `store.update` and `store.delete`, an empty
   `store.query` answer, the size of a table export, and whether a tool call
   failed. An app could binary-search a salary in about 17 calls with its
   frame still at `public`, then write the value into a public row.
2. **Unchecked sinks.** Tool arguments and REST view parameters left the
   gateway without any label check, so an app could send HR data to a
   connector that everyone can read.
3. **Single-person redirects.** One connector or platform administrator, or a
   phished CLI token of one, could re-point a connector, data source, view or
   LLM backend, relabel a view, or widen the tenant's link allowlist
   immediately, with no second person and no fresh sign-in. The control
   plane trusted every principal assertion as if it came from the console.

In addition, the console never created explicit frames, so per-iframe frames
and the frame forgery checks protected a path no real user took.

## Decision drivers

- No data may leave through an app (product priority 1); every rule must be
  provable by an automated test.
- Prefer a coarse rule that is obviously safe over a precise one that needs a
  proof per query shape.
- Changes that move data flows to a new place need the same four eyes that
  egress targets and tool protection already need (ADR-0021, M7).
- The gateway and the control plane must not disagree about which channel may
  do what.

## Decision outcome

### Probe labels and no write-down (store)

Every store operation that filters rows runs in one `REPEATABLE READ`
snapshot and computes the **probe label**: the join of the labels of every
row the reader can see in the table. Any answer that depends on the filter
(query rows and `next_page_token`, the count of an update or delete, the
size of a table export, an empty answer) raises the frame to the probe label
as well as to the returned rows' labels.

`store.update` and `store.delete` are refused with `ifc_store_write_down`
when a matched row's label is *below* the probe label (`Label.flows_to`):
changing or hiding a low row would signal high information to low readers.
The frame is raised before the refusal, because the refusal itself depends on
the rows. A serialization conflict maps to the `conflict` error.

Consequence: in a table that mixes HR and public rows, an HR reader can no
longer update or delete the public rows through an app. Apps that need this
keep separate tables per audience. We accept the loss of precision; a
per-predicate analysis would need a proof for every operator.

### Tool arguments and view parameters are sinks

Before a connector call, the frame label must flow to the destination label
(the tool's class plus its `required_groups` as one reader clause), or the
call is refused with `ifc_tool_argument_label`. The check applies to every
write or delete tool (the call itself is a signal even without arguments) and
to read tools whenever arguments are sent. `data.view` applies the same rule
to app-supplied parameters. The check runs before the confirmation of
destructive calls, so an app cannot learn anything from the confirmation
either.

The clearance gate for sources uses `source_gate`, which honours per-field
classes, and the frame is raised to the `result_bound` label *before* the
connector or view is called. A failing call (error, row-limit overflow,
token exchange failure) therefore taints the frame exactly like a successful
one. Text and scalar payloads whose class is above the reader's clearance are
withheld entirely instead of passing through with their class.

### Frames per iframe, required by default

The console creates one frame per mounted iframe (`POST /gw/v1/frames`,
memoised per app and release) and the SDK fetch transport sends it as the
`frame` field of every RPC body. If the frame cannot be created, calls fail
with `unavailable`; there is no fallback to the implicit frame.
`PAPAIA_STUDIO_IFC_REQUIRE_FRAMES` now defaults to `true`; operators with older
shells may set it to `false` until they upgrade.

### Four eyes for catalog and settings changes

Changes to *existing* connectors, data sources, views and LLM models that
touch protection (connector URL, audience, auth mode, token exchange; data
source DSN reference and base URL; view definition, class, required groups,
aggregation; LLM backend URL, location, maximum class) are stored as a
pending config change and answered with `202` and `pending_change_id`. The
entry in force stays unchanged. Harmless fields (`enabled`, descriptions)
apply directly. Creating an entry applies directly, because nothing uses it
until an app is approved for it.

Approvers are platform administrators or data owners, never the proposer.
Config-as-code (`PUT /api/v1/config/{collection}/{name}`) for these
collections only proposes as well. Tenant settings that weaken protection
(new link hosts, unlisted links, higher or removed budgets, a weaker anomaly
response) also need a second platform administrator.

### One channel and step-up table, enforced twice

The channel allowlist and the step-up rules live in `papaia_studio_core.channels`
and are method-aware. The gateway uses them before minting a principal
assertion. The control plane reads `ty_channel`, `ty_class_ceiling` and
`auth_time` from the assertion and enforces the same table again (`403
channel_forbidden`, `401 step_up_required`, `PAPAIA_STUDIO_CP_STEP_UP_MAX_AGE`,
default 900 s). Step-up now also covers lifting kill switches, unfreezing
and restoring apps, changing owners, tenant settings, catalog PUTs, tool
pins, config-as-code, qualification grants and subject searches. A contract
test walks every mutating control-plane route and fails unless it is in the
step-up table or in an explicit exemption list with a reason.

### Outbound URLs

Catalog URLs (connectors, data-source base URLs, LLM backends) refuse
link-local, unspecified and multicast addresses, cloud metadata host names
and non-canonical numeric hosts (`2852039166`, `0xa9.0xfe…`, IPv4-mapped
IPv6). Private networks stay allowed, because connectors usually live there;
the second person who approves the change is the control.

### Smaller hardening in the same round

- The gateway believes `X-Forwarded-For` only from
  `PAPAIA_STUDIO_FORWARDED_ALLOW_IPS`; Compose and Helm set it, and Caddy sets the
  header from the real peer, so sign-in rate limits are per client again.
- Device-code decisions and redemption are conditional transitions: one
  approval yields exactly one grant.
- Outbound answers of REST views and LLM backends are capped at 16 MiB after
  decoding; unresolvable releases are remembered for 5 s; release caches are
  bounded; a per-session bucket sits in front of release resolution.
- The access simulator uses the same gates as real calls and reports notes
  (`ifc_fields_masked`, `ifc_rows_withheld`, `ifc_tool_argument_label`).
- A missing locale claim is reported as unknown instead of English.

### Consequences

- Good: the attacks of the review round are regression tests (gateway
  `test_ifc_attacks.py`, `test_postgres.py`, control plane
  `test_catalog_four_eyes.py`).
- Good: one rule table instead of two lists that drifted apart.
- Bad: mixed-audience store tables lose update and delete through apps.
- Bad: connector administrators need a second person for every redirect,
  which slows down migrations. Bulk changes go through config-as-code and one
  approval per change.
- Neutral: older shells that do not send frames need
  `PAPAIA_STUDIO_IFC_REQUIRE_FRAMES=false` until they are upgraded.

### Still open

- Grants and sessions of a deprovisioned person are not revoked actively
  (SR-10). The control plane already refuses assertions for deactivated
  principals, so control-plane calls stop at once; tool calls through an
  existing CLI or builder grant stop when the grant expires (at most 12 h).
  An internal "revoke everything of this subject" operation is planned.
- Answers of MCP connectors are limited by the MCP client's own message
  handling, not yet by the byte cap used for views and LLM backends.
- An operator-level egress allowlist for catalog URLs (beyond the refused
  address ranges) is not implemented.
