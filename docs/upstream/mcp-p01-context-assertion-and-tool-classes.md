# MCP-P01: context assertion modes and tool access in the MCP servers

| | |
|---|---|
| Target | papaia MCP servers (Paperless, Qdrant, wiki, knowledge map, MS SQL) |
| Status | draft, not filed |
| IDs | Studio ADR-0034, ADR-0070 |
| Dependencies | None; ADDONS-P01 publishes the result. |
| Patch | per server |

## Problem

Studio sends a signed app context assertion with every tool call. Servers differ in whether they
verify it, and their tool listings do not say which tools write. Studio administrators classify
every tool by hand.

## Proposal

1. Each server supports the context assertion in modes `log` (verify and log, never refuse) and
   `enforce` (refuse calls without a valid assertion), set by one environment variable.
2. Tool listings carry an annotation `access: read | write | delete` and, where the server knows
   it, the highest data class a tool returns.
3. The deployed modes and annotations are published through `exposes:` (ADDONS-P01).

## Acceptance criteria (tests)

- `enforce`: a call without an assertion, with an expired one or with one for another audience is
  refused and reaches no backend.
- `log`: the same calls succeed and are logged once each.
- Every tool in the listing carries `access`; write tools are never annotated `read`.

## Security impact

Positive: a server in `enforce` mode cannot be called by a client that bypasses Studio's gateway
with a person's exchanged token alone.
