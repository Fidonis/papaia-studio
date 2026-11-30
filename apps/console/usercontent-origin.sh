#!/bin/sh
# Prints the app origin of the console (the app host the shell frames), or
# fails. Read by docker-entrypoint.sh.
#
# The app origin is the host the core gives the add-on's host key `apps`:
#  - PAPAIA_STUDIO_CORE_APP_DOMAIN set (the core's INGRESS_APP_DOMAIN, a second
#    domain only for apps, E-20): https://<that domain> with the port of
#    PAPAIA_STUDIO_PUBLIC_URL. PAPAIA_STUDIO_USERCONTENT_URL may stay empty; set,
#    it must name the same origin.
#  - local install (studio host under papaia.localhost): the core serves apps at
#    https://<env>.papaia-apps.localhost with the edge port.
#  - otherwise PAPAIA_STUDIO_USERCONTENT_URL, or, empty, the server single-domain
#    case: https://apps.<base domain>, where the base domain is the shell's host
#    name without its first label (studio.example.com -> apps.example.com).
# The app host never shares the shell origin (also the gateway's) and is never
# the bare base domain above the studio host.
set -eu

fail() {
    printf 'papaia-studio-console: %s\n' "$1" >&2
    exit 64
}

# A bare origin: https with a lowercase host name and optional port; plain http
# only for loopback development hosts. No path, query, user info or whitespace,
# so the value cannot alter the CSP header or the runtime config.
is_origin() {
    printf '%s' "$1" | grep -Eq '^https://[a-z0-9]([a-z0-9.-]*[a-z0-9])?(:[0-9]{1,5})?$' \
        || printf '%s' "$1" | grep -Eq '^http://(localhost|127\.0\.0\.1|\[::1\])(:[0-9]{1,5})?$'
}

# The origin without the default port of its scheme: https://a.b:443 -> https://a.b.
normalise() {
    case "$1" in
        https://*:443) printf '%s' "${1%:443}" ;;
        http://*:80) printf '%s' "${1%:80}" ;;
        *) printf '%s' "$1" ;;
    esac
}

host_of() {
    rest="${1#*://}"
    printf '%s' "${rest%%:*}"
}

port_of() {
    rest="${1#*://}"
    case "$rest" in
        *:*) printf ':%s' "${rest#*:}" ;;
    esac
}

PUBLIC="${PAPAIA_STUDIO_PUBLIC_URL:-}"
PUBLIC="${PUBLIC%/}"
USERCONTENT="${PAPAIA_STUDIO_USERCONTENT_URL:-}"
CORE_APP_DOMAIN="$(printf '%s' "${PAPAIA_STUDIO_CORE_APP_DOMAIN:-}" | tr '[:upper:]' '[:lower:]')"

if [ -n "$PUBLIC" ]; then
    is_origin "$PUBLIC" \
        || fail "PAPAIA_STUDIO_PUBLIC_URL must be a bare https origin such as https://studio.example.com"
    PUBLIC="$(normalise "$PUBLIC")"
fi
if [ -n "$USERCONTENT" ]; then
    is_origin "$USERCONTENT" \
        || fail "PAPAIA_STUDIO_USERCONTENT_URL must be a bare https origin such as https://example-apps.com"
    USERCONTENT="$(normalise "$USERCONTENT")"
fi
if [ -n "$CORE_APP_DOMAIN" ]; then
    printf '%s' "$CORE_APP_DOMAIN" | grep -Eq '^([a-z0-9]([a-z0-9-]*[a-z0-9])?\.)+[a-z]([a-z0-9-]*[a-z0-9])?$' \
        || fail "INGRESS_APP_DOMAIN of the core must be a domain such as example-apps.com"
fi

case "$PUBLIC" in
    https://*) public_https=1 ;;
    *) public_https=0 ;;
esac
public_host=""
public_port=""
if [ "$public_https" = 1 ]; then
    public_host="$(host_of "$PUBLIC")"
    public_port="$(port_of "$PUBLIC")"
fi

# The origin the core gives the host key `apps`, where Studio can tell.
core=""
if [ -n "$CORE_APP_DOMAIN" ]; then
    [ "$public_https" = 1 ] \
        || fail "PAPAIA_STUDIO_PUBLIC_URL must be the https studio URL of the core"
    core="https://${CORE_APP_DOMAIN}${public_port}"
else
    case "$public_host" in
        papaia.localhost) core="https://papaia-apps.localhost${public_port}" ;;
        *.papaia.localhost)
            label="${public_host#*.}"
            label="${label%papaia.localhost}"
            core="https://${label}papaia-apps.localhost${public_port}"
            ;;
    esac
fi

if [ -n "$core" ]; then
    if [ -n "$USERCONTENT" ] && [ "$USERCONTENT" != "$core" ]; then
        fail "PAPAIA_STUDIO_USERCONTENT_URL must be the core's apps URL $core (papaia-ctl proxy list) or empty"
    fi
    USERCONTENT="$core"
elif [ -z "$USERCONTENT" ]; then
    [ -n "$PUBLIC" ] || fail "PAPAIA_STUDIO_USERCONTENT_URL or PAPAIA_STUDIO_PUBLIC_URL is required"
    [ "$public_https" = 1 ] || fail "PAPAIA_STUDIO_USERCONTENT_URL is required for an http shell"
    base="${public_host#*.}"
    if [ "$base" = "$public_host" ] || [ "${base#*.}" = "$base" ]; then
        fail "PAPAIA_STUDIO_PUBLIC_URL names no base domain; set PAPAIA_STUDIO_USERCONTENT_URL"
    fi
    USERCONTENT="https://apps.${base}${public_port}"
fi

[ "$USERCONTENT" != "$PUBLIC" ] \
    || fail "PAPAIA_STUDIO_USERCONTENT_URL must differ from PAPAIA_STUDIO_PUBLIC_URL: apps must never share the shell origin"
if [ "$public_https" = 1 ]; then
    base="${public_host#*.}"
    if [ "$base" != "$public_host" ] && [ "$(host_of "$USERCONTENT")" = "$base" ]; then
        fail "PAPAIA_STUDIO_USERCONTENT_URL must not be the base domain $base of the studio host"
    fi
fi

printf '%s\n' "$USERCONTENT"
