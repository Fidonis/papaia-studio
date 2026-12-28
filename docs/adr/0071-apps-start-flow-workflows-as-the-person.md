---
status: accepted
date: 2026-11-30
decision-makers: platform product owner (Marko Boehm), papaia Studio maintainers
consulted: ADR-0035 (four eyes for new endpoints), ADR-0043 (egress channels), ADR-0070 (platform sources)
informed: papaia-flow maintainers
---

# Apps start Flow workflows as the person

## Context and problem statement

Studio apps collect requests (leave, purchases, defects) that should continue as a process in
papaia Flow. Today an app can only post a signed webhook (`workflow` egress), which Flow sees as
an anonymous system call: Flow cannot record who started the run, apply its own permissions or
show the run in the person's task list.

## Decision drivers

- The run must belong to the person who clicked, in Flow's own permissions and audit.
- Apps must not choose Flow addresses, workflows or signals; administrators allow each one.
- Data leaving an app passes the same label checks as every egress (ADR-0043).
- No new long-lived credentials; no user ids handed to apps.

## Considered options

1. Keep the webhook channel and let Flow trust a header naming the person.
2. A connector tool (`flow.start`) on a Flow MCP server.
3. A new egress channel `flow` whose targets name connector, workflow and mode; the gateway
   exchanges the person's token and calls the Flow API.

## Decision outcome

Chosen option: 3, because it reuses the egress gate (allowlist, label ceiling, reader clauses,
audit) and the existing RFC 8693 exchange, and needs nothing new in Flow.

- `EgressChannel.FLOW`; target fields `connector`, `workflow`, `mode` (`start` | `signal`),
  `signal` (signal targets only), `url` (Flow API base, `http` allowed for this channel only).
- The gateway exchanges the person's token through the target connector's `token_exchange`
  (audience `flow`) and calls `POST /api/v1/runs` or `POST /api/v1/workflows/{name}/signals`.
- The app gets back only `run_id`/`state` or `woken`.
- SDK `studio.flow.start` / `studio.flow.signal`; block `workflow` derives
  `{kind: egress, channel: flow, targets}`.
- Contract: [docs/contracts/studio-flow.md](../contracts/studio-flow.md).

### Consequences

- Good, because Flow sees the real person and enforces its own rules.
- Good, because every workflow an app may start is an administrator decision with four eyes.
- Bad, because each workflow needs its own target document.
- Bad, because the add-on still needs a relay to the Flow network and the `flow` audience mapper
  (upstream proposal).

### Amendment (ADR-0092)

`url` and `connector` are optional now, both or neither. Without them the gateway uses the Flow the
platform offers, and the channel `flow` is open without the switch for sending. That removes the
second document for the usual case. Four eyes for every target, the label checks and the fixed
workflow stay as decided here. Studio answers refusals of Flow with reasons of its own.

### Confirmation

Control-plane tests refuse incomplete and mixed targets and carry complete ones into the bundle;
gateway tests cover the exchange, the request shapes, the fixed signal, the label ceiling, unlisted
targets and missing connectors; SDK and block tests cover the API, bridge refusals and derivation.
