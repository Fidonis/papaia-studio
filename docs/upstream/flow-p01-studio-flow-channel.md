# FLOW-P01: reaching Flow from Studio as the person

| | |
|---|---|
| Target | `papaia-flow` |
| Status | draft, not filed |
| IDs | Studio ADR-0071, `docs/contracts/studio-flow.md` |
| Dependencies | Studio flow egress channel (done); CORE-P01 for the catalogue entry |
| Patch | follows when the Flow maintainers agree |

## Problem

Studio's gateway can start Flow runs and send signals as the signed-in person (`POST
/api/v1/runs`, `POST /api/v1/workflows/{name}/signals`). Three things are missing on the Flow
side: the Flow API is only on Flow's own networks, the token exchange needs the audience `flow`
on the Studio gateway client, and Studio cannot discover Flow.

## Proposal

1. A relay service (or an attachable alias) that exposes `flow-api` on a network Studio's add-on
   can join, without exposing Flow's internal networks.
2. A Keycloak audience mapper `flow` on the client `papaia-studio-gateway` (or a documented
   requirement for operators), matching `FLOW_OIDC_AUDIENCE`.
3. A catalogue entry `kind: flow_provider` with `url`, `audience: flow` and `token_exchange: true`.
4. Optional: a read tool for "my runs" so apps can show the state of runs they started.

## Acceptance criteria (tests)

- A token exchanged by the Studio gateway for audience `flow` is accepted by the Flow API, and the
  run's `started_by` is the person.
- The relay forwards only the Flow API paths, not metrics or control endpoints.
- A token for another audience is refused.

## Security impact

The relay widens reachability of the Flow API to Studio's network; Flow's own authentication and
permissions still apply per person. Studio sends no app or user ids in bodies.
