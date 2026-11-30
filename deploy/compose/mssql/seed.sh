#!/usr/bin/env bash
# Seeds the MS SQL test server (Compose profile `mssql-test`) for the driver
# tests of release 0.2 (M7, ADR-0039). Idempotent; synthetic data only.
#
# Creates database `papaia_test`, table `dbo.orders` with synthetic rows and
# the login `papaia_reader`, which holds db_datareader only: the tests prove
# that an INSERT is refused both by the gateway's statement guard and by the
# login itself.
set -euo pipefail

sqlcmd=/opt/mssql-tools18/bin/sqlcmd
: "${MSSQL_SA_PASSWORD:?required}"
: "${MSSQL_READER_PASSWORD:?required}"

# -C: the test server uses its own self-signed certificate.
"$sqlcmd" -C -S mssql -U sa -P "$MSSQL_SA_PASSWORD" -b -v READER_PASSWORD="$MSSQL_READER_PASSWORD" -Q "
IF DB_ID('papaia_test') IS NULL CREATE DATABASE papaia_test;
"

"$sqlcmd" -C -S mssql -U sa -P "$MSSQL_SA_PASSWORD" -d papaia_test -b \
  -v READER_PASSWORD="$MSSQL_READER_PASSWORD" -i /seed/seed.sql

echo "mssql-seed: database papaia_test and login papaia_reader ready"
