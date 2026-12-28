#!/usr/bin/env bash
# Smoke test for a running standalone stack (deploy/compose).
#
# Proves, from the outside and through the reverse proxy, that the services
# are wired together correctly:
#
#   1. every Compose service is healthy (one-shot `migrate` exited 0)
#   2. readiness endpoints of control plane, gateway, app-host (in-container)
#   3. JWKS: ES256 public keys only, with kid, no private key material
#   4. app-host: exact spec section 3 headers on a bundle file, traversal and
#      unknown types refused, non-GET refused, errors carry the headers too
#   5. shell: console with frame-src limited to the user-content origin,
#      runtime config, internal API not reachable through the proxy
#   6. gateway: OIDC login redirect (PKCE S256, __Host- login cookie),
#      anonymous session/RPC/API calls refused
#   7. demo connector refuses missing, unsigned (alg=none) and foreign-key
#      tokens (checked from inside the stack: it has no published port)
#   8. optional (dev profile): a full sign-in at the development IdP, the
#      session, an RPC round trip, the principal assertion accepted by the
#      control plane, and logout
#   9-11. optional (dev profile, tests/smoke/smoke_flows.py): device sign-in
#      for the CLI end to end, role-gated administration routes, the runner's
#      launch descriptor and information-flow denials (forged and replayed
#      frames) with their entries in the decision log
#
# Usage: tests/smoke/smoke.sh            (reads deploy/compose/.env)
#        SMOKE_LOGIN=0 tests/smoke/smoke.sh   (skip step 8)
#
# Requires: docker compose, curl, python3. Exit code 0 only if every check
# passes. The script writes one test bundle under tenant `smoke-test` into the
# bundle volume and removes it again; run it against development stacks only.
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
compose_dir="${repo_root}/deploy/compose"
env_file="${SMOKE_ENV_FILE:-${compose_dir}/.env}"
[[ -f "$env_file" ]] || { echo "smoke: ${env_file} not found" >&2; exit 2; }

compose=(docker compose -f "${compose_dir}/docker-compose.yml" --env-file "$env_file")

# Reads one variable from the env file without evaluating it as shell code.
env_value() {
  local line
  line="$(grep -E "^$1=" "$env_file" | tail -n 1 || true)"
  printf '%s' "${line#*=}"
}

PUBLIC_URL="$(env_value PAPAIA_STUDIO_PUBLIC_URL)"
USERCONTENT_URL="$(env_value PAPAIA_STUDIO_USERCONTENT_URL)"
OIDC_ISSUER="$(env_value PAPAIA_STUDIO_OIDC_ISSUER)"
DEV_PASSWORD="$(env_value PAPAIA_STUDIO_DEV_USER_PASSWORD)"
PROFILES="$(env_value COMPOSE_PROFILES)"
SMOKE_LOGIN="${SMOKE_LOGIN:-1}"
SMOKE_USER="${SMOKE_USER:-q2-builder}"

work="$(mktemp -d)"
trap 'cleanup' EXIT
finished=0
failures=0
checks=0

pass() { checks=$((checks + 1)); printf '  ok    %s\n' "$1"; }
fail() { checks=$((checks + 1)); failures=$((failures + 1)); printf '  FAIL  %s\n' "$1" >&2; }
check() { # check <description> <command...>
  local description="$1"; shift
  if "$@" >/dev/null 2>&1; then pass "$description"; else fail "$description"; fi
}
section() { printf '\n== %s\n' "$1"; }

# --- TLS trust: the proxy's local CA (PAPAIA_STUDIO_TLS=internal) or system CAs.
ca_args=()
if "${compose[@]}" exec -T caddy cat /data/caddy/pki/authorities/local/root.crt >"${work}/ca.crt" 2>/dev/null \
  && [[ -s "${work}/ca.crt" ]]; then
  ca_args=(--cacert "${work}/ca.crt")
fi
# Bash 3.2 (macOS) calls an empty array unbound.
http() { curl -sS --max-time 15 ${ca_args[@]+"${ca_args[@]}"} "$@"; }

bundle_tenant="smoke-test"
bundle_digest="$(printf 'papaia-studio smoke bundle' | shasum -a 256 | cut -d' ' -f1)"
cleanup() {
  "${compose[@]}" exec -T control-plane python -c \
    "import shutil; shutil.rmtree('/var/lib/papaia-studio/bundles/${bundle_tenant}', ignore_errors=True)" \
    >/dev/null 2>&1 || true
  rm -rf "$work"
  # A run that broke off halfway is no success: Bash 3.2 would report the
  # status of this function after an unbound variable.
  if [[ "$finished" != 1 ]]; then
    echo "smoke: stopped before the end" >&2
    exit 1
  fi
}

