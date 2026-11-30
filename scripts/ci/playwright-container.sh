#!/usr/bin/env bash
# Runs a shell command inside the official Playwright image, which ships the
# browsers together with their system libraries, so that no job installs
# packages on the runner (`playwright install --with-deps`).
#
# - The workspace and RUNNER_TEMP are mounted at their host paths, so paths in
#   reports and logs match the host.
# - The container runs with the runner's uid/gid: nothing it writes into the
#   workspace is owned by root, so the next checkout can clean it.
# - Host networking: the suites reach their own web servers and, for the
#   full-stack projects, the Compose stack published on the host loopback.
# - uv is taken from the host (setup-uv); the Python environment lives in
#   RUNNER_TEMP so that it never mixes with a host-side .venv.
#
# The image tag must match the @playwright/test version in package-lock.json.
#
# Usage: scripts/ci/playwright-container.sh '<command>'
#   Environment variables named in PLAYWRIGHT_CONTAINER_ENV (space separated)
#   are passed through; host names in PLAYWRIGHT_CONTAINER_HOSTS (space
#   separated) resolve to 127.0.0.1 inside the container, which has no
#   resolver for `*.localhost` names.
set -euo pipefail

readonly IMAGE="mcr.microsoft.com/playwright:v1.65.1-noble@sha256:1507cbfc550a63a6b7396791ca4f00df17beb56342d2447b3f106c306f525579"

if [[ $# -ne 1 ]]; then
  echo "usage: $0 '<command>'" >&2
  exit 2
fi

workspace="${GITHUB_WORKSPACE:-$(pwd)}"
runner_temp="${RUNNER_TEMP:?RUNNER_TEMP is not set}"
uv_bin="$(readlink -f "$(command -v uv)")" || { echo "uv not found on PATH (run setup-uv first)" >&2; exit 1; }
uid="$(id -u)"
gid="$(id -g)"

# A cancelled job kills only the docker client, not the container, which would
# keep the test servers' ports on the host network busy. Remove leftovers of
# earlier jobs first (the runner executes one job at a time).
readonly LABEL="papaia-studio.ci=playwright"
mapfile -t stale < <(docker ps -aq --filter "label=${LABEL}")
if (( ${#stale[@]} > 0 )); then
  docker rm -f "${stale[@]}" >/dev/null
fi

# Node and some tools look the user up; give the runner's uid a passwd entry.
state="${runner_temp}/playwright-container"
mkdir -p "${state}/home"
docker run --rm --entrypoint cat "$IMAGE" /etc/passwd \
  | awk -F: -v uid="$uid" '$3 != uid' > "${state}/passwd"
printf 'ci:x:%s:%s:ci:%s:/bin/bash\n' "$uid" "$gid" "${state}/home" >> "${state}/passwd"
{
  cat /etc/hosts
  for host in ${PLAYWRIGHT_CONTAINER_HOSTS:-}; do
    printf '127.0.0.1 %s\n' "$host"
  done
} > "${state}/hosts"

env_args=()
for name in ${PLAYWRIGHT_CONTAINER_ENV:-}; do
  env_args+=(-e "$name")
done

exec docker run --rm --init --label "$LABEL" \
  --network host --ipc host \
  --user "${uid}:${gid}" \
  -v "${state}/passwd:/etc/passwd:ro" \
  -v "${state}/hosts:/etc/hosts:ro" \
  -v "${workspace}:${workspace}" \
  -v "${runner_temp}:${runner_temp}" \
  -v "${uv_bin}:/usr/local/bin/uv:ro" \
  -w "$workspace" \
  -e CI=true \
  -e HOME="${state}/home" \
  -e npm_config_cache="${state}/npm-cache" \
  -e UV_CACHE_DIR="${state}/uv-cache" \
  -e UV_PYTHON_INSTALL_DIR="${state}/uv-python" \
  -e UV_PROJECT_ENVIRONMENT="${state}/venv" \
  -e UV_PYTHON=3.12 \
  -e UV_LINK_MODE=copy \
  "${env_args[@]}" \
  "$IMAGE" bash -euo pipefail -c "$1"
