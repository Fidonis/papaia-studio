#!/usr/bin/env bash
# Creates the TLS material of the MS SQL test server (Compose profile
# `mssql-test`, M7): a throw-away CA and a server certificate for `localhost`,
# `127.0.0.1` and `mssql`. The gateway's MS SQL driver always validates the
# server certificate and host name (ADR-0051), so the driver tests need a
# certificate whose CA they can name (PAPAIA_STUDIO_TEST_MSSQL_CA_FILE).
#
# Idempotent: existing material is kept. Output in deploy/compose/mssql/tls/
# (ignored by Git: *.pem, *.key). Test use only; never for a real server.
set -euo pipefail

dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/tls"
mkdir -p "$dir"
if [[ -s "$dir/ca.pem" && -s "$dir/server.pem" && -s "$dir/server.key" ]]; then
  echo "mssql test certificate: $dir (kept)"
  exit 0
fi

work="$(mktemp -d)"
trap 'rm -rf -- "$work"' EXIT

openssl req -x509 -newkey rsa:2048 -nodes -days 365 -sha256 \
  -subj "/CN=papaia Studio MS SQL test CA" \
  -keyout "$work/ca.key" -out "$dir/ca.pem" 2>/dev/null
openssl req -newkey rsa:2048 -nodes -sha256 -subj "/CN=localhost" \
  -keyout "$dir/server.key" -out "$work/server.csr" 2>/dev/null
printf '%s\n' \
  "subjectAltName=DNS:localhost,DNS:mssql,IP:127.0.0.1" \
  "extendedKeyUsage=serverAuth" \
  "keyUsage=digitalSignature,keyEncipherment" >"$work/ext.cnf"
openssl x509 -req -in "$work/server.csr" -CA "$dir/ca.pem" -CAkey "$work/ca.key" \
  -CAserial "$work/ca.srl" -CAcreateserial -days 365 -sha256 -extfile "$work/ext.cnf" -out "$dir/server.pem" 2>/dev/null
# SQL Server runs as uid 10001 in its container and must read the key; the
# material is synthetic and protects nothing but the test connection.
chmod 0644 "$dir/server.key" "$dir/server.pem" "$dir/ca.pem"
echo "mssql test certificate: $dir"
