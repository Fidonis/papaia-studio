---
status: accepted
date: 2026-11-15
decision-makers: papaia Studio maintainers
consulted: ADR-0006; workshop simulations (four of five need MS SQL; five of five objected to views with platform rights)
informed: data owners, operators
---

# A SQL driver interface with MS SQL support, and explicit identity modes for data views

## Context and problem statement

Data views ran only on PostgreSQL and REST, always with the platform's own login (`service_view`).
Most medium-sized organisations keep ERP, logistics and production data on MS SQL Server. And a
view with a platform login contradicts "always the person's rights" unless it is visible, limited
and avoidable.

## Decision drivers

- Read-only access, enforced by the platform and by the database login.
- No ODBC stack in the gateway image.
- Make the identity a view runs with explicit, visible and cappable.
- Offer a way to have the source enforce the person's rights.

## Considered options

1. A `SqlDriver` protocol with PostgreSQL (existing) and MS SQL (pure-Python TDS driver), a shared
   statement guard, and data-source `identity ∈ {service, user_context, user_token}`.
2. ODBC-based MS SQL access.
3. Only REST façades in front of MS SQL.

## Decision outcome

Chosen option 1. MS SQL uses `python-tds` in a bounded thread pool, read-only intent, timeouts and
a row cap; one guard per dialect allows a single `SELECT`/`WITH` and refuses execution, external
data and procedure constructs, checked at validation and before each run. Identity modes:
`service` (platform login; shown as "runs with platform rights" in catalog, data sheet and frame
bar; capped by the preset's `service_view_max_class`), `user_context` (PostgreSQL only: the gateway
sets transaction-local `papaia_studio.user` and `papaia_studio.groups`; the source's row-level
security filters; logins that bypass row-level security are refused), and `user_token` (REST,
OData and Power BI: the person's exchanged token is sent to the source).

### Consequences

- Good, because the commonest ERP database is supported without native dependencies.
- Good, because the identity of every view is visible and the platform-rights path is limited.
- Bad, because `user_context` needs row-level security work in the customer's database.
- Neutral, because pure-Python TDS is slower than native drivers; views are small by design.

### Confirmation

Guard tests per forbidden construct; MS SQL integration tests against a test container; PostgreSQL
tests with two people under row-level security and a refused bypass login; policy tests for the cap.

## More information

Contract §4 M7, §5 S5, §6 C4 and C9.

## Amendment 2026-11-16: C4 dropped

Backlog item C4 is dropped because no target system of that ERP vendor exists. The decision above is unchanged:
`user_token` still applies to REST sources with the generic `dialect: odata` (OData v2/v4, for
example Microsoft Dynamics 365 or Business Central) and to Power BI. The vendor-specific guide and
examples were removed; the generic guide is `docs/connectors/odata.md`.
