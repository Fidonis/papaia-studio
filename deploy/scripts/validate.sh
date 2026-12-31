#!/usr/bin/env bash
# Validates the deployment artefacts under deploy/ without starting the stack.
#
#   compose  docker compose config for the standalone stack (all profiles)
#   addon    docker compose config for the papAIa add-on (all profiles) and,
#            with PAPAIA_ADDONS_DIR set, the papaia-addons contract checker
#   helm     helm lint --strict + helm template (alpine/helm container) and
#            kubeconform -strict on the rendered manifests
#   yaml     yamllint --strict on deploy/
#   shell    shellcheck on every shell script under deploy/
#   tests    pytest, ruff and mypy --strict for deploy/tests
#   all      everything above (default)
#
# Container images used: alpine/helm and ghcr.io/yannh/kubeconform (pinned
# below). Python tooling runs through uv in UV_PROJECT_ENVIRONMENT (default
# /tmp/papaia-studio-venv-deploy).
#
# Usage: deploy/scripts/validate.sh [compose|addon|helm|yaml|shell|tests|all]...
set -euo pipefail

readonly HELM_IMAGE="docker.io/alpine/helm:3.19.0"
readonly KUBECONFORM_IMAGE="ghcr.io/yannh/kubeconform:v0.7.0"
readonly KUBERNETES_VERSION="1.31.0"

deploy_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
repo_root="$(cd "${deploy_dir}/.." && pwd)"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

export UV_PROJECT_ENVIRONMENT="${UV_PROJECT_ENVIRONMENT:-/tmp/papaia-studio-venv-deploy}"

log() { printf '\n==> %s\n' "$*"; }

# Fills every placeholder of an .env.example with a syntactically valid dummy
# value so that `docker compose config` can interpolate without real secrets.
dummy_env() {
  sed -E \
    -e 's/=CHANGE_ME$/=validate-only/' \
    -e 's/=GENERATE_SECRET$/=validate-only/' \
    -e 's#^PAPAIA_CONFIG_DIR=.*#PAPAIA_CONFIG_DIR=/opt/papaia-config#' \
    -e 's#^OIDC_ISSUER=.*#OIDC_ISSUER=https://auth.example.com/realms/papaia#' \
    -e 's#^PAPAIA_STUDIO_PUBLIC_URL=validate-only#PAPAIA_STUDIO_PUBLIC_URL=https://tools.example.com#' \
    -e 's#^PAPAIA_STUDIO_USERCONTENT_URL=validate-only#PAPAIA_STUDIO_USERCONTENT_URL=https://example-apps.com#' \
    "$1" > "$2"
}

check_compose() {
  log "compose: standalone stack"
  dummy_env "${deploy_dir}/compose/.env.example" "${work}/standalone.env"
  for profiles in "" "dev" "dev,redis,builder" "dev,mssql-test"; do
    COMPOSE_PROFILES="$profiles" docker compose \
      -f "${deploy_dir}/compose/docker-compose.yml" \
      --env-file "${work}/standalone.env" config --quiet
    echo "ok: profiles='${profiles}'"
  done
}

check_addon() {
  log "compose: papAIa add-on"
  dummy_env "${deploy_dir}/papaia-addon/.env.example" "${work}/addon.env"
  # Without and with a second domain for apps (E-20); never a published port.
  for usercontent in "" "https://example-apps.com"; do
    sed -i.bak -e "s#^PAPAIA_STUDIO_USERCONTENT_URL=.*#PAPAIA_STUDIO_USERCONTENT_URL=${usercontent}#" \
      "${work}/addon.env"
    if docker compose -p papaia-studio -f "${deploy_dir}/papaia-addon/docker-compose.yml" \
      --env-file "${work}/addon.env" config | grep -Eq '^ +ports:'; then
      echo "error: a service of the add-on publishes a port" >&2
      return 1
    fi
    echo "ok: app domain='${usercontent}'"
  done
  if [[ -n "${PAPAIA_ADDONS_DIR:-}" ]]; then
    log "papaia-addons contract (tools/components.py check)"
    # The checker requires the directory name to equal the manifest name.
    mkdir -p "${work}/catalog"
    cp -R "${deploy_dir}/papaia-addon" "${work}/catalog/papaia-studio"
    python3 "${PAPAIA_ADDONS_DIR}/tools/components.py" --root "${work}/catalog" check
    echo "ok: add-on contract"
  else
    echo "skip: set PAPAIA_ADDONS_DIR to a papaia-addons checkout for the contract check"
  fi
}

check_helm() {
  local chart="${deploy_dir}/helm/papaia-studio"
  for values in default full ha files; do
    log "helm: lint and template (${values} values)"
    docker run --rm -v "${chart}:/chart:ro" "$HELM_IMAGE" \
      lint /chart --strict -f "/chart/ci/${values}-values.yaml"
    docker run --rm -v "${chart}:/chart:ro" "$HELM_IMAGE" \
      template papaia-studio /chart --namespace papaia-studio -f "/chart/ci/${values}-values.yaml" \
      > "${work}/rendered-${values}.yaml"
    log "kubeconform (${values} values)"
    docker run --rm -v "${work}:/work:ro" "$KUBECONFORM_IMAGE" \
      -strict -summary -kubernetes-version "$KUBERNETES_VERSION" "/work/rendered-${values}.yaml"
  done
}

check_yaml() {
  log "yamllint"
  (cd "$repo_root" && uv run --locked --package papaia-studio-core yamllint --strict deploy)
}

check_shell() {
  log "shellcheck"
  find "$deploy_dir" -name '*.sh' -print0 | xargs -0 shellcheck --severity=style
  echo "ok"
}

check_tests() {
  log "deploy/tests: pytest, ruff, mypy --strict"
  cd "$repo_root"
  # All workspace packages: the add-on tests load the services' own settings
  # and start checks (gateway, control plane, app host) and use psycopg.
  uv run --locked --all-packages pytest deploy/tests -q -p no:cacheprovider
  uv run --locked --all-packages ruff check deploy/tests
  uv run --locked --all-packages ruff format --check deploy/tests
  MYPYPATH=deploy/tests uv run --locked --all-packages mypy deploy/tests
}

targets=("$@")
[[ ${#targets[@]} -gt 0 ]] || targets=(all)
for target in "${targets[@]}"; do
  case "$target" in
    compose) check_compose ;;
    addon) check_addon ;;
    helm) check_helm ;;
    yaml) check_yaml ;;
    shell) check_shell ;;
    tests) check_tests ;;
    all) check_compose; check_addon; check_helm; check_yaml; check_shell; check_tests ;;
    *) echo "unknown target: $target" >&2; exit 2 ;;
  esac
done
log "all requested checks passed"
