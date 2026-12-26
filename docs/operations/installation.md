# Installation

papaia Studio ships as container images and can be deployed with Docker Compose (single host) or Helm
(Kubernetes). A papAIa add-on bundle reuses the same images. This document gives the overview;
the authoritative files are in `deploy/`.

## Prerequisites

| Item | Requirement | Why |
|---|---|---|
| Shell domain | e.g. `tools.example.com`, TLS certificate | Console and gateway (`/gw`) share this origin |
| User-content domain | Recommended: a **separate registrable domain**, e.g. `example-apps.com`, TLS certificate. Allowed: `apps.<base domain>` | With a domain of its own, app bundles share no site with the shell, IdP or intranet (RUN-01). Under the base domain apps are separated from sign-in and administration less strongly; sandbox and CSP still apply. Never the shell host. One certificate covers all apps. |
| OIDC provider | Keycloak, Entra ID, Authentik, ZITADEL, ADFS, or other conformant provider | Login; claims for groups, roles, qualification |
| PostgreSQL | 15 or later (bundled in Compose; external supported in Helm) | Single state store |
| Container runtime | Docker 24+ with Compose v2, or Kubernetes 1.28+ | — |
| Optional | Redis (rate limits across replicas), S3-compatible object storage (bundles), SIEM (syslog/OTel), external KMS | — |
| Sizing (pilot, ≤ 500 users) | 4 vCPU, 8 GB RAM, 50 GB disk | LLM backends not included |

## Components

| Image | Role | Exposed |
|---|---|---|
| `papaia-studio-console` | Shell (React) | Shell domain `/` |
| `papaia-studio-gateway` | BFF, STS, RPC, policy, LLM routing, store, exporter | Shell domain `/gw`, `/.well-known/jwks.json` |
| `papaia-studio-control-plane` | Registry, reviews, inventory, trail, admin API | Internal only (via gateway) |
| `papaia-studio-app-host` | Static app bundles with strict headers | User-content domain |
| `papaia-studio-demo-connector` | Synthetic data for preview and training | Internal only |
| `papaia-studio-builder-mcp` | Builder MCP server for chat clients | Optional, internal or shell domain path |
| `papaia-studio-postgres` | PostgreSQL 16 of the Compose stack and the add-on; `pg_dump` of the chart's backup job | Internal only |