# ---------------------------------------------------------------------------
section "1. service health"
status_json="$("${compose[@]}" ps -a --format json)"
if python3 - "$status_json" <<'PY'
import json, sys
raw = sys.argv[1].strip()
rows = json.loads(raw) if raw.startswith("[") else [json.loads(l) for l in raw.splitlines() if l]
bad = []
for row in rows:
    name, state, health = row["Service"], row["State"], row.get("Health", "")
    if name in ("migrate", "postgres-image"):  # do their work once and end
        if not (state == "exited" and row.get("ExitCode", 1) == 0):
            bad.append(f"{name}: {state} exit={row.get('ExitCode')}")
    elif state != "running" or health not in ("healthy", ""):
        bad.append(f"{name}: {state} {health}")
    elif health == "":
        bad.append(f"{name}: no healthcheck")
for line in bad:
    print(line, file=sys.stderr)
sys.exit(1 if bad or not rows else 0)
PY
then pass "all services running and healthy, one-shot services exited 0"; else fail "service health"; fi

# ---------------------------------------------------------------------------
section "2. readiness endpoints (inside the stack)"
probe() { # probe <service> <port> <path>
  "${compose[@]}" exec -T "$1" python -c \
    "import sys,urllib.request as u; sys.exit(0 if u.urlopen('http://127.0.0.1:$2$3', timeout=5).status == 200 else 1)"
}
check "control-plane /readyz" probe control-plane 8080 /readyz
check "gateway /readyz (control plane reachable, kill list fresh)" probe gateway 8080 /readyz
check "app-host /readyz (kill list fresh)" probe app-host 8080 /readyz
check "demo-connector /healthz" probe demo-connector 8090 /healthz

# ---------------------------------------------------------------------------
section "3. JWKS"
http "${PUBLIC_URL}/.well-known/jwks.json" >"${work}/jwks.json" || true
if python3 - "${work}/jwks.json" <<'PY'
import json, sys
keys = json.load(open(sys.argv[1]))["keys"]
assert keys, "no keys"
for key in keys:
    assert key["kty"] == "EC" and key["crv"] == "P-256" and key["alg"] == "ES256", key
    assert key.get("kid") and key.get("use") == "sig", key
    assert "d" not in key, "private key material published"
PY
then pass "ES256 public keys with kid, no private parts"; else fail "JWKS"; fi

# ---------------------------------------------------------------------------
section "4. app-host headers (user-content origin)"
"${compose[@]}" exec -T control-plane python - "$bundle_tenant" "$bundle_digest" <<'PY' >/dev/null
import pathlib, sys
root = pathlib.Path("/var/lib/papaia-studio/bundles") / sys.argv[1] / sys.argv[2]
root.mkdir(parents=True, exist_ok=True)
(root / "index.html").write_text("<!doctype html><title>smoke</title><script type=module src=app.js></script>")
(root / "app.js").write_text("export {};\n")
(root / "notes.exe").write_text("x")
PY
bundle_url="${USERCONTENT_URL}/a/${bundle_tenant}/${bundle_digest}"
# App documents are served only into the shell's iframe (Sec-Fetch-Dest).
http -D "${work}/h.txt" -o /dev/null -H 'Sec-Fetch-Dest: iframe' "${bundle_url}/index.html" || true
header() { grep -i "^$1:" "${work}/h.txt" | head -n 1 | cut -d: -f2- | tr -d '\r' | sed 's/^ //'; }
csp="$(header content-security-policy)"
check "bundle file served (200)" grep -q "^HTTP/[0-9.]* 200" "${work}/h.txt"
for directive in "default-src 'none'" "script-src 'self'" "connect-src 'none'" "form-action 'none'" \
  "frame-ancestors ${PUBLIC_URL}" "worker-src 'none'" "base-uri 'none'" "sandbox allow-scripts" \
  "frame-src 'none'" "child-src 'none'" "object-src 'none'" "manifest-src 'none'" \
  "require-trusted-types-for 'script'" "trusted-types 'none'"; do
  check "CSP has ${directive}" grep -qF -- "$directive" <<<"$csp"
done
check "CSP allows no inline or eval script" \
  bash -c "! grep -qE \"script-src[^;]*'unsafe-(inline|eval)'\" <<<\"\$0\"" "$csp"
