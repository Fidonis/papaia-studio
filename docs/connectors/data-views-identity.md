# Data views: whose identity reaches the source

A data view is a query the data owner defines once and apps call with parameters (spec §6.2,
[ADR-0006](../adr/0006-data-views-first-class.md)). Release 0.2 makes visible **whose identity**
the query runs with at the source, caps the class of views that run with the platform's own
login, and adds two modes in which the person's identity reaches the source
(contract §5 S5, [ADR-0039](../adr/0039-sql-drivers-and-data-view-identity-modes.md)).

> The configuration snippets show the fields of the data catalog in YAML form. The authoritative
> schema is the control-plane API (`DataSourceIn`, `ViewIn` in `services/control-plane/openapi.json`)
> and the console's source form; check field names there before applying a file.

## The three identity modes

The mode is a property of the **data source** (`identity`), and every view on that source inherits
it (`identity_mode`, read-only).

| `identity` | Who the source sees | Who limits rows | Sources | Shown to people as |
|---|---|---|---|---|
| `service` (default) | The platform's technical login | The view definition: groups, parameters bound to claims, `k_min` | `postgres`, `mssql`, `rest`, `file` | "Runs with platform rights" |
| `user_context` | The platform login, plus the person's user name and groups set for the transaction | The source's row-level security policies | `postgres` | "Runs with your rights" |
| `user_token` | The person, through an exchanged token | The source's own permissions (for example ERP authorisations, Power BI row-level security) | `rest` (also `dialect: odata`), `powerbi` | "Runs with your rights" |

The product promise is "always the signed-in person's rights down to the source". `service` views
are the documented exception: the platform's login reads the data, and only the view definition
narrows it. Therefore:

- the catalog card, the app data sheet and the frame bar show a badge "Runs with platform rights"
  for every `service` view an app uses;
- `service` views are capped: a view above the preset's `service_view_max_class` cannot be created
  or approved (`422 view_class_exceeds_service_max`), and an app scope on such a view is refused at
  call time (`service_view_class`). The floor: `service` views never carry `special` or
  `professional_secret`. The profiles `small` and `professional` cap them at `internal`, the
  workshop recommendation "user rights only" ([size-profiles.md](../governance/size-profiles.md));
- use `user_context` or `user_token` whenever the source can enforce rights itself.

## `user_context` on PostgreSQL

Per query, inside the same transaction and before the view query, the gateway runs:

```sql
SELECT set_config('papaia_studio.user', '<sub>', true),
       set_config('papaia_studio.groups', '["purchasing","north"]', true);
```

Both settings are transaction-local (`true`): they never leak into the next pooled query. The
source enforces row-level security policies that read them.

### Example

```sql
-- One-time setup by the database owner (not by the platform login).
CREATE ROLE papaia_studio_reader LOGIN PASSWORD '…' NOSUPERUSER NOBYPASSRLS;
GRANT USAGE ON SCHEMA sales TO papaia_studio_reader;
GRANT SELECT ON sales.orders TO papaia_studio_reader;

ALTER TABLE sales.orders ENABLE ROW LEVEL SECURITY;
ALTER TABLE sales.orders FORCE ROW LEVEL SECURITY;

-- A person sees the orders they own and the orders of their regions' groups.
CREATE POLICY orders_by_person ON sales.orders FOR SELECT TO papaia_studio_reader
USING (
  owner_login = current_setting('papaia_studio.user', true)
  OR region_group IN (
    SELECT jsonb_array_elements_text(
      coalesce(nullif(current_setting('papaia_studio.groups', true), ''), '[]')::jsonb)
  )
);
```

Requirements, checked by the gateway on first connect and on every pool refresh: the login is
neither superuser nor `BYPASSRLS`. If it is, the source is unusable (`view_source_unavailable`)
and a security event `view_source_bypasses_rls` is raised. Also make sure the login does **not own**
the tables (owners bypass row-level security unless `FORCE ROW LEVEL SECURITY` is set, as above).

Data source definition:

```yaml
kind: DataSource
name: sales-db
spec:
  kind: postgres
  dsn_ref: env:PAPAIA_STUDIO_SECRET_SALES_DSN
  identity: user_context
  user_context:
    user_claim: sub   # default; or email, preferred_username (see below)
    groups: true
```

Which claim names the person matters as much as the policies: whoever can change that value can
read another person's rows.

- `sub` (default) is the IdP's immutable subject. Use it whenever the table can store it.
- `email` is sent only when the IdP marks the address verified (`email_verified: true`); otherwise
  the call fails with `unavailable`. Microsoft Entra ID usually sends no `email_verified`, so use
  `sub` (the object id) there.
- `preferred_username` is safe only when people cannot edit their user name (Keycloak: realm
  setting "Edit username" off; most directories: administrator-managed). Check this before
  choosing it.

Until the third security review round the default was `preferred_username`. Sources saved without `user_claim`
now use `sub`; set `user_claim: preferred_username` explicitly if the policies compare user names
and the IdP keeps them fixed.

Views on `user_context` sources are not capped by `service_view_max_class`, because the source
decides per person.

## `user_token`

The gateway exchanges the person's token for the source's audience, with the same
`token_exchange` block as connectors and against the same allowlist of token endpoints
([catalog-changes.md](../operations/catalog-changes.md)). Used for OData services
([odata.md](odata.md)) and Power BI ([power-bi.md](power-bi.md)).

## Which mode to choose

| Situation | Mode |
|---|---|
| Aggregated key figures without personal data, curated by the data owner | `service`, class ≤ the preset cap |
| PostgreSQL with clear ownership per row or per group | `user_context` |
| The source has its own permission model and accepts OIDC tokens | `user_token` |
| ERP on MS SQL Server | `service` with a read-only login and narrow views ([data-views-mssql.md](data-views-mssql.md)); MS SQL has row-level security too, but the platform does not set a session context there in 0.2 |
| Files (DATEV exports) | `service` (the file has no notion of persons); restrict with view parameters bound to claims ([datev-csv-pattern.md](../guides/datev-csv-pattern.md)) |
