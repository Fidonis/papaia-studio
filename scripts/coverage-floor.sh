#!/usr/bin/env bash
# Prints the minimum coverage (percent) for one Python workspace member.
# Single source for `make test-py` and the CI python job, so the local run
# and the pipeline fail at the same threshold.
#
# Spec section 14 requires >= 85 % for core, gateway and control-plane. The
# control plane's temporary waiver (ADR-0019) ended with ADR-0023. Never lower
# a floor.
set -euo pipefail

member="${1:?usage: coverage-floor.sh <member path>}"
case "${member}" in
  packages/core) echo 85 ;;
  services/gateway) echo 85 ;;
  services/control-plane) echo 85 ;;
  packages/cli | packages/builder-mcp | packages/context-verifier | services/app-host | services/demo-connector) echo 90 ;;
  *)
    echo "unknown workspace member: ${member}" >&2
    exit 2
    ;;
esac