check "Cross-Origin-Embedder-Policy: require-corp" test "$(header cross-origin-embedder-policy)" = "require-corp"
check "Cross-Origin-Opener-Policy: same-origin" test "$(header cross-origin-opener-policy)" = "same-origin"
check "X-DNS-Prefetch-Control: off" test "$(header x-dns-prefetch-control)" = "off"
check "Access-Control-Allow-Origin: * (module scripts in the opaque-origin frame)" \
  test "$(header access-control-allow-origin)" = "*"
http -o "${work}/index.html" -H 'Sec-Fetch-Dest: iframe' "${bundle_url}/index.html" || true
check "platform prelude is the first script of the document" \
  grep -qE '^<!doctype html><script src="/_ty/prelude-[0-9a-f]+\.js"></script>' "${work}/index.html"
check "X-Content-Type-Options: nosniff" test "$(header x-content-type-options)" = "nosniff"
check "Referrer-Policy: no-referrer" test "$(header referrer-policy)" = "no-referrer"
check "Cross-Origin-Resource-Policy: cross-origin" test "$(header cross-origin-resource-policy)" = "cross-origin"
check "Permissions-Policy denies camera and microphone" \
  bash -c "grep -q 'camera=()' <<<\"\$0\" && grep -q 'microphone=()' <<<\"\$0\"" "$(header permissions-policy)"
check "no cookies set on the user-content origin" bash -c "! grep -qi '^set-cookie:' '${work}/h.txt'"
status() { http -o /dev/null -w '%{http_code}' "$@" || true; }
check "encoded traversal refused (404)" test "$(status "${bundle_url}/%2e%2e/%2e%2e/etc/passwd")" = "404"
check "unknown file type refused (404)" test "$(status "${bundle_url}/notes.exe")" = "404"
check "top-level document load refused (404)" \
  test "$(status -H 'Sec-Fetch-Dest: document' "${bundle_url}/index.html")" = "404"
check "POST refused (405)" test "$(status -X POST "${bundle_url}/index.html")" = "405"
check "paths outside /a/ refused (404)" test "$(status "${USERCONTENT_URL}/")" = "404"
http -D "${work}/h.txt" -o /dev/null "${USERCONTENT_URL}/a/${bundle_tenant}/$(printf '0%.0s' {1..64})/index.html" || true
check "404 answers still carry the CSP" bash -c "grep -qi \"^content-security-policy:.*default-src 'none'\" '${work}/h.txt'"

# ---------------------------------------------------------------------------
section "5. shell origin"
# Console documents come from the gateway in the kit frame (ADR-0084): a
# signed-out browser is sent to the sign-in and back to the same path.
http -D "${work}/h.txt" -o /dev/null -H 'Accept: text/html' "${PUBLIC_URL}/catalog" || true
check "signed-out document goes to the sign-in (303)" grep -q "^HTTP/[0-9.]* 303" "${work}/h.txt"
check "sign-in returns to the same path" \
  bash -c "grep -qi '^location: /gw/v1/auth/login?return_to=%2Fcatalog' '${work}/h.txt'"
# The console's own static files carry the shell policy.
http -D "${work}/h.txt" -o /dev/null "${PUBLIC_URL}/offline.html" || true
check "console static file served (200)" grep -q "^HTTP/[0-9.]* 200" "${work}/h.txt"
check "shell CSP limits frame-src to the user-content origin" \
  bash -c "grep -qi \"^content-security-policy:.*frame-src ${USERCONTENT_URL}\" '${work}/h.txt'"
check "shell CSP limits child-src to the user-content origin" \
  bash -c "grep -qi \"^content-security-policy:.*child-src ${USERCONTENT_URL}\" '${work}/h.txt'"
check "shell CSP forbids framing the shell (frame-ancestors 'none')" \
  bash -c "grep -qi \"^content-security-policy:.*frame-ancestors 'none'\" '${work}/h.txt'"
check "shell cannot be framed (X-Frame-Options DENY)" grep -qi "^x-frame-options: DENY" "${work}/h.txt"
check "service worker served as JavaScript" bash -c \
  "curl -sS ${ca_args[*]-} -o /dev/null -w '%{http_code} %{content_type}' '${PUBLIC_URL}/sw.js' | grep -q '^200 .*javascript'"
check "runtime config names the user-content origin" \
  bash -c "http_out=\$(curl -sS ${ca_args[*]-} '${PUBLIC_URL}/config.json'); grep -qF '\"usercontentOrigin\":\"${USERCONTENT_URL}\"' <<<\"\$http_out\""
# The internal API must never be routed: the answer is a refusal (403/404)
# or a console document (200, HTML). A 5xx or a JSON answer
# means the path reached a backend, even when the body looks harmless.
internal_answer="$(http -o "${work}/internal.txt" -w '%{http_code} %{content_type}' \
  "${PUBLIC_URL}/internal/v1/killswitch/version" || true)"