All images run as non-root with read-only root filesystems and carry an SBOM and signature. Verify
signatures before deployment (see [upgrades.md](upgrades.md#verify-images)).

## Docker Compose (standalone)

1. Copy `deploy/compose/.env.example` to `.env` and fill in the variables
   ([configuration.md](configuration.md)). Generate secrets with a CSPRNG, for example
   `openssl rand -base64 32`. Choose the size profile now with `PAPAIA_STUDIO_PRESET`
   (`small` up to about 50 people, `professional` for professional secrecy, `midsize` or
   `codetermined` with a works council, `large`); with only one administrator this is the way to
   start in `small` or `professional`
   ([size-profiles.md](../governance/size-profiles.md#with-one-administrator)). One administrator alone also needs
   `PAPAIA_STUDIO_FOUR_EYES=off`, or nobody can approve what they propose
   ([four-eyes.md](../governance/four-eyes.md)).
2. Register an OIDC client at your IdP:
   - redirect URI `https://tools.example.com/gw/v1/auth/callback`,
   - Authorization Code with PKCE, confidential client,
   - claims: `groups` (or app roles), optional `ty_qual`, department, tenant.
3. Configure DNS for both domains and the reverse proxy (`deploy/compose/` contains a Caddy example
   serving the shell domain and the user-content domain).
4. Start: `docker compose up -d`. Migrations run on control-plane start.
5. Apply configuration as code: `papaia-studio admin apply -f config/` (data sources, connector catalog,
   data views, LLM catalog; start from `deploy/config-examples/`). New entries wait for approval, by a second
   administrator while four eyes are on; after the approval run the command again, it adds the connectors' functions.
6. Smoke test: log in, open the catalog, run the `checklist` template against the demo connector,
   trigger and lift an app-level kill switch. On a test installation with the development identity
   provider, `make smoke` checks this automatically (health, headers, sign-in, CLI device flow,
   role-gated administration routes, runner and information-flow denials), and the full-stack
   Playwright suite drives the console in three browsers ([tests/e2e/README.md](../../tests/e2e/README.md)).
   Never run either against an installation with real people's data.
7. Check that `PAPAIA_STUDIO_APP_HOST_INTERNAL_SECRET` is set (`deploy/compose/scripts/init-env.sh`
   generates it): without it the app host cannot read the kill list and stays unhealthy.

**Address ranges.** The Compose stack makes eight networks and Docker picks their ranges, once its first ones are
used up from `192.168.0.0/16`. A range that covers addresses of your own network cuts every container on the host off
from them, also those of other products, while the host itself still reaches them. Before the first start name ranges
Docker may use in `/etc/docker/daemon.json`, outside your network, and restart Docker:

```json
{ "default-address-pools": [{ "base": "10.200.0.0/16", "size": 24 }] }
```

`docker network inspect` shows the ranges in use.

Network hardening on Compose hosts (no NetworkPolicies): restrict outbound traffic of the app-host
container to nothing, and of the gateway to the connectors, LLM backends and IdP, with host firewall
rules or a dedicated Docker network without default route.

## Helm (Kubernetes)

`deploy/helm/papaia-studio` installs the same components with:

- NetworkPolicies: app-host has no egress; gateway egress only to connectors, LLM backends, IdP,
  control plane;
- Pod Security Standard `restricted`;
- HorizontalPodAutoscaler for the gateway;
- external PostgreSQL via secret reference;
- optional Redis and object storage.

```
helm install papaia-studio deploy/helm/papaia-studio -n papaia-studio --create-namespace -f values.yaml
```

Replicas, disruption budgets and the shared volume: [high-availability.md](high-availability.md).

## papAIa add-on

`deploy/papaia-addon` contains the add-on manifest (`papaia-app.yaml`), a compose fragment, and
Keycloak client exports. On installation it registers the stack's MCP servers (document management,
vector search, wiki) as connectors and the stack's LLM proxy as LLM backend.

The papaia MCP servers (Paperless, Qdrant, wiki, knowledge map) are registered with
`token_exchange`: the gateway exchanges the signed-in person's session for a short-lived token of
the papaia Keycloak with the server's audience, and the servers validate the papaia Keycloak
issuer. Do not reconfigure them to another issuer. Only connectors registered with `gateway_sts`
(the demo connector and third-party servers that implement
[conformance.md](../connectors/conformance.md)) verify the gateway as token issuer, together with
audience and app claim (IAM-07). Servers that want to know which app called them can verify the
optional app context assertion ([context-assertion.md](../connectors/context-assertion.md), S1).

Prerequisites on the Keycloak side: Keycloak ≥ 26.2 with standard token exchange, one audience
mapper per server on the client `papaia-studio-gateway` (the add-on template contains them), and
session times that outlive the platform session (SSO session idle ≥ 1 hour, SSO session max ≥ 8
hours). How to prove the chain on a real stack, including that the *source* refuses what a person
may not see: [rights-proof-acceptance.md](rights-proof-acceptance.md). New connectors, data sources
and LLM models need an administrator's approval (four eyes: of a second one); the add-on registers its own connectors
from a read-only seed directory, so a one-administrator installation works
([catalog-changes.md](catalog-changes.md)).

## High availability

The gateway and control plane are stateless and can run as multiple replicas; PostgreSQL is the
single state store. For critical apps (criticality `high`) run:

- ≥ 2 gateway replicas behind a load balancer, Redis for shared rate limits,
- PostgreSQL with streaming replication and automated failover,
- bundles on replicated object storage.

Target values for an active/passive setup: RTO < 15 minutes, RPO per PostgreSQL replication
(OPS-07). A single-host Compose deployment is fail-closed: if the gateway is down, all apps stop.
Do not place processes on it that cannot tolerate this. The reference architecture, failover
expectations and the sizing method are in [high-availability.md](high-availability.md).

## Post-installation checklist

- [ ] Both hosts served with valid TLS; user-content host differs from the shell host (a different registrable domain is recommended).
- [ ] Response headers on the user-content domain match spec §3 (`connect-src 'none'` present).
- [ ] Role mapping: at least two `platform_admin`, one `killswitch`, DPO role assigned.
- [ ] Preset selected and version recorded; works-council agreement version entered if applicable.
- [ ] Backups scheduled and one restore tested ([backup-restore.md](backup-restore.md)).
- [ ] Logs forwarded to SIEM; trail anchor arriving daily ([monitoring.md](monitoring.md)).
- [ ] Kill switch tested end to end.
- [ ] `https://<shell>/.well-known/oauth-authorization-server` answers with the gateway's device
      endpoints, and `papaia-studio login --server https://<shell>` completes (CLI and builder clients).
- [ ] `https://<shell>/build/<app id>` opens the console builder, and the old address
      `https://<shell>/builder/<app id>` answers `308` to it (the proxy sends only
      `/builder/mcp` to the builder MCP server).
