#!/usr/bin/env bash
# Creates deploy/compose/.env from .env.example and replaces every CHANGE_ME
# placeholder with a fresh random value.
#
# Keys that the services decode as 32 raw bytes (variables ending in _KEY) get
# base64; everything else (passwords, shared secrets) gets hex so that it is
# safe inside connection URLs. With the dev profile, the token-exchange client
# secret is set to the gateway client's secret (the dev realm's exchange
# requester) and one SCIM token is created for tenant `default`. An existing
# .env is never overwritten.
#
# Usage: deploy/compose/scripts/init-env.sh [--force] [target]
set -euo pipefail

compose_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
example="${compose_dir}/.env.example"
force=false
target="${compose_dir}/.env"

for arg in "$@"; do
  case "$arg" in
    --force) force=true ;;
    -h|--help)
      sed -n '2,13p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    *) target="$arg" ;;
  esac
done

if [[ -e "$target" && "$force" != true ]]; then
  echo "init-env: ${target} exists; not overwriting (use --force)" >&2
  exit 1
fi

command -v openssl >/dev/null 2>&1 || { echo "init-env: openssl is required" >&2; exit 1; }

tmp="$(mktemp "${target}.XXXXXX")"
trap 'rm -f "$tmp"' EXIT
chmod 600 "$tmp"

generated=0
dev_profile=false
oidc_secret=""
while IFS= read -r line || [[ -n "$line" ]]; do
  if [[ "$line" =~ ^COMPOSE_PROFILES=(.*)$ && ",${BASH_REMATCH[1]}," == *,dev,* ]]; then
    dev_profile=true
  fi
  if [[ "$line" =~ ^([A-Z][A-Z0-9_]*)=CHANGE_ME$ ]]; then
    name="${BASH_REMATCH[1]}"
    if [[ "$name" == *_KEY ]]; then
      value="$(openssl rand -base64 32)"
    else
      value="$(openssl rand -hex 32)"
    fi
    [[ "$name" == PAPAIA_STUDIO_OIDC_CLIENT_SECRET ]] && oidc_secret="$value"
    printf '%s=%s\n' "$name" "$value" >> "$tmp"
    generated=$((generated + 1))
  elif [[ "$line" == PAPAIA_STUDIO_TOKEN_EXCHANGE_CLIENT_SECRET= && "$dev_profile" == true ]]; then
    # Dev realm: the gateway's own client performs token exchanges.
    printf '%s=%s\n' PAPAIA_STUDIO_TOKEN_EXCHANGE_CLIENT_SECRET "$oidc_secret" >> "$tmp"
  elif [[ "$line" == PAPAIA_STUDIO_SCIM_TOKENS= && "$dev_profile" == true ]]; then
    # Dev: one SCIM token for the default tenant (deprovisioning tests).
    printf '%s=default=%s\n' PAPAIA_STUDIO_SCIM_TOKENS "$(openssl rand -hex 32)" >> "$tmp"
  else
    printf '%s\n' "$line" >> "$tmp"
  fi
done < "$example"

mv "$tmp" "$target"
trap - EXIT
echo "init-env: wrote ${target} (${generated} secrets generated, mode 600)"
