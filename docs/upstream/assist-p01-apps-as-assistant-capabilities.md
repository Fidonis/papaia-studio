# ASSIST-P01: Studio apps as assistant capabilities

| | |
|---|---|
| Target | `papaia-assist` |
| Status | draft, not filed; the Studio side is implemented (ADR-0072, phases 1 and 2) |
| IDs | Studio roadmap items "Assist phase 1" and "Assist phase 2" |
| Dependencies | Studio: manifest `spec.assistant.queries`, review trigger `assistant_exposed`, gateway endpoint `/gw/v1/assistant/mcp` |
| Patch | follows; Studio's contract is in ADR-0072 and `docs/guides/de/assistenz-verbinden.md` |

## Problem

People ask the assistant questions that a Studio app already answers (stock levels, open
requests). The assistant cannot use apps, and there is no governed way to expose them.

## Proposal

1. Studio exposes apps whose owner consented and whose release passed review with the trigger
   `assistant_exposed`, through an MCP endpoint `/gw/v1/assistant/mcp` with `find_apps`
   (`papaia.find/1`) and one typed read tool per declared query.
2. Assist calls it with the person's token exchanged for audience `papaia-studio-assist` (exactly
   one audience, `azp` the gate, at most 300 s) and sends `X-Papaia-Assist-Context`: a compact JWS
   (`typ: papaia-assist-context+jwt`, ES256, `kid`) with `iss`, `aud` (the Studio audience), `sub`
   (the token's subject), `act.sub` (`assist:<id>`), `ty_tok` (SHA-256 of the bearer, base64url),
   `ty_room` (`direct` or `group`; missing means group), `iat`/`exp` (at most 60 s) and a single-use
   `jti`. The whole channel is off by default (`PAPAIA_STUDIO_ASSISTANT_ENABLED`); when it is on,
   the context is always required.
3. Group rooms receive public content only, unless Assist sends the signed member list of
   ASSIST-P02 (smallest common denominator up to 100 members). Every write (phase 2: drafts through
   `POST /gw/v1/assistant/drafts`, effect class `private_scope`) needs a confirmation card in
   Assist. Studio answers `{status: "prepared", link, name, tier, approver, reasons, expires_at}`;
   the draft is created only when the person opens the link and confirms in the console, never
   published, rate-limited and audited.
4. Tools: `find_apps` (`papaia.find/1`) and `<slug>-<query>` read tools with
   `annotations.readOnlyHint`, `_meta["papaia/data_class"]` and `_meta["papaia/contract_digest"]`
   (stable across re-releases of the same query, suitable as Assist's tool fingerprint).
5. Studio logs calls (decision log, channel `assistant`); Assist keeps counts only.

## Acceptance criteria (tests)

- A token for another audience, a missing or forged context header (when enabled) and an app
  without consent are refused.
- In a group room, a query returning data above `public` is refused.
- A draft without a confirmation is never sent; a confirmed draft creates an unpublished draft.

## Security impact

Widens who can read app data to the assistant path; mitigated by owner consent, review, the
person's own token, the public-only rule for group rooms and the confirmation card for writes.
