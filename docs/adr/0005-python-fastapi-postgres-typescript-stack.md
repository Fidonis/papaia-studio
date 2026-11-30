---
status: accepted
date: 2026-11-14
decision-makers: papaia Studio maintainers
---

# Python with FastAPI and PostgreSQL for services, TypeScript with React for the browser

## Context and problem statement

papaia Studio consists of a policy library, two API services (control plane, gateway), a static content
server, MCP servers, a CLI, an in-app SDK and a web console ([spec §2](../architecture/spec.md)).
Which languages, frameworks and data store keep the security-critical logic in one place, fit the
MCP ecosystem, and can be operated by typical enterprise IT?

## Decision drivers

- One implementation of the policy rules (effective rights, risk tiers, capability diff) used by
  services, CLI and builder MCP server alike, so that "check locally" equals "check on the server".
- First-class MCP client and server libraries.
- Strong static typing in both languages.
- A single, well-understood state store with transactions, row-level tenancy and simple backups.
- Familiarity for operators and contributors; long-term maintenance.

## Considered options

1. Python ≥ 3.12 (FastAPI, SQLAlchemy 2, Alembic, PostgreSQL) for services, library, CLI and MCP
   servers; TypeScript (React, Vite) for SDK and console
2. TypeScript everywhere (Node.js services)
3. Go for services, TypeScript for the browser
4. Java/Kotlin (Spring) for services, TypeScript for the browser

## Decision outcome

Chosen option: **1.**

- **Python** for `papaia_studio_core` (pure, no I/O), the control plane, the gateway, the app-host, the
  demo connector, the CLI and the builder MCP server, organised as a **uv workspace** with one lock
  file. Typed with `mypy --strict`, linted with `ruff`, tested with `pytest`.
- **FastAPI** for HTTP services (async, OpenAPI generated from types, Pydantic validation).
- **PostgreSQL** as the single state store (control-plane data, per-app store schemas, logs),
  accessed via **SQLAlchemy 2** with **Alembic** migrations; `tenant_id` on every row.
- **TypeScript** (strict) for the in-app SDK and the console (**React** + **Vite**), organised as
  **npm workspaces**; linted with `eslint`, tested with `vitest` and Playwright.

### Consequences

- Good, because the CLI, builder MCP server and services import the same `papaia_studio_core` and cannot
  diverge in policy decisions.
- Good, because the Python MCP SDK and FastAPI are mature and widely known.
- Good, because PostgreSQL covers relational data, JSON documents, per-app schemas and row-level
  security with one operational component.
- Bad, because two language toolchains must be maintained; this is accepted because the browser
  requires TypeScript anyway.
- Bad, because Python services need care for throughput (async I/O, horizontal scaling of the
  stateless gateway).

### Confirmation

The workspace layout, lint and type-check configuration live at the repository root and are enforced
in CI for every member.

## Pros and cons of the options

### TypeScript everywhere

- Good, because only one toolchain is needed.
- Bad, because the policy and data-processing ecosystem (spreadsheet/PDF export, data tooling) is
  weaker, and the security-critical core would share a runtime with the browser code's dependency churn.

### Go services

- Good, because of performance and small static binaries.
- Bad, because the policy library would have to be duplicated for the Python-based CLI and MCP
  tooling, or those rewritten, and MCP libraries are less mature.

### Java/Kotlin services

- Good, because of enterprise familiarity and a strong ecosystem.
- Bad, because of heavier runtime footprint and slower iteration for a small team; MCP support is
  less mature.
