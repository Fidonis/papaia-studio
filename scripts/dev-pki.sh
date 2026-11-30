#!/usr/bin/env bash
# Development and test helper: a throwaway internal PKI in the layout of the
# suite PKI contract (docs/contracts/platform-pki.md).
#
# NOT FOR PRODUCTION. In an installation the certificates come from the suite
# PKI (the papaia core component, or an enterprise CA through the same paths).
# This script exists for the local demo and the deployment tests: it issues a
# private CA (ECDSA P-256, ten years) and leaf certificates (90 days) for the
# papaia Studio services that speak internal TLS.
#
# Usage: scripts/dev-pki.sh <pki-dir> [--ca-dir <dir>] [--chown] [--days <n>]
#
#   <pki-dir>   becomes PAPAIA_PKI_DIR: <pki-dir>/ca-bundle.crt and
#               <pki-dir>/papaia-studio/<service>/{ca.crt,tls.*,client.*,generation}
#   --ca-dir    where the CA key is kept (default <pki-dir>.ca); never inside <pki-dir>
#   --chown     give every service directory to its runtime uid (needs root)
#   --days      lifetime of the leaf certificates (default 90)
#
# Run it again to renew the leaf certificates; the CA is kept. Delete the CA
# directory to start over with a new CA.
set -euo pipefail

usage() { sed -n '2,23p' "$0" | sed 's/^# \{0,1\}//'; exit "${1:-0}"; }

[[ $# -ge 1 ]] || usage 2
[[ "$1" == "-h" || "$1" == "--help" ]] && usage 0
pki_dir="$1"
shift
ca_dir=""
do_chown=0
days=90
while [[ $# -gt 0 ]]; do
  case "$1" in
    --ca-dir) ca_dir="$2"; shift 2 ;;
    --chown) do_chown=1; shift ;;
    --days) days="$2"; shift 2 ;;
    *) usage 2 ;;
  esac
done
[[ -n "$ca_dir" ]] || ca_dir="${pki_dir%/}.ca"
mkdir -p "$pki_dir" "$ca_dir"
case "$(cd "$ca_dir" && pwd)/" in
  "$(cd "$pki_dir" && pwd)/"*)
    echo "dev-pki: the CA directory must not lie inside the PKI directory" >&2
    exit 2 ;;
esac
if [[ "$do_chown" -eq 1 && "$(id -u)" -ne 0 ]]; then
  echo "dev-pki: --chown needs root" >&2
  exit 2
fi

# service | roles (server,client) | extra DNS names | runtime uid
# Keep in sync with `pki:` in deploy/papaia-addon/papaia-app.yaml (a test checks it).
readonly SERVICES=(
  "papaia-studio-gateway|server,client|localhost|10001"
  "papaia-studio-control-plane|server|localhost|10001"
  "papaia-studio-app-host|client||10001"
  "papaia-studio-postgres|server|localhost|70"
)
readonly MODULE="papaia-studio"

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
umask 077

new_key() {
  openssl ecparam -name prime256v1 -genkey -noout -out "$work/raw.key"
  openssl pkcs8 -topk8 -nocrypt -in "$work/raw.key" -out "$1"
  rm -f "$work/raw.key"
}

# --- CA (created once) -------------------------------------------------------
mkdir -p "$ca_dir"
chmod 0700 "$ca_dir"
if [[ ! -s "$ca_dir/ca.key" || ! -s "$ca_dir/ca.crt" ]]; then
  new_key "$ca_dir/ca.key"
  cat > "$work/ca.cnf" <<'EOF'
[req]
distinguished_name = dn
prompt = no
x509_extensions = v3_ca
[dn]
CN = papaia development internal CA (not for production)
[v3_ca]
basicConstraints = critical, CA:true, pathlen:0
keyUsage = critical, keyCertSign, cRLSign
subjectKeyIdentifier = hash
EOF
  openssl req -new -x509 -sha256 -days 3650 -key "$ca_dir/ca.key" \
    -config "$work/ca.cnf" -out "$ca_dir/ca.crt"
  chmod 0400 "$ca_dir/ca.key"
  echo "dev-pki: new CA in $ca_dir"
fi

# --- leaf certificates ---------------------------------------------------------
issue() { # name usage(serverAuth|clientAuth) san out-stem
  local name="$1" usage="$2" san="$3" stem="$4"
  new_key "$stem.key"
  {
    printf '[req]\ndistinguished_name = dn\nprompt = no\n[dn]\nCN = %s\n' "$name"
    printf '[ext]\nbasicConstraints = critical, CA:false\n'
    printf 'keyUsage = critical, digitalSignature\nextendedKeyUsage = %s\n' "$usage"
    printf 'authorityKeyIdentifier = keyid\nsubjectKeyIdentifier = hash\n'
    [[ -n "$san" ]] && printf 'subjectAltName = %s\n' "$san"
  } > "$work/leaf.cnf"
  openssl req -new -sha256 -key "$stem.key" -config "$work/leaf.cnf" -out "$work/leaf.csr"
  openssl x509 -req -sha256 -days "$days" -in "$work/leaf.csr" \
    -CA "$ca_dir/ca.crt" -CAkey "$ca_dir/ca.key" -CAcreateserial \
    -CAserial "$work/ca.srl" -extfile "$work/leaf.cnf" -extensions ext -out "$stem.crt" 2>/dev/null
}

mkdir -p "$pki_dir"
chmod 0755 "$pki_dir"
mkdir -p "$pki_dir/$MODULE"
chmod 0755 "$pki_dir/$MODULE"
install -m 0444 "$ca_dir/ca.crt" "$pki_dir/ca-bundle.crt"
for entry in "${SERVICES[@]}"; do
  IFS='|' read -r name roles extra uid <<< "$entry"
  dir="$pki_dir/$MODULE/$name"
  stage="$work/$name"
  mkdir -p "$stage" "$dir"
  san="DNS:$name"
  for alias in ${extra//,/ }; do
    san="$san,DNS:$alias"
  done
  [[ ",$extra," == *",localhost,"* ]] && san="$san,IP:127.0.0.1"
  [[ ",$roles," == *",server,"* ]] && issue "$name" serverAuth "$san" "$stage/tls"
  [[ ",$roles," == *",client,"* ]] && issue "$name" clientAuth "" "$stage/client"
  cp "$ca_dir/ca.crt" "$stage/ca.crt"
  generation=$(( $(cat "$dir/generation" 2>/dev/null || echo 0) + 1 ))
  echo "$generation" > "$stage/generation"
  # Replace keys before certificates, the generation file last (contract, rotation).
  chmod u+w "$dir"
  for file in tls.key client.key tls.crt client.crt ca.crt generation; do
    [[ -f "$stage/$file" ]] || continue
    case "$file" in *.key) mode=0400 ;; *) mode=0444 ;; esac
    chmod "$mode" "$stage/$file"
    [[ "$do_chown" -eq 1 ]] && chown "$uid:$uid" "$stage/$file"
    mv -f "$stage/$file" "$dir/$file"
  done
  if [[ "$do_chown" -eq 1 ]]; then
    chown "$uid:$uid" "$dir"
    chmod 0500 "$dir"
  else
    chmod 0755 "$dir"
  fi
done
echo "dev-pki: certificates for $MODULE in $pki_dir (leaf lifetime $days days); NOT FOR PRODUCTION"
