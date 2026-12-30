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
# The options below give a stack its own name and host ports, so that it runs
# beside another one on the same host (deploy/compose/README.md, "A second stack
# on the same host"). A port also goes into the public URLs of the services
# behind it. Without options the values of .env.example stay.
#
# Usage: deploy/compose/scripts/init-env.sh [--force] [options] [target]
#   --project NAME        Compose project (names of containers, networks, volumes)
#   --image-registry NAME prefix of the image names, so that a build does not
#                         replace the images of another checkout (ghcr.io/fidonis)
#   --https-port PORT     host port of the console and app origins (443)
#   --http-port PORT      host port of the redirect to https (80)
#   --keycloak-port PORT  host port of the development Keycloak (8180)
#   --mailpit-port PORT   host port of the mail test relay's web view (8025)
set -euo pipefail

compose_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
example="${compose_dir}/.env.example"
force=false
target="${compose_dir}/.env"

project=""
image_registry=""
https_port=""
http_port=""
keycloak_port=""
mailpit_port=""

usage_error() { echo "init-env: $1" >&2; exit 2; }

valid_port() { # valid_port <option> <value>
  if [[ ! "$2" =~ ^[1-9][0-9]{0,4}$ ]] || (( $2 > 65535 )); then
    usage_error "$1 needs a port between 1 and 65535"
  fi
}

while (( $# > 0 )); do
  case "$1" in
    --force) force=true ;;
    -h|--help)
      sed -n '2,/^set -euo/p' "${BASH_SOURCE[0]}" | sed '$d; s/^# \{0,1\}//'
      exit 0
      ;;
    --project|--image-registry|--https-port|--http-port|--keycloak-port|--mailpit-port)
      (( $# > 1 )) || usage_error "$1 needs a value"
      case "$1" in
        --project)
          [[ "$2" =~ ^[a-z0-9][a-z0-9_-]{0,62}$ ]] \
            || usage_error "--project needs lower-case letters, digits, '-' and '_'"
          project="$2"
          ;;
        --image-registry)
          [[ "$2" =~ ^[a-z0-9][a-z0-9._:/-]{0,126}[a-z0-9]$ ]] \
            || usage_error "--image-registry needs an image name prefix"
          image_registry="$2"
          ;;
        --https-port) valid_port "$1" "$2"; https_port="$2" ;;
        --http-port) valid_port "$1" "$2"; http_port="$2" ;;
        --keycloak-port) valid_port "$1" "$2"; keycloak_port="$2" ;;
        --mailpit-port) valid_port "$1" "$2"; mailpit_port="$2" ;;
      esac
      shift
      ;;
    -*) usage_error "unknown option $1" ;;
    *) target="$1" ;;
  esac
  shift
done

if [[ -e "$target" && "$force" != true ]]; then
  echo "init-env: ${target} exists; not overwriting (use --force)" >&2
  exit 1
fi

command -v openssl >/dev/null 2>&1 || { echo "init-env: openssl is required" >&2; exit 1; }

tmp="$(mktemp "${target}.XXXXXX")"
trap 'rm -f "$tmp"' EXIT
chmod 600 "$tmp"

# The value an option gives a variable; status 1 when no option sets it.
override() { # override <name> <value in .env.example>
  case "$1" in
    COMPOSE_PROJECT_NAME) [[ -n "$project" ]] && printf '%s' "$project" ;;
    PAPAIA_STUDIO_IMAGE_REGISTRY) [[ -n "$image_registry" ]] && printf '%s' "$image_registry" ;;
    PAPAIA_STUDIO_HTTPS_PORT) [[ -n "$https_port" ]] && printf '%s' "$https_port" ;;
    PAPAIA_STUDIO_HTTP_PORT) [[ -n "$http_port" ]] && printf '%s' "$http_port" ;;
    KEYCLOAK_HTTP_PORT) [[ -n "$keycloak_port" ]] && printf '%s' "$keycloak_port" ;;
    MAILPIT_HTTP_PORT) [[ -n "$mailpit_port" ]] && printf '%s' "$mailpit_port" ;;
    PAPAIA_STUDIO_PUBLIC_URL|PAPAIA_STUDIO_USERCONTENT_URL)
      # The browser compares origins: the default port is never written out.
      [[ -n "$https_port" && "$2" =~ ^(https://[^:/]+)(:[0-9]+)?$ ]] || return 1
      if [[ "$https_port" == 443 ]]; then printf '%s' "${BASH_REMATCH[1]}"
      else printf '%s:%s' "${BASH_REMATCH[1]}" "$https_port"; fi
      ;;
    PAPAIA_STUDIO_OIDC_ISSUER)
      # Only the development Keycloak, never an operator's own issuer.
      [[ -n "$keycloak_port" && "$2" =~ ^http://auth\.localhost(:[0-9]+)?(/.*)?$ ]] || return 1
      printf 'http://auth.localhost:%s%s' "$keycloak_port" "${BASH_REMATCH[2]:-}"
      ;;
    *) return 1 ;;
  esac
}

generated=0
written=" "
dev_profile=false
oidc_secret=""
while IFS= read -r line || [[ -n "$line" ]]; do
  if [[ "$line" =~ ^COMPOSE_PROFILES=(.*)$ && ",${BASH_REMATCH[1]}," == *,dev,* ]]; then
    dev_profile=true
  fi
  if [[ "$line" =~ ^([A-Z][A-Z0-9_]*)=(.*)$ ]] \
    && value="$(override "${BASH_REMATCH[1]}" "${BASH_REMATCH[2]}")"; then
    [[ "$line" =~ ^([A-Z][A-Z0-9_]*)= ]]
    printf '%s=%s\n' "${BASH_REMATCH[1]}" "$value" >> "$tmp"
    written+="${BASH_REMATCH[1]} "
  elif [[ "$line" =~ ^([A-Z][A-Z0-9_]*)=CHANGE_ME$ ]]; then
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
# Variables .env.example only shows as a comment.
for name in COMPOSE_PROJECT_NAME PAPAIA_STUDIO_IMAGE_REGISTRY PAPAIA_STUDIO_HTTPS_PORT PAPAIA_STUDIO_HTTP_PORT \
  KEYCLOAK_HTTP_PORT MAILPIT_HTTP_PORT; do
  if [[ "$written" != *" ${name} "* ]] && value="$(override "$name" "")"; then
    printf '%s=%s\n' "$name" "$value" >> "$tmp"
  fi
done

mv "$tmp" "$target"
trap - EXIT
echo "init-env: wrote ${target} (${generated} secrets generated, mode 600)"
