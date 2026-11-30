---
status: accepted
date: 2026-11-14
decision-makers: papaia Studio maintainers
consulted: specification §3, §4, §8, §9, §13; ADR-0012, ADR-0013, ADR-0015, ADR-0016, ADR-0017
informed: maintainers of every component
---

# Integration contract alignment after the first build

## Context and problem statement

The components of release 0.1 were built in parallel against the specification
and against contracts written down by each other (ADR-0012, ADR-0013,
ADR-0015, ADR-0016, ADR-0017). Integrating them showed four kinds of
divergence:

1. **Configuration names.** The control plane reads only `PAPAIA_STUDIO_CP_*`
   variables (ADR-0017), the deployments set `PAPAIA_STUDIO_*` names it ignores, and
   several variables that no component reads were documented and set
   (`PAPAIA_STUDIO_STS_ISSUER`, `PAPAIA_STUDIO_UPLOAD_TTL_DAYS`, `PAPAIA_STUDIO_CONFIG_DIR`,
   `PAPAIA_STUDIO_S3_*`, ...). A misspelt or unread setting silently leaves a service
   on its default.
2. **Token issuer.** The gateway STS uses `PAPAIA_STUDIO_PUBLIC_URL` as `iss`; the
   deployments told connectors to expect `<public URL>/gw`.
3. **Shell paths.** The console called `/gw/auth/*` and `/gw/api/v1/*`; the
   gateway serves `/gw/v1/auth/*`, `/gw/v1/session` and proxies `/api/v1/*`.
4. **Console and CLI routes against the control-plane API.** Both clients were
   written before the control plane's OpenAPI document existed. Many routes
   match; others are missing on the server or have a different shape.

## Decision drivers

- One source of truth per contract, checked by a test, never by review only.
- A gap must be visible and tracked, never hidden behind a client that pretends
  to work.
- Security-relevant settings (issuer, audiences, keys) must fail loudly when
  wrong.

## Considered options

- Rename the services' settings to whatever the deployments use.
- Align deployments and clients to the services, and add contract tests.

## Decision outcome

Chosen option: **the services own their contracts**; deployments, clients and
documentation follow them, and each contract is checked by a test.

- **Environment.** `deploy/tests/test_env_consumers.py` derives the names each
  component reads from its source (settings models and literal names) and fails
  when Compose or Helm set a `PAPAIA_STUDIO_*` variable that nobody reads. Only a
  small shared set (log level and format, public and user-content URLs, default
  tenant, syslog and OTLP targets) may be handed to every component.
- **Issuer.** The STS issuer is `PAPAIA_STUDIO_PUBLIC_URL`. Connectors
  (`PAPAIA_STUDIO_GATEWAY_ISSUER`) and the control plane
  (`PAPAIA_STUDIO_CP_PRINCIPAL_ISSUER`) are configured with exactly that value; the
  smoke test proves the principal assertion is accepted end to end.
- **Shell.** The console uses `/gw/v1/...` for gateway routes and `/api/v1` for
  the control-plane API (proxied by the gateway). The gateway's
  `GET /gw/v1/session` additionally returns UI hints (`user.roles`,
  `user.qualification` as asserted by the IdP, `user.department`); they only
  decide what the console offers, every right is still enforced server-side.
  `POST /gw/v1/security-events` records bridge observations with a closed set
  of kinds and no payloads.
- **Console routes.** `apps/console/test/contract.test.ts` calls every endpoint
  function and compares method and path template with the control plane's
  committed `openapi.json` and the gateway's routes. Routes the servers do not
  offer yet are listed in `KNOWN_GAPS`; the test fails if the list is wrong in
  either direction, so it shrinks as gaps close.
- **Config-as-code.** The control plane does not read configuration files at
  start-up, so the deployments no longer mount them into it or claim that it
  does. Documents are applied with `papaia-studio admin apply`; the control plane
  endpoints for that command are part of the open gaps below.

### Open gaps (release 0.1)

| Area | Gap | Effect |
|---|---|---|
| Console → control plane | ~~23 endpoint functions without a server route (`launch`, draft files and preview, publish preview, commit diff/restore, catalog facets and similar apps, quotas, works-council view, subject request list and approvals, kill impact as `POST`, quiz answers, `qualifications/self`, `trail/verify`, problem reports, tool pin)~~ | Closed by ADR-0023. |
| Console → control plane | ~~Response shapes are hand-written in `apps/console/src/api/types.ts` and differ from the OpenAPI schemas (for example `AppSummary` against `AppOut`)~~ | Closed by ADR-0026: types are generated from `openapi.json`; `KNOWN_GAPS` is empty. |
| Console → gateway | ~~`POST /gw/v1/builder/chat` is not implemented~~ | Closed by ADR-0021; typed in `apps/console/src/api/gateway.ts` (ADR-0026). |
| CLI → control plane | ~~Draft-centric routes of ADR-0013 (`/apps/{id}/drafts/{draft}/files|bundle|commits`, `GET /apps?slug=`, `PUT /{collection}/{name}?dry_run`)~~ | Closed by ADR-0023. Configuration documents are applied at `PUT /api/v1/config/{collection}/{name}?dry_run=` (the `/config` prefix keeps them apart from the typed catalog routes). |
| CLI, builder MCP → gateway | ~~OAuth device authorization, token introspection and exchange at the gateway (ADR-0013)~~ | Closed: the gateway serves the device flow; the metadata document `/.well-known/oauth-authorization-server` is routed to it by Compose, Helm and the papAIa add-on, and `papaia-studio login` is tested end to end against the Compose stack (`tests/smoke/smoke_flows.py`, `tests/e2e/full-stack/`). See ADR-0029. |
| Control plane → gateway store | ~~Subject search and erasure read the per-app store schemas, which the database grants only to the gateway role~~ | Closed: the gateway grants the control-plane role access (`PAPAIA_STUDIO_STORE_ERASURE_ROLE`); see ADR-0019. |

### Consequences

- Good: wrong or unread settings, a wrong issuer and new route divergences fail
  in CI instead of at runtime.
- Good: the standalone stack starts, signs a user in and passes the smoke test
  (`tests/smoke/smoke.sh`).
- Bad (resolved): the console was not usable end to end until the console gaps were closed;
  since ADR-0023, ADR-0026 and ADR-0029 the full-stack suite exercises it end to end.
  The intended direction (ADR-0015) is to generate the console's API types from
  `openapi.json` and to add the missing view endpoints to the control plane,
  rather than to grow hand-written types further.
