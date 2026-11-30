#!/usr/bin/env bash
# Design check of the Studio console with the kit's browser tool (PLT-83, oberfl 3.8).
#
# Serves the production build of the console (apps/console/dist) with the fixed
# API of the console smoke server (tests/e2e/console/server.ts, synthetic data,
# nothing is written) on 127.0.0.1, runs `pk-conform --design` of the vendored
# kit on the pages of ui/pages.yaml without a placeholder in both themes, and
# lets scripts/ci/check_design.py decide with ui/design-known.yaml. Known
# accessibility findings below "serious" come from ui/a11y-known.yaml.
# pk-conform comes from .pk/ (scripts/design-tools.sh), the contract files it
# reads (--kit-dir) from the installed kit wheel (papaia_kit/_data).
#
# Usage (from the repository root, after `npm run build -w @papaia-studio/console`):
#   scripts/design-check.sh PORT REPORT
#   PORT     free port on 127.0.0.1 for the console
#   REPORT   where the JSON report of pk-conform is written
set -euo pipefail

if [[ $# -ne 2 ]]; then
  echo "usage: scripts/design-check.sh PORT REPORT" >&2
  exit 2
fi
port=$1
report=$2
conform=.pk/package/bin/pk-conform.ts
if [[ ! -f "${conform}" ]]; then
  echo "design-check: ${conform} is missing, run scripts/design-tools.sh first" >&2
  exit 2
fi
if ! [[ "${port}" =~ ^[0-9]{4,5}$ ]] || ((port < 1024 || port > 65535)); then
  echo "design-check: port must be between 1024 and 65535" >&2
  exit 2
fi
if [[ ! -f apps/console/dist/index.html ]]; then
  echo "design-check: apps/console/dist is missing, run npm run build -w @papaia-studio/console first" >&2
  exit 2
fi
kit_dir=$(uv run --locked python -c 'from importlib.resources import files; print(files("papaia_kit") / "_data")')
if [[ ! -f "${kit_dir}/contract/specimen-expected.light.json" ]]; then
  echo "design-check: the installed kit carries no contract files" >&2
  exit 2
fi

server=""
cleanup() {
  if [[ -n "${server}" ]]; then kill "${server}" 2>/dev/null || true; fi
}
trap cleanup EXIT

PAPAIA_STUDIO_E2E_CONSOLE_PORT="${port}" node tests/e2e/console/server.ts &
server=$!
for _ in $(seq 1 100); do
  curl -fsS "http://127.0.0.1:${port}/__console/health" >/dev/null 2>&1 && break
  kill -0 "${server}" 2>/dev/null || { echo "design-check: the console did not start" >&2; exit 2; }
  sleep 0.2
done

pages=()
while IFS= read -r page; do pages+=(--page "${page}"); done < <(
  uv run --locked python scripts/ci/check_design.py --pages
)
if ((${#pages[@]} == 0)); then
  echo "design-check: ui/pages.yaml names no page" >&2
  exit 2
fi

# Exit 1 of pk-conform means findings; the gate below decides on them. 2 and 3 are errors.
status=0
node "${conform}" --design \
  --base-url "http://127.0.0.1:${port}" "${pages[@]}" \
  --themes light,dark --lang de \
  --known ui/a11y-known.yaml --kit-dir "${kit_dir}" --report "${report}" || status=$?
if ((status > 1)); then
  echo "design-check: pk-conform failed with exit ${status}" >&2
  exit "${status}"
fi
uv run --locked python scripts/ci/check_design.py --report "${report}" --known ui/design-known.yaml