check "internal control-plane API not reachable through the proxy (${internal_answer})" \
  bash -c "[[ '${internal_answer}' =~ ^40[34]\  ]] || { [[ '${internal_answer}' =~ ^200\ text/html ]] && grep -qi '<!doctype html>' '${work}/internal.txt'; }"
check "internal API body not exposed" bash -c "! grep -q policy_version '${work}/internal.txt'"

# ---------------------------------------------------------------------------
section "6. gateway (anonymous)"
http -D "${work}/h.txt" -o /dev/null "${PUBLIC_URL}/gw/v1/auth/login?return_to=/catalog" || true
location="$(header location)"
check "login answers 302" grep -q "^HTTP/[0-9.]* 302" "${work}/h.txt"
check "redirect goes to the configured IdP" test "${location#"${OIDC_ISSUER}"/}" != "$location"
check "PKCE with S256" grep -q "code_challenge_method=S256" <<<"$location"
check "state and nonce present" bash -c "grep -q 'state=' <<<\"\$0\" && grep -q 'nonce=' <<<\"\$0\"" "$location"
check "login state cookie is __Host-, Secure, HttpOnly" \
  bash -c "grep -i '^set-cookie: __Host-ty_login=' '${work}/h.txt' | grep -qi 'secure' && grep -i '^set-cookie: __Host-ty_login=' '${work}/h.txt' | grep -qi 'httponly'"
check "session without cookie: 401" test "$(status "${PUBLIC_URL}/gw/v1/session")" = "401"
rpc_body='{"v":1,"id":"s1","app_id":"x","app_slug":"smoke","version":"1","method":"app.info","params":{}}'
check "RPC without session: 401 session_expired" bash -c \
  "curl -sS ${ca_args[*]-} -X POST -H 'Content-Type: application/json' -d '${rpc_body}' '${PUBLIC_URL}/gw/v1/rpc' | grep -q '\"session_expired\"'"
check "control-plane API without session: 401" test "$(status "${PUBLIC_URL}/api/v1/me")" = "401"
check "forged principal header is not honoured" test \
  "$(status -H 'X-Papaia-Studio-Principal: eyJhbGciOiJub25lIn0.e30.' "${PUBLIC_URL}/api/v1/me")" = "401"

# ---------------------------------------------------------------------------
section "7. demo connector token checks (from the gateway container)"
if "${compose[@]}" exec -T gateway python - <<'PY'
import base64, json, sys, time, urllib.error, urllib.request
import jwt
from cryptography.hazmat.primitives.asymmetric import ec

URL = "http://demo-connector:8090/mcp"
BODY = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}).encode()
issuer = __import__("os").environ["PAPAIA_STUDIO_PUBLIC_URL"]

