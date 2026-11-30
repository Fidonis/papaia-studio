#!/usr/bin/env bash
# Self test of the image scan gate (scripts/ci/image_scan_gate.py), run on
# every pull request: the seeded report with a fixable CRITICAL and HIGH
# finding must fail the gate (exit 1), the seeded report with findings
# without a fix must pass it, and so must a report whose MEDIUM and LOW
# findings name several fixed versions. A gate that stopped gating is noticed here
# before it lets a fixable finding through. Runs with `python` from PATH
# (CI and make: inside `uv run --locked --only-group dev`).
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
gate="${root}/scripts/ci/image_scan_gate.py"
fixtures="${root}/tests/repo/fixtures/image-scan"
out="$(mktemp -d)"
trap 'rm -rf "${out}"' EXIT

run_gate() {
  python "${gate}" --root "${root}" --report "$1" --image example.invalid/seed:1 \
    --platform linux/amd64 --exceptions "${root}/.trivyignore.yaml" --no-fix "${out}/no-fix.txt"
}

status=0
run_gate "${fixtures}/seed-fixable.json" || status=$?
if [[ "${status}" -ne 1 ]]; then
  echo "scan-gate self test: the gate stopped gating (seeded fixable findings gave exit ${status}, expected 1)" >&2
  exit 1
fi

if ! run_gate "${fixtures}/seed-no-fix.json"; then
  echo "scan-gate self test: the gate blocked findings without a fix" >&2
  exit 1
fi
if [[ "$(wc -l < "${out}/no-fix.txt")" -ne 2 ]]; then
  echo "scan-gate self test: expected two lines in no-fix.txt" >&2
  exit 1
fi
# Trivy lists several fixed versions of a language package in one field
# ("1.24.13, 1.25.7"); such MEDIUM and LOW findings are counted, not gated.
if ! run_gate "${fixtures}/seed-multi-version-medium.json"; then
  echo "scan-gate self test: the gate refused a report with a list of fixed versions" >&2
  exit 1
fi
echo "scan-gate self test: fixable findings fail, findings without a fix pass and are listed"
