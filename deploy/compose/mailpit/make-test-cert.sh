#!/usr/bin/env bash
# Creates the TLS material of the mail test overlay (docker-compose.mail-test.yml,
# S12 and M8): a throw-away CA and one server certificate for `mailpit`,
# `workflow-sink`, `localhost` and `127.0.0.1`. Mailpit then requires STARTTLS
# and the gateway validates its certificate and host name exactly as with a
# production relay (PAPAIA_STUDIO_SMTP_CA_FILE); the workflow stub serves HTTPS
# with the same certificate. Same approach as mssql/make-test-cert.sh (ADR-0054).
#
# Idempotent: existing material is kept. Output in deploy/compose/mailpit/tls/
# (ignored by Git: *.pem, *.key). Test use only; never for a real server.
set -euo pipefail

dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/tls"
mkdir -p "$dir"
if [[ -s "$dir/ca.pem" && -s "$dir/server.pem" && -s "$dir/server.key" ]]; then
  echo "mail test certificate: $dir (kept)"
  exit 0
fi

work="$(mktemp -d)"
trap 'rm -rf -- "$work"' EXIT

openssl req -x509 -newkey rsa:2048 -nodes -days 365 -sha256 \
  -subj "/CN=papaia Studio mail test CA" \
  -addext "basicConstraints=critical,CA:TRUE" \
  -addext "keyUsage=critical,keyCertSign,cRLSign" \
  -keyout "$work/ca.key" -out "$dir/ca.pem" 2>/dev/null
openssl req -newkey rsa:2048 -nodes -sha256 -subj "/CN=mailpit" \
  -keyout "$dir/server.key" -out "$work/server.csr" 2>/dev/null
printf '%s\n' \
  "subjectAltName=DNS:mailpit,DNS:workflow-sink,DNS:localhost,IP:127.0.0.1" \
  "basicConstraints=CA:FALSE" \
  "extendedKeyUsage=serverAuth" \
  "keyUsage=digitalSignature,keyEncipherment" >"$work/ext.cnf"
openssl x509 -req -in "$work/server.csr" -CA "$dir/ca.pem" -CAkey "$work/ca.key" \
  -CAserial "$work/ca.srl" -CAcreateserial -days 365 -sha256 -extfile "$work/ext.cnf" -out "$dir/server.pem" 2>/dev/null
# Mailpit (uid 10001) and the stub (uid 10001) read the key; the material is
# synthetic and protects nothing but the test connections.
chmod 0644 "$dir/server.key" "$dir/server.pem" "$dir/ca.pem"
echo "mail test certificate: $dir"
