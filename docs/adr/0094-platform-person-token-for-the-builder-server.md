---
status: accepted
date: 2026-12-24
decision-makers: papaia Studio maintainers
consulted: ADR-0008 (data ceiling of builder clients), ADR-0021 (device sign-in and channels), ADR-0022 (channel claims), ADR-0044 (builder server as an exposes entry), ADR-0066 and ADR-0091 (task source and callers)
informed: papaia-work, papaia core and gateway maintainers, operators
---

# The builder server accepts the workplace's person token, checked by the gateway

## Context and problem statement

The add-on offers the builder MCP server to the suite as the entry `studio.builder`: address
`papaia-studio-builder-mcp:8090`, audience `papaia-studio-builder-mcp`. The workplace
(`papaia-work`) shows widgets on its start page and offers tools in conversations. It calls such an
entry as the person who looks at the page, with a token of the platform's identity provider that
was exchanged for exactly that audience.

Until now the offer was a dead end. The builder server refused the internal host name, and then the
token: it accepts only the opaque tokens that Studio's gateway issues after a device sign-in. A
person who is already signed in to the platform would have had to sign in a second time for a tile
that says "My apps".

## Decision drivers

- No second sign-in for a person the platform already knows.
- The builder server keeps trusting one party only: Studio's gateway.
- What a chat client may do through the builder server does not grow, and neither does what any
  other token may do.
- Nothing lasts longer than the platform's own token.

## Considered options

1. The gateway verifies the platform token and answers for it in the two places the builder server
   already asks: introspection and token exchange.
2. The builder server verifies platform tokens itself.
3. The workplace does the device sign-in for each person.
4. The workplace reads the console API directly.

## Decision outcome

Option 1. `papaia_studio_gateway.platform_builder` verifies the token with the verifier of the
channel `tasks`, so there is one implementation of the rules:

- signature against the sign-in issuer's keys with an asymmetric algorithm;
- exactly one audience, `papaia-studio-builder-mcp`;
- `azp` exactly `papaia-work`. This is a constant and no setting: another caller is a decision;
- a person: `sub` present and no `client_id`;
- a lifetime of at most 300 seconds.

The claims are mapped with the gateway's claim mapping. The path exists only in the papaia stack
(`PAPAIA_STUDIO_MODE=suite`) with a configured builder client; without both nothing changes.

**Who may present it.** Only the authenticated client `papaia-studio-builder-mcp`, at
introspection and at the exchange (RFC 8693). The general introspection the API proxy uses never
looks at a platform token, so the same token opens neither the console API nor the task routes nor
the command-line routes.

**What it yields.** Introspection answers in the shape of a builder token (issuer, resource URL,
client `papaia-work`, channel `builder`, ceiling `internal`, end of the token) and additionally
names the person's language (`locale`), as it now does for every token. The exchange opens an
internal grant of the channel `builder` and returns the usual API token, which ends with the platform token. There is
never a refresh token. The grant is no device sign-in and does not appear in the person's list of
devices. Its id is derived from the signed part of the token, so asking again finds the same grant
and a revoked one stays revoked however the token is written; the same API token is handed out
again instead of a new one.

**Inactive persons.** A person the directory knows as inactive is refused at every introspection
and exchange. A person it does not know yet is new to Studio and is accepted. An unreachable
directory does not refuse: the token lives five minutes at most, and every tool reads through the
control plane.

**Host name.** The server additionally accepts `<client id>:<port>`, the service name under which
the catalog offers it. The protection against DNS rebinding stays on for every other name.

**Tools for the start page.** `list_my_apps` (favourites or recently used) and `list_my_tasks`
(the number of open tasks in Studio and the first titles) answer in the two shapes of a widget.
Tasks carry a title and since when they wait; no subject, folder or reference. They never include
tasks of other modules, which the workplace reads from those modules. Every answer names its data
class, `internal`.

**Builder clients switched off.** The preset field `builder_clients_enabled` covers building from
programs outside Studio. For chat clients everything stops. The workplace is a module of the
platform and shows a person their own lists, so its three reading tools (`find_apps`,
`list_my_apps`, `list_my_tasks`) stay; every other tool is refused. The gateway enforces this per
request on the routes behind the tools (`papaia_studio_core.channels.builder_reads`), so a token
issued earlier gains nothing. Introspection names the state (`ty_builder_clients`: `on`, `off`,
`unknown`) and the builder server answers with the reason; a missing value or a policy that cannot
be read counts as off. The exchange stays open for the workplace, because reading needs it.

### Consequences

- Good, because the workplace shows Studio's apps and tasks without a second sign-in.
- Good, because the builder server's own checks and the sign-in of chat clients are unchanged.
- Good, because a revocation of the person ends these grants like all others.
- Bad, because the gateway is asked once more per call; the answers are small and stay inside the
  add-on.
- Neutral, because in the workplace a person can also use the builder's writing tools, with the
  same limits as in a chat client: drafts only, nothing above `internal`, never publishing. Which
  tools are offered there, an administrator of the workplace approves tool by tool.

### Confirmation

`services/gateway/tests/test_platform_builder.py`: every rule above with a negative test, the
clients that may not present the token, the surfaces that stay closed, no refresh token, no rows
piling up, and one test in which the workplace's token reaches the tools through builder server,
gateway and control plane. `test_builder_clients_switch.py` in both packages: the switch.
`packages/builder-mcp/tests/test_my_lists.py`: the answers against the
rules of the widget contract, the internal host name and refused other names.

## Pros and cons of the other options

- **The builder server verifies itself:** a second place with keys, issuer and claim mapping, and
  two answers to the question of who a person is.
- **Device sign-in per person:** a confirmation for a tile, and long-lived tokens in another
  module.
- **Reading the console API directly:** the workplace would need Studio's audience and more routes
  than the two tools need; the catalog's approval per tool would not apply.
