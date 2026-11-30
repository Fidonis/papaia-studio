#!/usr/bin/env bash
# Downloads a release archive, verifies it against a pinned SHA-256 and installs
# one executable from it into "${RUNNER_TEMP}/bin", which is added to the PATH
# of the following workflow steps. Nothing is installed system-wide.
#
# Usage: scripts/ci/install-verified.sh <url> <sha256> <path-in-archive> [name]
set -euo pipefail

if [[ $# -lt 3 ]]; then
  echo "usage: $0 <url> <sha256> <path-in-archive> [name]" >&2
  exit 2
fi
url="$1"
sha256="$2"
member="$3"
name="${4:-$(basename "$member")}"

bin_dir="${RUNNER_TEMP:?RUNNER_TEMP is not set}/bin"
work="$(mktemp -d "${RUNNER_TEMP}/install.XXXXXX")"
trap 'rm -rf "$work"' EXIT

archive="${work}/$(basename "$url")"
curl -fsSL --retry 3 -o "$archive" "$url"
echo "${sha256}  ${archive}" | sha256sum -c -
tar -xf "$archive" -C "$work" "$member"
mkdir -p "$bin_dir"
install -m 0755 "${work}/${member}" "${bin_dir}/${name}"
if [[ -n "${GITHUB_PATH:-}" ]]; then
  echo "$bin_dir" >> "$GITHUB_PATH"
fi
"${bin_dir}/${name}" --version
