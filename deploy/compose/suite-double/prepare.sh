#!/usr/bin/env bash
# Puts a fresh platform catalog into suite-double/run for the suite test overlay
# (docker-compose.suite-test.yml). The folder is ignored by Git: the suite
# rewrites the catalog to stop and start a module while Studio runs. The state
# folder of the core stands beside it, without a halt and without an update.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
mkdir -p "${here}/run/state"
rm -f "${here}/run/state/halt.json" "${here}/run/state/write-lock.json"
cp "${here}/platform/services.json" "${here}/run/services.json.new"
chmod 0644 "${here}/run/services.json.new"
mv "${here}/run/services.json.new" "${here}/run/services.json"
