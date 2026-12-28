# CONNECT-P01: Studio as a consumer of registry connections

| | |
|---|---|
| Target | `papaia-connect` |
| Status | draft, not filed; corrected 2026-12-24 |
| IDs | Studio ADR-0070 ("registry accounts are a later step") |
| Dependencies | a decision on who runs the calls (below) |
| Patch | none; Studio has no client for the registry |

## Problem

Some sources need a per-person account (a mailbox, a calendar, a file share) that the connection
registry holds. Studio apps cannot use them: Studio only knows token exchange against the platform
IdP.

## What the registry does

An earlier version of this proposal assumed a broker: Studio would call the registry with the
person's token, and the registry would call the target system. That is not how it works.

- The registry **hands out a credential** for one use, sealed to a key the calling service made for
  this call. The service opens it and calls the target system itself.
- It hands it only to a **service it knows** and only for an account the **person** (or their team)
  owns and released for that service, with the person's own token or a running mandate.
- No answer contains a readable credential, and every use is recorded.

A platform catalog entry of the registry is therefore no MCP server that Studio could connect.

## What follows for Studio

Studio's gateway would become a service that holds personal credentials, if only for one call, and
that speaks IMAP, WebDAV and other protocols. Both are outside of what the gateway does today: it
calls MCP servers and REST targets with short tokens. We do not plan this.

The way that fits both modules is a **tool server** between them: an MCP server for mail, calendar
or files that is a registered service of the registry, takes the person's token, fetches the sealed
credential for the call and applies the person's rights. The core renders it into the platform
catalog like every other entry, and Studio connects it with what it has.

## Proposal

1. The registry's documentation names this way for modules that only consume MCP servers.
2. The tool server for accounts of the registry declares its entry in the platform catalog
   (`kind: mcp`, `identity: [person]`, its own audience), so that Studio offers it without a change.
3. A missing release is an answer of its own ("not connected" or "consent missing") that an app can
   show, not a general error.
4. Release per app: Studio already sends which app asks (the context assertion). Whether a person
   releases an account per app or per service is a decision of the registry and the tool server.

## Acceptance criteria (tests)

- A call for a person without an account returns "not connected" and no data.
- Withdrawing the release takes effect on the next call.
- Neither Studio nor an app ever receives a credential, sealed or not.

## Security impact

Positive: no personal credentials in Studio, also not for the length of a call. The tool server is
the service that opens them; it needs the registry's rules for such a service.
