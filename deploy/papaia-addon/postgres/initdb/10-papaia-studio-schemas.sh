#!/usr/bin/env bash
# Creates the least-privilege database roles and schemas of the papaia Studio stack.
#
# Runs once, on the first start of an empty data volume (postgres entrypoint
# convention). Each service gets its own login role that owns exactly one
# schema, so a compromised gateway cannot alter the governance trail in the
# control-plane schema and vice versa:
#
#   papaia_studio_control_plane  owns schema control_plane (registry, reviews, trail)
#   papaia_studio_gateway        owns schema gateway (sessions, access log) and may
#                           create the per-app store schemas app_<id> (spec
#                           section 9)
#
# The public schema is locked down so neither role can create objects there.
set -euo pipefail

: "${POSTGRES_USER:?}" "${POSTGRES_DB:?}"
: "${PAPAIA_STUDIO_CONTROL_PLANE_DB_PASSWORD:?PAPAIA_STUDIO_CONTROL_PLANE_DB_PASSWORD must be set}"
: "${PAPAIA_STUDIO_GATEWAY_DB_PASSWORD:?PAPAIA_STUDIO_GATEWAY_DB_PASSWORD must be set}"

# Passwords are passed as psql variables and quoted by psql (:'var'), never
# interpolated into the SQL text by the shell.
psql -v ON_ERROR_STOP=1 \
  --username "$POSTGRES_USER" \
  --dbname "$POSTGRES_DB" \
  --set=cp_password="$PAPAIA_STUDIO_CONTROL_PLANE_DB_PASSWORD" \
  --set=gw_password="$PAPAIA_STUDIO_GATEWAY_DB_PASSWORD" \
  --set=db="$POSTGRES_DB" <<'SQL'
SET password_encryption = 'scram-sha-256';

CREATE ROLE papaia_studio_control_plane LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION
  PASSWORD :'cp_password';
CREATE ROLE papaia_studio_gateway LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION
  PASSWORD :'gw_password';

REVOKE ALL ON DATABASE :"db" FROM PUBLIC;
GRANT CONNECT, TEMPORARY ON DATABASE :"db" TO papaia_studio_control_plane, papaia_studio_gateway;
-- The gateway creates one schema per app store (app_<id>).
GRANT CREATE ON DATABASE :"db" TO papaia_studio_gateway;

REVOKE ALL ON SCHEMA public FROM PUBLIC;

CREATE SCHEMA control_plane AUTHORIZATION papaia_studio_control_plane;
CREATE SCHEMA gateway AUTHORIZATION papaia_studio_gateway;

ALTER ROLE papaia_studio_control_plane SET search_path = control_plane;
ALTER ROLE papaia_studio_gateway SET search_path = gateway;

-- Statement and idle timeouts keep a stuck client from holding locks forever.
ALTER ROLE papaia_studio_control_plane SET statement_timeout = '60s';
ALTER ROLE papaia_studio_gateway SET statement_timeout = '30s';
ALTER ROLE papaia_studio_control_plane SET idle_in_transaction_session_timeout = '60s';
ALTER ROLE papaia_studio_gateway SET idle_in_transaction_session_timeout = '60s';
SQL
