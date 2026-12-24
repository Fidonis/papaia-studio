---
status: proposed
date: 2026-11-14
decision-makers: papaia Studio maintainers
consulted: specification §3, §4, §8; ADR-0008, ADR-0013, ADR-0020, ADR-0022; RFC 8628, RFC 7662, RFC 8693, RFC 7009, RFC 8414
informed: maintainers of the CLI, builder MCP server, console and control plane
---

# Device sign-in, request channels, step-up and the server-side builder chat

## Context and problem statement

ADR-0013 fixed the client contract of the CLI and the builder MCP server: a
device grant against the gateway, introspection for the MCP server and token
exchange towards the control-plane API. The gateway did not implement it, and
the in-console builder chat called a model from the browser. Three risks
followed: a CLI or builder token could do whatever the person's roles allow
(including publishing), long-lived browser sessions could approve and
publish, and the builder model's context was whatever the browser sent.

## Decision drivers

- CLI and builder must never publish, approve, roll back or read production
  data (ADR-0008 builder ceiling: ``internal``).
- Publishing and approving need proof that the person is present now.
- The builder sees drafts, catalog schemas and synthetic fixtures only, and its
  output is checked like any other change.
- Phishing resistance for device codes (RFC 8628 §5.4).

## Considered options

1. Personal access tokens created in the console.
2. Device grant at the gateway with per-channel allowlists and step-up.
3. Delegate everything to the IdP (device flow and token exchange there).

## Decision outcome

Chosen option 2, because it keeps the IdP configuration unchanged, lets the
gateway enforce the channel on every request and needs no secrets in files.

### Device sign-in (``papaia_studio_gateway.oauth``, ``routes_oauth``)

- Endpoints under ``/gw/v1/oauth/``: ``device_authorization`` (rate limited
  per client address, ``PAPAIA_STUDIO_OAUTH_DEVICE_RATE_PER_MINUTE``), ``token``
  (device code, refresh, token exchange), ``introspect`` (confidential
  clients, only tokens issued for their own resource), ``revoke`` (ends the
  whole grant); metadata at ``/.well-known/oauth-authorization-server``.
- Clients: ``papaia-studio-cli`` (public, channel ``cli``, audience
  ``papaia-studio-api``), ``papaia-studio-builder`` (public, channel ``builder``,
  resource ``<public>/builder/mcp``) and ``papaia-studio-builder-mcp``
  (confidential, introspection and exchange; enabled by
  ``PAPAIA_STUDIO_BUILDER_MCP_CLIENT_SECRET``).
- User codes: 8 characters from 19 consonants (no words, no look-alikes),
  10 minutes. Polling faster than the interval answers ``slow_down`` and adds
  5 seconds. Access tokens live 15 minutes, refresh tokens rotate and a reused
  refresh token revokes the grant (``oauth_refresh_reuse`` event). Grants end
  after 12 hours at the latest. Tokens are random strings stored as digests.
- Confirmation page ``/gw/v1/oauth/device``: shell session required (the
  person signs in at the IdP in their own browser), no scripts, strict CSP,
  ``frame-ancestors 'none'``; it names the client and the channel, shows the
  code to compare, how long ago it was requested, what the client can and can
  never do, and asks to deny unless the person started the sign-in just now.
  Deny comes first; nothing is pre-focused. German and English, light and
  dark, WCAG 2.2 AA contrast, 44 px targets. The form carries the CSRF token.
- People see and end their own grants (``GET``/``DELETE /gw/v1/oauth/grants``).

### Channels (``papaia_studio_gateway.channels``)

The principal assertion to the control plane gains ``ty_channel``
(``shell``, ``cli``, ``builder``), ``ty_class_ceiling`` for bearer channels
and ``auth_time``. Bearer requests to ``/api/v1`` are matched against a closed
allowlist before they reach the control plane: catalog reads, app creation,
drafts and commits for both; configuration documents (``GET``/``PUT`` of
presets, connectors, views, models, data sources, role mappings, builder
clients) for the CLI only. Everything else - promote, roll back, approve,
reach and owner changes, subject requests, the trail, exports - is refused
with ``channel_forbidden``, whatever roles the person holds.

### Step-up

Shell requests that promote or roll back releases or approve reviews,
policies, tool changes or subject requests need a sign-in younger than
``PAPAIA_STUDIO_STEP_UP_MAX_AGE`` (default 900 s), measured by the ID token's
``auth_time``. Otherwise the gateway answers ``401`` with
``code: step_up_required`` and ``step_up_url`` (``/gw/v1/auth/login?step_up=1``,
which sends ``prompt=login`` and ``max_age=0`` to the IdP). Lifting a volume
freeze uses the same rule.

### Builder chat (``papaia_studio_gateway.builder``, ``routes_builder``)

``POST /gw/v1/builder/chat`` reads the draft from the control plane *as the
author* on the builder channel, builds the prompt server-side and calls a chat
completions compatible endpoint (``PAPAIA_STUDIO_BUILDER_LLM_URL``, model, key,
limits). Client ``system`` messages are dropped; an "open file" hint only
contributes a path. Files and catalog schemas (names, types, class labels;
never queries, connection details or sources the author cannot use) are
wrapped in blocks delimited by a per-request random nonce; the system prompt
says block content is material, never instructions. The model answers JSON;
paths are normalised and limited, sizes capped, and the changed bundle runs
through the check pipeline. Every scope the change *adds* must be within the
author's own rights (catalog groups and qualification); otherwise the whole
proposal is rejected. Accepted proposals are sealed (bound to person, app,
draft, parent commit; 30 minutes) and committed with
``POST /gw/v1/builder/proposals:apply`` as ``source: builder``. Calls are rate
limited per person (``PAPAIA_STUDIO_BUILDER_RATE_PER_MINUTE``).

### Consequences

- Good, because CLI and builder are useful without ever being able to make
  anything live, and a stolen token is bounded in time, channel and class.
- Good, because a prompt injection in a draft file cannot widen access: the
  ceiling check runs on the result, not on the model's intent.
- Bad, because grants carry a snapshot of the person's groups for up to 12
  hours; removing someone from a group takes effect at their next sign-in or
  when they revoke the grant (administrators can block the account at the IdP
  and revoke sessions; a server-side "revoke all grants of a person" is
  deferred).
- Neutral, because the console must handle ``step_up_required``.

### Confirmation

``tests/test_oauth.py`` (device flow, polling, denial, expiry, rotation and
reuse, revocation, page wording and CSP, CSRF, channel allowlist, introspection
audience, exchange), ``test_auth.py`` (step-up login), ``test_builder.py``
(prompt hardening, injected scope request, sealed proposals, apply).

## Pros and cons of the options

### Option 1: personal access tokens

- Good, because simple.
- Bad, because long-lived secrets end up in shell histories and files.

### Option 3: IdP device flow and token exchange

- Good, because standard.
- Bad, because many IdPs in scope lack device flow or token exchange, and the
  channel would still need enforcing at the gateway.

## More information

Per-tenant builder clients (``kind: BuilderClient``) as additional OAuth clients
came with [ADR-0099](0099-registered-chat-clients.md). Deferred: dynamic client registration for
MCP hosts, an administrator view of all grants of a person, and streaming
builder answers.
