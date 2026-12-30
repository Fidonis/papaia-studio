---
status: accepted
date: 2026-12-24
decision-makers: papaia Studio maintainers
consulted: ADR-0008 (data ceiling of builder clients), ADR-0021 (device sign-in and channels), ADR-0023 (configuration documents), ADR-0030 (four eyes), ADR-0094 (platform person token)
informed: gateway, control-plane, console and builder server maintainers, administrators
---

# A registered chat client has its own id, switch and ceiling, for running tokens too

## Context and problem statement

ADR-0008 says that every external client is registered with a ceiling. The control plane stored such
registrations and served them to the gateway, but nobody read them: every program signed in as the
built-in client `papaia-studio-builder` with `internal`, and disabling one registration changed nothing.
The only switch that worked stops all programs of an organisation.

## Decision drivers

- A switch that is shown must work, also for tokens that already exist.
- Stopping something must be possible at once and for one person; opening something is not.
- Existing connections of the built-in client continue without a new step.
- What cannot be read never counts as allowed.

## Considered options

1. The gateway reads the registrations and applies them at every use of a grant.
2. Switching off revokes the grants of the client.
3. Remove the registrations and keep only the switch for all.

## Decision outcome

Option 1. Option 2 needs a second mechanism for the ceiling, races with sign-ins under way and ends
connections that a short stop should only pause. Option 3 leaves "stop this one program" without an answer.

- **Identity.** The name of the document is the OAuth client id. A registered id uses the existing device
  sign-in as a public client, under its own id and the registered name. Nothing else about the flow
  changes; the gateway still has no authorization endpoint.
- **Whose registrations.** The start of a device sign-in knows no person, so it looks the id up for the
  default tenant (`PAPAIA_STUDIO_TENANT_DEFAULT`) and refuses an unknown one with `invalid_client`. The
  confirmation page and every later step ask the tenant of the person.
- **Built-in client.** `papaia-studio-builder` works without a registration, with `internal`. A registration
  of that name switches it off or lowers it.
- **Order.** `OAuthServer.client_access` asks the tenant's switch (`builder_clients_enabled`) first, then the
  registration. Confirmation, token, refresh, exchange, introspection and every API request ask it. The new state
  `client_off` has its own text ("this program"). Refused tokens stay active in introspection and name the state,
  so the builder server can answer with the reason.
- **Ceiling in force** is the lowest of grant, registration and `internal`. It is worked out when a token is
  used and never written to the grant. A lowered ceiling therefore binds running tokens, a raised one
  never exceeds what the person confirmed. Lowered and raised again, a grant is back at that confirmed ceiling.
  The grant takes its ceiling when the program fetches its first token, within minutes of the confirmation.
- **Reading.** The registry is a document of its own, kept as long as the policy bundle and dropped with
  the policy version, which every change of a registration raises. Stale kill-switch state, an
  unreachable control plane or an answer without `enabled` give `unknown`, and `unknown` refuses.
- **Four eyes only for what widens:** a new enabled registration, off to on, `public` to `internal`. The rest
  applies at once and is on record as `config.applied`. It also withdraws a waiting change of the same
  registration; approved later, that change would silently undo the stop.
- **Reserved names.** `papaia-studio-cli`, `papaia-studio-builder-mcp` and `papaia-work` are programs of the
  platform (`422 builder_client_reserved`). papaia Work is governed by the platform pairing and the
  tenant's switch.

### Consequences

- Good, because one program can be stopped within seconds without stopping the others.
- Good, because a stop needs one person, and nothing opens without two.
- Bad, because registrations that had no effect so far take effect with the update. Administrators should look
  through the list.
- Bad, because an installation with several tenants must register an id in the default tenant, too, or the
  sign-in does not start.
- Neutral, because gateway and control plane must be updated together: a gateway that meets an older
  control plane refuses builder clients until it answers with `enabled`.
- Neutral, because an id is no proof of identity: public clients have no secret, and a program can present
  another registered id or the built-in one. The registration stops and limits honest programs and names them; what a
  program may do at all is bounded by the channel, the ceiling `internal` and the person's confirmation.

### Confirmation

`services/gateway/tests/test_registered_clients.py`, `services/control-plane/tests/test_builder_client_registry.py`,
`packages/builder-mcp/tests/test_builder_clients_switch.py` and
`apps/console/test/admin/builderClients.test.tsx`.

## More information

Not built: an authorization code flow for programs that connect through a browser redirect, such as LibreChat.
It is a new public protocol surface (redirect addresses, PKCE, consent, client registration) and needs
a security review of its own. Until then `librechat.yaml` of the add-on prepares the address only, and the
shipped registration of LibreChat is switched off.
