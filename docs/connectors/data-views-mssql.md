# Data views on Microsoft SQL Server

ERP, transport and warehouse management, production data acquisition and trade software in
medium-sized companies usually run on MS SQL Server. Release 0.2 adds it as a data-view source
(contract §4 M7, [ADR-0039](../adr/0039-sql-drivers-and-data-view-identity-modes.md)).

> The configuration snippets show the fields of the data catalog in YAML form. The authoritative
> schema is the control-plane API (`DataSourceIn`, `ViewIn` in `services/control-plane/openapi.json`)
> and the console's source form; check field names there before applying a file.

## How it works

- Driver: a pure-Python TDS client inside the gateway (no ODBC libraries in the image). Calls run in
  a bounded thread pool of the source's `pool_max_size`.
- Every connection is opened with `ApplicationIntent=ReadOnly`, isolation level
  `READ COMMITTED`, a lock timeout and a query timeout; at most `max_rows + 1` rows are read so
  truncation is detected.
- **Statement guard**, applied when the view is saved and again before every run: exactly one
  statement, starting with `SELECT` or `WITH`; no `INTO`, `EXEC`/`EXECUTE`, `OPENROWSET`,
  `OPENQUERY`, `OPENDATASOURCE`, `xp_` or `sp_` procedures, `WAITFOR`, `BULK`, `DBCC`, and no `;`
  outside string literals (comments are stripped first). A forbidden construct is refused with
  `422 view_sql_forbidden_construct` naming the construct.
- Parameters are written `:name` in the view and compiled to the driver's placeholders; values are
  never put into the SQL text.

## Set up a read-only login

On the SQL Server (by the database administrator, not through the platform):

```sql
CREATE LOGIN papaia_studio_reader WITH PASSWORD = '…', CHECK_POLICY = ON;
USE erp;
CREATE USER papaia_studio_reader FOR LOGIN papaia_studio_reader;
-- Prefer a dedicated schema of views over granting the base tables.
GRANT SELECT ON SCHEMA::reporting TO papaia_studio_reader;
DENY INSERT, UPDATE, DELETE, EXECUTE ON SCHEMA::dbo TO papaia_studio_reader;
```

`db_datareader` works too but grants every table of the database; a schema of curated SQL views
(`reporting.open_orders`, …) keeps the platform away from tables it does not need. The guard and the
read-only login are two independent barriers: an `INSERT` is refused by both.

## Register the source

In the console: Administration → Data catalog → Sources → "Add source", kind "Microsoft SQL
Server": host, port (1433), database, user, encryption, credential reference. Or as config:

```yaml
kind: DataSource
name: erp
spec:
  kind: mssql
  dsn_ref: mssql://papaia_studio_reader@erp-sql.example.internal:1433/erp?encrypt=on&trust_server_certificate=false
  credential_ref: env:PAPAIA_STUDIO_SECRET_ERP_PASSWORD
  pool_max_size: 4
```

- Encryption: `encrypt=on` with `trust_server_certificate=false` (TLS with certificate and host
  name checks). Unencrypted connections and `trust_server_certificate=true` are refused.
  `encrypt=strict` (TDS 8.0) is refused in 0.2 because the gateway's driver speaks TDS 7.4 only
  (ADR-0051); the source is rejected when it is saved, not at the first query.
- The password is referenced, never stored in the catalog. Allowed references start with
  `env:PAPAIA_STUDIO_SECRET_` or `file:/run/secrets/papaia-studio/`.
- A new source is a **pending creation**: it takes effect only after an administrator
  approves it, a second one while four eyes are on ([catalog-changes.md](../operations/catalog-changes.md)).

## Views over ERP tables

```yaml
kind: View
name: open-orders-by-region
spec:
  source: erp
  class: internal
  aggregating: true
  k_min: 5
  query: |
    SELECT region, COUNT(*) AS orders, SUM(net_amount) AS net_amount
    FROM reporting.open_orders
    WHERE region = :region
    GROUP BY region
  params:
    region: {type: string}
```

- Prefer aggregating views (`aggregating: true`, `k_min ≥ 5`): groups smaller than `k_min` are
  never returned, which is the rule for anything about employees.
- Bind parameters to the person where rows belong to people or teams: in the app manifest,
  `params: {region: {from_claim: department}}` makes the gateway fill the value from the person's
  token; the app cannot choose it.
- Keep the class honest. Customer master data is at least `partner_contact`, contracts and prices
  usually `confidential`.

## What "platform identity" means here

MS SQL views run with the platform's login (`identity: service`): the database sees
`papaia_studio_reader`, not the person. The person is limited by the view definition (groups,
claim-bound parameters, `k_min`), and people see the badge "Runs with platform rights". Such views
are capped by the preset's `service_view_max_class` (`internal` in the profiles `small` and
`professional`, `confidential` otherwise). See [data-views-identity.md](data-views-identity.md).

## Troubleshooting

| Symptom | Cause |
|---|---|
| `view_source_unavailable` | Network, certificate, login or timeout; the gateway log names the cause, the app does not |
| `422 data_source_dsn_invalid` | The DSN reference does not follow `mssql://user@host:port/database?encrypt=…` |
| `422 view_sql_forbidden_construct` | The view uses a construct the guard refuses; rewrite it as a plain `SELECT` or move logic into a SQL view on the server |
| `422 view_class_exceeds_service_max` | The view's class is above the preset cap for platform-identity views |

## Tests

Integration tests run against SQL Server 2022 Developer Edition in the Compose profile
`mssql-test`. They are pairing tests (`@pytest.mark.pairing`): the pull request run leaves them
out, `make test-pairing` runs them, and without `PAPAIA_STUDIO_TEST_MSSQL_DSN` they fail.
`make mssql-test-up` creates a throw-away test CA and server certificate
(`deploy/compose/mssql/make-test-cert.sh`, files under `deploy/compose/mssql/tls/`, ignored by
Git), starts the server with TLS and seeds it. The driver validates the certificate as in
production, so the tests name the test CA:

```bash
make mssql-test-up
# Read single values: the env file is not a shell script (values contain spaces).
env_value() { grep -E "^$1=" deploy/compose/.env | tail -1 | cut -d= -f2-; }
export PAPAIA_STUDIO_TEST_MSSQL_DSN="mssql://papaia_reader@localhost:$(env_value PAPAIA_STUDIO_MSSQL_TEST_PORT)/papaia_test?encrypt=on"
export PAPAIA_STUDIO_TEST_MSSQL_PASSWORD="Rd1-$(env_value PAPAIA_STUDIO_MSSQL_TEST_READER_PASSWORD)"
export PAPAIA_STUDIO_TEST_MSSQL_CA_FILE="$PWD/deploy/compose/mssql/tls/ca.pem"
make test-pairing
```

`services/gateway/tests/test_mssql_integration.py` covers, against the seeded orders: an
aggregating view with `k_min` (groups below k are suppressed, no k means no run), a parameter
bound to a claim that wins over app input and travels as a bound value, the statement timeout
(the connection is discarded and the source keeps working), and an `INSERT` refused once by the
statement guard and once by the `db_datareader` login itself.
`test_view_sources.py::test_mssql_against_a_real_server` checks the TLS connection.