def call(token):
    headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(URL, data=BODY, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status
    except urllib.error.HTTPError as error:
        return error.code

def b64(data):
    return base64.urlsafe_b64encode(json.dumps(data).encode()).rstrip(b"=").decode()

now = int(time.time())
claims = {"iss": issuer, "aud": "demo", "sub": "smoke", "iat": now, "exp": now + 60}
unsigned = f"{b64({'alg': 'none', 'typ': 'JWT'})}.{b64(claims)}."
foreign = jwt.encode(claims, ec.generate_private_key(ec.SECP256R1()), algorithm="ES256",
                     headers={"kid": "not-a-gateway-key"})
results = {"missing": call(None), "unsigned": call(unsigned), "foreign key": call(foreign)}
print(results)
sys.exit(0 if all(code == 401 for code in results.values()) else 1)
PY
then pass "missing, alg=none and foreign-key tokens all get 401"; else fail "demo connector token checks"; fi

# ---------------------------------------------------------------------------
section "8. sign-in round trip (development IdP)"
if [[ "$SMOKE_LOGIN" != "1" || ",${PROFILES}," != *",dev,"* || -z "$DEV_PASSWORD" ]]; then
  echo "  skip  (needs COMPOSE_PROFILES with dev and PAPAIA_STUDIO_DEV_USER_PASSWORD; SMOKE_LOGIN=0 disables)"
else
  jar="${work}/cookies.txt"
  web() { curl -sS --max-time 20 ${ca_args[@]+"${ca_args[@]}"} -c "$jar" -b "$jar" "$@"; }
  login_location="$(web -o /dev/null -w '%{redirect_url}' "${PUBLIC_URL}/gw/v1/auth/login?return_to=/catalog")"
  # The development IdP runs on plain http (*.localhost) but marks its cookies
  # Secure; browsers accept that for *.localhost, curl's cookie engine does
  # not. Its cookies are therefore forwarded by hand for the two IdP requests.
  form="$(curl -sS --max-time 20 -D "${work}/idp.txt" "$login_location")"
  idp_cookies="$(grep -i '^set-cookie:' "${work}/idp.txt" | sed -E 's/^[Ss]et-[Cc]ookie: ([^;]*).*/\1/' | tr -d '\r' | paste -sd ';' -)"
  action="$(python3 -c 'import html,re,sys; m=re.search(r"<form[^>]*action=\"([^\"]+)\"", sys.stdin.read()); print(html.unescape(m.group(1)) if m else "")' <<<"$form")"
  callback="$(curl -sS --max-time 20 -H "Cookie: ${idp_cookies}" -o /dev/null -w '%{redirect_url}' \
    --data-urlencode "username=${SMOKE_USER}" --data-urlencode "password=${DEV_PASSWORD}" "$action")"
  check "IdP accepted the development user" grep -q "/gw/v1/auth/callback?" <<<"$callback"
  landing="$(web -o /dev/null -w '%{http_code} %{redirect_url}' "$callback")"
  check "callback creates the session and returns to the shell" test "$landing" = "302 ${PUBLIC_URL}/catalog"
  check "session cookie is __Host-, Secure, HttpOnly" grep -q "#HttpOnly_papaia-studio.localhost.*__Host-ty_session" "$jar"
  session_json="$(web "${PUBLIC_URL}/gw/v1/session")"
  check "session reports the user and IdP-asserted qualification" \
    python3 -c 'import json,sys; s=json.loads(sys.argv[1]); assert s["authenticated"] and s["user"]["qualification"] == 2' "$session_json"
  csrf="$(awk '$6 == "__Host-ty_csrf" {print $7}' "$jar" | tail -n 1)"
  rpc_answer="$(web -X POST -H 'Content-Type: application/json' -H "X-Papaia-Studio-CSRF: ${csrf}" \
    -H "Origin: ${PUBLIC_URL}" -d "$rpc_body" "${PUBLIC_URL}/gw/v1/rpc")"
  check "RPC with session and CSRF reaches policy (unknown app: not_found)" grep -q '"code":"not_found"' <<<"$rpc_answer"
  rpc_forged="$(web -X POST -H 'Content-Type: application/json' -H 'X-Papaia-Studio-CSRF: forged' \
    -H "Origin: ${PUBLIC_URL}" -d "$rpc_body" "${PUBLIC_URL}/gw/v1/rpc")"
  check "RPC with a wrong CSRF token: csrf_failed" grep -q '"code":"csrf_failed"' <<<"$rpc_forged"
  me="$(web -w ' %{http_code}' "${PUBLIC_URL}/api/v1/me")"
  check "control plane accepts the gateway principal assertion (/api/v1/me 200)" grep -q ' 200$' <<<"$me"
  check "the control plane sees the user's tenant, not the raw IdP token" grep -q '"tenant":"default"' <<<"$me"
  logout="$(web -X POST -H "X-Papaia-Studio-CSRF: ${csrf}" -H "Origin: ${PUBLIC_URL}" -o /dev/null -w '%{http_code}' \
    "${PUBLIC_URL}/gw/v1/auth/logout")"
  check "logout (200)" test "$logout" = "200"
  check "session gone after logout (401)" test "$(web -o /dev/null -w '%{http_code}' "${PUBLIC_URL}/gw/v1/session")" = "401"
fi

# ---------------------------------------------------------------------------
if [[ "$SMOKE_LOGIN" == "1" && ",${PROFILES}," == *",dev,"* && -n "$DEV_PASSWORD" ]]; then
  # Sections 9-11 print their own ok/FAIL lines; count them into the summary.
  flows_out="${work}/flows.txt"
  python3 "${repo_root}/tests/smoke/smoke_flows.py" "$PUBLIC_URL" "$DEV_PASSWORD" "${work}/ca.crt" \
    >"$flows_out" 2>&1 || true
  cat "$flows_out"
  flow_checks="$(grep -cE '^  (ok|FAIL) ' "$flows_out" || true)"
  flow_failures="$(grep -cE '^  FAIL ' "$flows_out" || true)"
  if [[ "$flow_checks" -eq 0 ]]; then flow_failures=1; flow_checks=1; echo "  FAIL  smoke_flows.py produced no results" >&2; fi
  checks=$((checks + flow_checks))
  failures=$((failures + flow_failures))
fi

printf '\n%d checks, %d failed\n' "$checks" "$failures"
finished=1
[[ "$failures" -eq 0 ]]
