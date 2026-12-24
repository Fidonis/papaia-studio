---
status: accepted
date: 2026-11-14
decision-makers: papaia Studio maintainers
consulted: design review (RF-14), data protection officer role
---

# External builder clients receive data only up to class `internal`

## Context and problem statement

The builder MCP server lets any MCP-capable chat client create and patch drafts. Those clients send
everything they see — code, schemas, expectation tables, error messages, previews — to their own
LLM provider, possibly in a third country. papaia Studio cannot enforce its LLM data-class routing on a
client it does not control. Without a limit, the build path becomes the exfiltration channel the
platform is meant to close ([spec §11](../architecture/spec.md)).

## Decision drivers

- Client independence for builders.
- Data-class policy must hold on every path, or the path must not see the data.
- No real data in repositories anyway (VER-09).

## Considered options

1. Apply LLM routing policy to external clients by declaration
2. Data ceiling for external clients: demo data, schemas and fixtures only, up to class `internal`;
   real-data previews only in the console builder
3. No external clients

## Decision outcome

Chosen option: **2**.

- Every external client is registered (`kind: BuilderClient`) with a class ceiling; the default
  and maximum is `internal`. Unregistered clients cannot authenticate to the builder MCP server.
- The builder MCP server never returns real connector data, store content or real-data previews;
  `run_check` results are sanitised to codes and locations.
- Real-data previews and assisted building on real data happen only in the console builder, whose
  LLM calls go through the gateway and are routed by class (local/EU per preset).
- An organisation can switch external clients off (`builder_clients_enabled`). The gateway then refuses
  sign-in, tokens and requests; the command line and the console builder are not external clients
  ([what the switch covers](../governance/presets.md#what-builder_clients_enabled-covers)).
- Publishing remains a human click in the console (`request_publish` returns a link).

### Consequences

- Good, because the build path cannot leak more than `internal` data.
- Good, because developers keep using their preferred client for code work.
- Bad, because some debugging against real data must happen in the console.

### Confirmation

Builder MCP tests: tools never return store rows or connector results; class ceiling enforced per
client registration; `request_publish` cannot publish.

## More information

Requirement BLD-07; attack A24 in the threat model.
