# papaia Studio

**Governed internal apps, self-hosted.**

[![CI](https://github.com/Fidonis/papaia-studio/actions/workflows/ci.yml/badge.svg)](https://github.com/Fidonis/papaia-studio/actions/workflows/ci.yml)
[![Security](https://github.com/Fidonis/papaia-studio/actions/workflows/security.yml/badge.svg)](https://github.com/Fidonis/papaia-studio/actions/workflows/security.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Status: 0.3.0](https://img.shields.io/badge/status-release%200.3.0-orange.svg)

> **Status: release 0.3.0 (pre-1.0).** Interfaces and data model may still change between minor releases. Not yet recommended for production.

papaia Studio is a self-hosted platform on which employees build, share and run small internal
applications (dashboards, forms, calculators, assistants) under central governance. Every app is
inventoried, versioned, reviewed by risk, bound to the qualification of its authors, and reaches
company data only through one policy-enforcing gateway.

papaia Studio is fully open source under the [MIT License](LICENSE). There is no paid tier and no
feature held back.

## The problem: tool sprawl

Every organisation runs on a hidden layer of self-made tools: spreadsheet macros, desktop
databases, ad-hoc web pages, scripts on a shared drive, and increasingly small apps generated
with an LLM in minutes. They solve real problems quickly, but nobody knows how many exist, who owns
them, which data they touch, or whether they still work when their author leaves.

Banning them does not work; people build them anyway. papaia Studio gives them a better place to live:

- the speed of building something yourself,
- with the controls that IT security, data protection, auditors and works councils require.

## Key capabilities

| Capability | What it means |
|---|---|
| **Sandboxed apps** | Apps run in an opaque-origin iframe: no cookies, no storage, no network. They talk to the platform only through a versioned SDK over `postMessage`. |
| **One enforcing gateway** | Every data, LLM, storage and export call passes the gateway, which evaluates *user rights ∩ app permissions ∩ data-class policy ∩ author ceiling* on every call. |
| **No credentials in apps** | The browser never sees an identity-provider token. The gateway mints short-lived, audience-bound tokens per downstream call. |
| **Data classes** | Eight ordered classes from `public` to `professional_secret`, attached to connector tools, data views and collections; LLM routing follows the highest class in play. |
| **Risk-based review** | Review depth derives from data class × reach × capabilities. Only capability changes need a new human review; every change is an immutable version. |
| **Qualification as permission** | What an author may build depends on a verified qualification level, checked server-side on every path (UI, CLI, builder MCP server). |
| **Inventory and lifecycle** | Owners, deputies, recertification, leaver handover, inactivity reminders, and a register for legacy tools that are not hosted on the platform. |
| **Kill switch** | Stop a tenant, app, release, owner, connector, view or single scope within two seconds. |
| **Works-council-ready logging** | No content logging, pseudonymous access logs, aggregated usage only, break-glass re-identification with notification. |
| **Dashboards, screens, voice** | Built without code: dashboards with filters and comparisons, display apps that can only show data, and operation by voice or typed command. Voice needs a speech model the operator sets up; without it, typing works. |
| **Open formats** | Manifest and SDK protocol are public, versioned specifications. Apps, data, approvals and logs export to open formats. |
| **Any OIDC provider** | Keycloak, Microsoft Entra ID, Authentik, ZITADEL, ADFS. An add-on bundle for the papAIa stack is included. |

## Architecture

```
                        ┌────────────────────────────────────────────────────────────┐
  browser               │  shell origin (tools.example.com)                          │
                        │  ┌──────────────────────────────┐                          │
  user ───────────────► │  │ console (React)              │  session cookie (HttpOnly)
                        │  │  frame bar · catalog · admin │ ─────────────┐            │
                        │  │  ┌────────────────────────┐  │              │            │
                        │  │  │ sandboxed iframe       │  │              │            │
                        │  │  │ app bundle (opaque     │◄─┼─ postMessage │            │
                        │  │  │ origin, no network)    │  │  bridge      │            │
                        │  │  └────────────────────────┘  │              │            │
                        │  └──────────────────────────────┘              │            │
                        └──────────────────────────────────────────────── │ ───────────┘
                              ▲ bundles (separate domain)                 ▼
                        ┌─────┴──────┐                         ┌────────────────────┐
                        │  app-host  │                         │      gateway       │
                        │  static,   │                         │  BFF session · STS │
                        │  strict CSP│                         │  policy · RPC      │
                        └────────────┘                         │  LLM routing       │
                                                               └──┬──────┬──────┬───┘
                                        internal API (signed)     │      │      │  short-lived
                                    ┌─────────────────────────────┘      │      │  audience-bound JWT
                                    ▼                                    ▼      ▼
                        ┌────────────────────────┐        ┌──────────────┐  ┌──────────────────┐
                        │     control-plane      │        │ LLM backends │  │ connectors (MCP) │
                        │ registry · reviews ·   │        │ (catalog,    │  │ data views,      │
                        │ inventory · trail      │        │  by location)│  │ demo-connector   │
                        └───────────┬────────────┘        └──────────────┘  └──────────────────┘
                                    ▼
                              ┌──────────┐
                              │PostgreSQL│
                              └──────────┘
```

Every console page is a document of the gateway: it renders the papaia kit's frame (brand,
module switcher, navigation, page header) on the server, in the person's language and appearance,
and the console bundle runs inside it ([ADR-0084](docs/adr/0084-console-frame-from-the-gateway.md)).

Details: [technical specification](docs/architecture/spec.md) and the
[architecture decision records](docs/adr/).

## Quickstart (Docker Compose)

Requirements: Docker Engine with Compose v2, `curl` and `python3`. The stack ships a development
identity provider with synthetic users (Compose profile `dev`), so no external IdP is needed to
try it locally.

```sh
git clone https://github.com/Fidonis/papaia-studio.git
cd papaia-studio
deploy/compose/scripts/init-env.sh   # deploy/compose/.env with random secrets, mode 600
make compose-up                      # builds the images, starts the stack, waits for health
make smoke                           # checks health, JWKS, app-host headers, login, token checks
```

| URL | What |
|---|---|
| `https://papaia-studio.localhost` | Shell (console), gateway (`/gw`), control-plane API (`/api`, via the gateway) |
| `https://papaia-studio-apps.localhost` | User-content origin (app bundles) |
| `http://auth.localhost:8180` | Development Keycloak (profile `dev`) |

`*.localhost` resolves to the loopback address without DNS changes. The proxy issues
certificates from its own local CA; trust it or accept the browser warning (see
[deploy/compose/README.md](deploy/compose/README.md)). Sign in with one of the synthetic users
listed there (for example `q2-builder`) and the password `PAPAIA_STUDIO_DEV_USER_PASSWORD` from
`deploy/compose/.env`. `make compose-down` stops the stack and keeps the data volumes.

Status: sign-in, the console (user, author, reviewer, compliance and administration
areas), the builder, reviews with four eyes, the sandboxed runner, connector calls under policy,
labelled app storage, kill switches and the CLI device login work end to end against this stack.
`make smoke` and the full-stack Playwright suite (`tests/e2e/full-stack/`, Chromium, Firefox and
WebKit) check it; [ADR-0029](docs/adr/0029-integration-fixes-after-full-stack-run.md) records what
the full-stack run changed and what is still open.
For production, follow [docs/operations/installation.md](docs/operations/installation.md).

## Screenshots

Synthetic data from the development realm and the demo connector; all pages in light and dark,
desktop and mobile are in [docs/screenshots/en/](docs/screenshots/en/) (German: [de/](docs/screenshots/de/)).

| Catalog | App runner (dark) |
|---|---|
| ![Catalog](docs/screenshots/en/catalog-light-desktop.png) | ![Runner](docs/screenshots/en/runner-dark-desktop.png) |
| **Administration overview** | **Access simulation (mobile, dark)** |
| ![Administration overview](docs/screenshots/en/admin-overview-light-desktop.png) | ![Access simulation](docs/screenshots/en/admin-access-dark-mobile.png) |

## Components

| Path | Component | Technology |
|---|---|---|
| [`packages/core`](packages/core) | `papaia_studio_core`: manifest, scopes, data classes, risk, qualification, effective rights, capability diff, checks. Pure, no I/O. | Python |
| [`packages/sdk`](packages/sdk) | `@papaia-studio/sdk`: in-app client (postMessage RPC) and typings | TypeScript |
| [`packages/cli`](packages/cli) | `papaia-studio` CLI: init, dev, check, login, push, versions | Python |
| [`packages/builder-mcp`](packages/builder-mcp) | MCP server for chat clients: drafts, patches, templates, publish *request* | Python |
| [`services/control-plane`](services/control-plane) | Registry, versions, reviews, qualification, inventory, lifecycle, kill switches, governance trail | FastAPI, SQLAlchemy, PostgreSQL |
| [`services/gateway`](services/gateway) | BFF session, token service and JWKS, SDK RPC, connector proxy, LLM routing, app storage, access log | FastAPI |
| [`services/app-host`](services/app-host) | Static server for immutable app bundles on a separate origin | Python |
| [`services/demo-connector`](services/demo-connector) | MCP server with synthetic data for previews and training | Python |
| [`services/postgres`](services/postgres) | PostgreSQL 16 image: the official Alpine image without `gosu` | Dockerfile |
| [`apps/console`](apps/console) | Shell, app runner, catalog, builder, reviews, inventory, admin | React, Vite, TypeScript |
| `templates/` | Starter apps | |
| `deploy/` | Compose, Helm chart, papAIa add-on | |
| [`tests/e2e`](tests/e2e) | End-to-end and cross-browser sandbox tests | Playwright |

## Development

```sh
make bootstrap   # uv sync + npm ci + pre-commit hooks
make lint        # terminology, wording, licenses, static suite, skips, ruff, mypy, eslint, tsc, yamllint, shellcheck, hadolint
make test        # pytest + vitest + deployment and repository tests (pull request run)
make test-pairing  # tests that need a running environment, see CONTRIBUTING.md
make help        # all targets
```

Toolchain: Python ≥ 3.12 with [uv](https://docs.astral.sh/uv/), Node.js ≥ 22 with npm workspaces.

## Documentation

- [Technical specification](docs/architecture/spec.md)
- [Architecture decision records](docs/adr/)
- [Roadmap](docs/roadmap.md) · [Release 0.2 contract](docs/architecture/backlog-0.2-contract.md)
  What is left out (the two-hour rights proof against a real stack, a test against a
  real Entra tenant, measured sizing, offline reads and changes, approved write actions) is listed
  in the roadmap's deferred register; changes per release are in the [changelog](CHANGELOG.md).
- Guides: [using apps](docs/guides/end-user.md) · [building apps](docs/guides/builder.md) ·
  [reviewing](docs/guides/reviewer.md) · [administration](docs/guides/admin.md) ·
  [screens](docs/guides/display.md) · [voice input](docs/guides/voice.md) ·
  [reading documents](docs/guides/documents.md)
  (German: [docs/guides/de/](docs/guides/de/))
- [Templates, prompt pack and vetted libraries](templates/README.md)
- [Contributing](CONTRIBUTING.md) · [Governance](GOVERNANCE.md) · [Code of conduct](CODE_OF_CONDUCT.md)
- [Security policy](SECURITY.md)
- [Changelog](CHANGELOG.md)

## License

Copyright 2026 Fidonis GmbH and contributors. Licensed under the [MIT License](LICENSE).
Third-party material keeps its own license; see [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md).
