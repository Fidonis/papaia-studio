#!/usr/bin/env bash
# Puts a fresh platform catalog into suite-double/run for the suite test overlay
# (docker-compose.suite-test.yml). The folder is ignored by Git: the suite
# rewrites the catalog to stop and start a module while Studio runs.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
mkdir -p "${here}/run"
cp "${here}/platform/services.json" "${here}/run/services.json.new"
chmod 0644 "${here}/run/services.json.new"
mv "${here}/run/services.json.new" "${here}/run/services.json"
