#!/bin/sh
# Validates the environment, renders the nginx configuration and the runtime
# config into /tmp, then starts nginx in the foreground. Fails closed: an
# invalid value stops the container instead of serving a weaker policy.
set -eu

fail() {
    printf 'papaia-studio-console: %s\n' "$1" >&2
    exit 64
}

LOCALE="${PAPAIA_STUDIO_DEFAULT_LOCALE:-de}"
GATEWAY_UPSTREAM="${PAPAIA_STUDIO_GATEWAY_UPSTREAM:-}"
BUILDER_MCP_UPSTREAM="${PAPAIA_STUDIO_BUILDER_MCP_UPSTREAM:-}"

# The app origin: the core's apps host, the configured one or apps.<base domain>;
# never the shell origin (usercontent-origin.sh).
USERCONTENT="$(/usr/local/bin/papaia-studio-usercontent-origin)" || exit 64

case "$LOCALE" in
    de | en) ;;
    *) fail "PAPAIA_STUDIO_DEFAULT_LOCALE must be de or en" ;;
esac

# Every console document comes from the gateway (ADR-0084): its service:port
# is required in every edition.
printf '%s' "$GATEWAY_UPSTREAM" | grep -Eq '^[a-z0-9]([a-z0-9.-]*[a-z0-9])?:[0-9]{1,5}$' \
    || fail "PAPAIA_STUDIO_GATEWAY_UPSTREAM must be service:port"
if [ -n "$BUILDER_MCP_UPSTREAM" ]; then
    printf '%s' "$BUILDER_MCP_UPSTREAM" | grep -Eq '^[a-z0-9]([a-z0-9.-]*[a-z0-9])?:[0-9]{1,5}$' \
        || fail "PAPAIA_STUDIO_BUILDER_MCP_UPSTREAM must be service:port"
fi

# Names are resolved per request through the container's own DNS server:
# Docker's embedded DNS or the cluster DNS (first nameserver of resolv.conf).
RESOLVER="$(awk '$1 == "nameserver" { print $2; exit }' /etc/resolv.conf 2>/dev/null || true)"
case "$RESOLVER" in
    *:*) RESOLVER="[$RESOLVER]" ;;
esac
printf '%s' "$RESOLVER" | grep -Eq '^([0-9]{1,3}(\.[0-9]{1,3}){3}|\[[0-9a-fA-F:]+\])$' \
    || fail "no usable nameserver in /etc/resolv.conf"

OUT=/tmp/papaia-studio
mkdir -p "$OUT"
export PAPAIA_STUDIO_USERCONTENT_URL="$USERCONTENT"
export PAPAIA_STUDIO_GATEWAY_UPSTREAM="$GATEWAY_UPSTREAM"
export PAPAIA_STUDIO_RESOLVER="$RESOLVER"
# Only the named variables are substituted; nginx's own $variables stay intact.
# shellcheck disable=SC2016 # the literal variable list is intended
envsubst '${PAPAIA_STUDIO_USERCONTENT_URL} ${PAPAIA_STUDIO_GATEWAY_UPSTREAM} ${PAPAIA_STUDIO_RESOLVER}' \
    </etc/papaia-studio/console.conf.template >"$OUT/console.conf"
# shellcheck disable=SC2016 # the literal variable list is intended
envsubst '${PAPAIA_STUDIO_USERCONTENT_URL}' \
    </etc/papaia-studio/security-headers.conf.template >"$OUT/security-headers.conf"

# Paths of the gateway and the builder MCP server, only where the console is the
# one upstream of the studio host (papAIa add-on).
if [ -n "$BUILDER_MCP_UPSTREAM" ]; then
    export PAPAIA_STUDIO_BUILDER_MCP_UPSTREAM="$BUILDER_MCP_UPSTREAM"
    # shellcheck disable=SC2016 # the literal variable list is intended
    envsubst '${PAPAIA_STUDIO_BUILDER_MCP_UPSTREAM}' \
        </etc/papaia-studio/routes.conf.template >"$OUT/routes.conf"
else
    : >"$OUT/routes.conf"
fi
printf '{"usercontentOrigin":"%s","defaultLocale":"%s"}\n' "$USERCONTENT" "$LOCALE" >"$OUT/config.json"

nginx -t -q -c /etc/nginx/nginx.conf
exec nginx -c /etc/nginx/nginx.conf -g 'daemon off;'
