# papaia Studio developer entry points. CI calls the same targets, so a green
# `make lint test` locally means a green pipeline.

SHELL := bash
.SHELLFLAGS := -euo pipefail -c
.DEFAULT_GOAL := help
MAKEFLAGS += --no-builtin-rules

# Python workspace members (keep in sync with [tool.uv.workspace] in pyproject.toml).
PY_MEMBERS := \
	packages/core \
	packages/cli \
	packages/builder-mcp \
	packages/context-verifier \
	services/control-plane \
	services/gateway \
	services/app-host \
	services/demo-connector

# `--locked` fails when uv.lock is out of date instead of silently rewriting it.
UV_RUN ?= uv run --locked

# Repository checks of the shared contract package (vendored, see kit.lock).
KIT := $(UV_RUN) papaia-kit
# Server code read by the static suite: every Python member's sources.
STATIC_PATHS := $(addsuffix /src,$(PY_MEMBERS))

# Container images: one per service Dockerfile plus the console. The tag is the
# project version (scripts/ci/release_check.py keeps every package on it), so a
# local build carries the names the add-on bundle pins (STU-27-A2).
VERSION ?= $(shell sed -n 's/^version = "\(.*\)"$$/\1/p' packages/core/pyproject.toml)
KIT_VERSION ?= $(shell sed -n 's/^version = "\(.*\)"$$/\1/p' kit.lock)
REVISION ?= $(shell git rev-parse HEAD 2>/dev/null || echo unknown)
IMAGE_PREFIX ?= ghcr.io/fidonis/papaia-studio
IMAGE_TAG ?= $(VERSION)
DOCKERFILES := $(sort $(wildcard services/*/Dockerfile) $(wildcard apps/console/Dockerfile) $(wildcard packages/builder-mcp/Dockerfile))

COMPOSE_DIR ?= deploy/compose
COMPOSE_FILE ?= $(COMPOSE_DIR)/docker-compose.yml
COMPOSE_ENV ?= $(COMPOSE_DIR)/.env
COMPOSE := docker compose -f $(COMPOSE_FILE) $(if $(wildcard $(COMPOSE_ENV)),--env-file $(COMPOSE_ENV))

SBOM_DIR ?= dist/sbom

.PHONY: help
help: ## List available targets
	@awk 'BEGIN {FS = ":.*## "} /^[a-zA-Z0-9_-]+:.*## / {printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}' $(MAKEFILE_LIST)

.PHONY: bootstrap
bootstrap: ## Install Python and Node dependencies and the pre-commit hooks
	uv sync --all-packages --locked
	npm ci
	@if command -v pre-commit >/dev/null 2>&1; then pre-commit install; \
	else echo "pre-commit not found; skipping hook installation (pipx install pre-commit)"; fi

# ---------------------------------------------------------------------------
# Lint
# ---------------------------------------------------------------------------
.PHONY: lint
lint: check-words check-glossary check-licenses check-project-license check-static check-skips check-release check-images check-scan-gate check-foreign-hosts check-handover lint-py lint-ts lint-yaml lint-shell lint-docker ## Run every linter, type checker and repository check

.PHONY: check-words
check-words: ## Denied terms with the contract package's word list (PLT-27)
	$(UV_RUN) python scripts/ci/kit_words.py

# The console texts live in TypeScript catalogues; scripts/i18n/export.mjs
# writes them to i18n/export/{de,en}.json for the kit's word check (W1-W5),
# which also reads the TSX text nodes, the gateway's messages, the mail
# templates and docs/guides. Any finding fails; there is no list of known
# findings (STU-30-A4).
.PHONY: check-glossary
check-glossary: ## Glossary word check over the console texts, TSX, messages, mails and guides; any finding fails (PLT-27, STU-30-A4)
	node scripts/i18n/export.mjs --check
	$(UV_RUN) python scripts/ci/check_glossary.py

.PHONY: i18n-export
i18n-export: ## Write i18n/export/{de,en}.json from the console catalogues
	node scripts/i18n/export.mjs

.PHONY: check-handover
check-handover: ## Data handover schema copy matches its pinned digest (papaia.data-handover/1, S-15)
	$(UV_RUN) python -c "from papaia_studio_core.handover import handover_schema, pinned_digest; handover_schema(); print('papaia.data-handover/1', pinned_digest())"

.PHONY: check-licenses
check-licenses: ## Licenses of every locked Python and npm dependency (PLT-40, license-exceptions.toml)
	@mkdir -p dist
	$(KIT) licenses check --python-project . --npm-lock package-lock.json --report dist/licenses-report.json

.PHONY: check-project-license
check-project-license: ## Project licence MIT in LICENSE, metadata, chart, images and SPDX headers (ADR-0083)
	$(UV_RUN) python scripts/ci/license_check.py

.PHONY: check-static
check-static: ## Static suite over the server code (PLT-63, static-exceptions.toml)
	$(KIT) conformance static $(STATIC_PATHS)

.PHONY: check-skips
check-skips: ## Every skipped test is registered in tests/skip-register.toml (PLT-38-A3)
	$(UV_RUN) python scripts/ci/skip_register.py

# Pages Studio serves: console, app host, templates, SDK and blocks. A built
# bundle or an image export is checked with FOREIGN_HOSTS_PATHS=<dir>.
FOREIGN_HOSTS_PATHS ?= apps/console/index.html apps/console/src apps/console/public \
	services/app-host/src templates packages/sdk/src packages/blocks/src

.PHONY: check-foreign-hosts
check-foreign-hosts: ## No font, script, style or frame from a foreign host (STU-13-A5)
	$(UV_RUN) python scripts/ci/foreign_hosts.py $(FOREIGN_HOSTS_PATHS)

.PHONY: check-release
check-release: ## One version everywhere, pinned add-on images, labelled Dockerfiles (STU-27, PLT-36-A2)
	$(UV_RUN) python scripts/ci/release_check.py

.PHONY: check-images
check-images: ## Add-on images pinned as name:version@sha256:digest, .env.example alike (PLT-36-A2)
	$(UV_RUN) python scripts/release_images.py check

.PHONY: check-scan-gate
check-scan-gate: ## Image scan gate self test: seeded fixable findings fail, findings without a fix pass (PLT-36-A4)
	uv run --locked --only-group dev bash scripts/ci/scan-gate-self-test.sh

.PHONY: lint-py
lint-py: ## ruff (lint + format check) and mypy --strict per member
	$(UV_RUN) ruff check .
	$(UV_RUN) ruff format --check .
	@for m in $(PY_MEMBERS); do \
		echo "mypy $$m"; \
		$(UV_RUN) mypy "$$m/src" "$$m/tests" || exit 1; \
	done

.PHONY: lint-ts
lint-ts: ## eslint and tsc --noEmit for all npm workspaces
	npm run lint
	npm run typecheck

.PHONY: lint-yaml
lint-yaml: ## yamllint with the repository config
	$(UV_RUN) yamllint --strict .

.PHONY: lint-shell
lint-shell: ## shellcheck all tracked shell scripts
	@files="$$(find . -name '*.sh' -not -path './node_modules/*' -not -path './.git/*' -not -path '*/.venv/*' -not -path '*/node_modules/*')"; \
	if [[ -n "$$files" ]]; then echo "$$files" | xargs shellcheck --severity=style; else echo "no shell scripts"; fi

# Every Dockerfile in the tree, including deploy helpers that are not published images.
LINT_DOCKERFILES := $(DOCKERFILES) $(wildcard deploy/compose/*/Dockerfile)
HADOLINT_IMAGE ?= docker.io/hadolint/hadolint:v2.15.1@sha256:32dac94127fd60b7b7e3fbfc65e1383b9b5e25c9bfd7b8536de7a539fe68a12d

.PHONY: lint-docker
lint-docker: ## hadolint all Dockerfiles (local binary, else the hadolint container)
	@if [[ -z "$(strip $(LINT_DOCKERFILES))" ]]; then echo "no Dockerfiles"; \
	elif command -v hadolint >/dev/null 2>&1; then hadolint $(LINT_DOCKERFILES); \
	elif command -v docker >/dev/null 2>&1; then \
		for df in $(LINT_DOCKERFILES); do echo "hadolint $$df"; docker run --rm -i $(HADOLINT_IMAGE) < "$$df" || exit 1; done; \
	else echo "neither hadolint nor docker available; skipping (CI runs it)"; fi

# ---------------------------------------------------------------------------
# Test
# ---------------------------------------------------------------------------
.PHONY: test
test: test-py test-ts test-deploy test-templates test-repo test-i18n ## Run all unit and integration tests (pull request run)

.PHONY: test-py
test-py: ## pytest with coverage floors (scripts/coverage-floor.sh), one run per member; no pairing tests
	@for m in $(PY_MEMBERS); do \
		echo "pytest $$m"; \
		$(UV_RUN) pytest "$$m/tests" -m "not pairing" --cov="$$m/src" --cov-report=term-missing \
			--cov-fail-under="$$(scripts/coverage-floor.sh "$$m")" || exit 1; \
	done

# Pairing tests need a live environment and are not part of the pull request
# run (TS-11). A member without pairing tests exits with 5 (nothing collected).
.PHONY: test-pairing
test-pairing: ## Pairing tests against a running environment (MS SQL: make mssql-test-up)
	@for m in $(PY_MEMBERS); do \
		echo "pytest -m pairing $$m"; \
		status=0; $(UV_RUN) pytest "$$m/tests" -m pairing -p no:cacheprovider || status=$$?; \
		if [[ $$status -ne 0 && $$status -ne 5 ]]; then exit $$status; fi; \
	done

.PHONY: test-repo
test-repo: ## Repository tests: CI definition, skip register, wording check
	$(UV_RUN) pytest tests/repo -q -p no:cacheprovider
	MYPYPATH=scripts/ci:scripts $(UV_RUN) mypy tests/repo scripts/ci scripts/release_images.py

.PHONY: test-i18n
test-i18n: ## Tests of the console text export (node --test)
	node --test scripts/i18n/export.test.mjs

.PHONY: test-ts
test-ts: ## vitest for the SDK and the console
	npm test

.PHONY: test-deploy
test-deploy: ## Deployment artefact tests (Compose, Helm, config-as-code; no containers)
	$(UV_RUN) pytest deploy/tests -q -p no:cacheprovider
	MYPYPATH=deploy/tests $(UV_RUN) mypy deploy/tests

.PHONY: test-templates
test-templates: ## Server check pipeline on every starter template
	npm run check -w @papaia-studio/templates

# The kit's browser tool comes from the vendored npm package in
# vendor/papaia-kit/js/kit-js.lock (scripts/design-tools.sh installs it with its
# peers and Chromium into .pk/); the gate runs on the console build.
.PHONY: design-tools
design-tools: ## Install pk-conform of the vendored kit, its locked peers and Chromium into .pk/
	scripts/design-tools.sh

.PHONY: design
design: design-tools ## Design check of the console pages of ui/pages.yaml, both themes (optional PORT=, REPORT=)
	npm run build -w @papaia-studio/console
	scripts/design-check.sh "$(or $(PORT),57960)" "$(or $(REPORT),design-report.json)"

.PHONY: kit-specimen
kit-specimen: ## Render the specimen page /_kit/specimen again from the vendored kit
	$(UV_RUN) python scripts/ci/kit_specimen.py --write

.PHONY: smoke
smoke: ## Smoke test a running stack (see tests/smoke/smoke.sh)
	tests/smoke/smoke.sh

.PHONY: e2e
e2e: ## Playwright end-to-end suite (expects a running stack, see compose-up)
	npm run e2e

# ---------------------------------------------------------------------------
# Images and supply chain
# ---------------------------------------------------------------------------
# Release images (docs/operations/release.md): both platforms, the BuildKit
# pinned by digest, fixed times, no attestation inside the index, one OCI
# archive per image in $(IMAGE_OUT); nothing is pushed. `build-images` below
# stays the quick single-platform build for development.
IMAGE_OUT ?= dist/images
IMAGE_BUILDER ?= papaia-studio-images
RELEASE_IMAGES := $(UV_RUN) python scripts/release_images.py

.PHONY: image-build
image-build: ## Reproducible build of the seven images for amd64 and arm64 into $(IMAGE_OUT) (no push)
	$(RELEASE_IMAGES) build --out $(IMAGE_OUT) --builder $(IMAGE_BUILDER) $(IMAGE_BUILD_FLAGS)

# The release digests are the ones of the CI build (step summary of the
# workflow "Images" on a release branch): `make image-pin
# IMAGE_DIGESTS="console=sha256:... gateway=sha256:..."` writes those instead of
# the digests of the last local build (docs/operations/release.md).
.PHONY: image-pin
image-pin: ## Write the digests of the last image-build (or IMAGE_DIGESTS) into the add-on (compose file and .env.example)
	$(RELEASE_IMAGES) pin --out $(IMAGE_OUT) $(foreach d,$(IMAGE_DIGESTS),--digest '$(d)')

.PHONY: image-verify-pin
image-verify-pin: ## Build again and compare every digest with the pin of the add-on
	$(RELEASE_IMAGES) verify-pin --out $(IMAGE_OUT) --builder $(IMAGE_BUILDER) $(IMAGE_BUILD_FLAGS)

.PHONY: image-summary
image-summary: ## Markdown of the last image-build: references, state against the pin, manifest per platform
	@$(RELEASE_IMAGES) summary --out $(IMAGE_OUT)

.PHONY: image-layouts
image-layouts: ## One OCI layout per image and platform from the last image-build (prints reference, platform, layout)
	@$(RELEASE_IMAGES) layouts --out $(IMAGE_OUT)

.PHONY: build-images
build-images: ## Build every component image locally for this host (development; context: repository root)
	@if [[ -z "$(DOCKERFILES)" ]]; then echo "no Dockerfiles yet"; exit 0; fi; \
	for df in $(DOCKERFILES); do \
		name="$$(basename "$$(dirname "$$df")")"; \
		echo "building $(IMAGE_PREFIX)-$$name:$(IMAGE_TAG) from $$df"; \
		docker build -f "$$df" -t "$(IMAGE_PREFIX)-$$name:$(IMAGE_TAG)" \
			--build-arg VERSION=$(VERSION) --build-arg KIT_VERSION=$(KIT_VERSION) \
			--build-arg REVISION=$(REVISION) . || exit 1; \
	done

# Same scanner and gate as the image workflow: the scanner writes the complete
# JSON report, the gate (scripts/ci/image_scan_gate.py) fails on CRITICAL and
# HIGH findings with a fix and lists those without one in $(SCAN_DIR)/no-fix.txt;
# exceptions only as 14-day third-party entries in .trivyignore.yaml
# (docs/operations/release.md). Local images are read from a saved archive,
# third-party images straight from their registry.
TRIVY_IMAGE ?= docker.io/aquasec/trivy:0.70.0@sha256:be1190afcb28352bfddc4ddeb71470835d16462af68d310f9f4bca710961a41e
SCAN_DIR ?= dist/scan
TRIVY_CACHE ?= papaia-studio-trivy-cache
TRIVY_RUN := docker run --rm --cap-drop ALL --security-opt no-new-privileges \
	-v "$(CURDIR)/$(SCAN_DIR):/scan" \
	-v $(TRIVY_CACHE):/root/.cache $(TRIVY_IMAGE) image --quiet --timeout 30m \
	--scanners vuln --format json
SCAN_GATE := uv run --locked --only-group dev python scripts/ci/image_scan_gate.py \
	--exceptions .trivyignore.yaml --no-fix $(SCAN_DIR)/no-fix.txt
# Locally built images have the platform of this host.
HOST_PLATFORM := linux/$(shell uname -m | sed -e 's/x86_64/amd64/' -e 's/aarch64/arm64/')

.PHONY: image-scan
image-scan: ## Scan every built image and every pinned third-party image (run build-images first)
	@mkdir -p $(SCAN_DIR); rm -f $(SCAN_DIR)/no-fix.txt; status=0; \
	for df in $(DOCKERFILES); do \
		name="$$(basename "$$(dirname "$$df")")"; image="$(IMAGE_PREFIX)-$$name:$(IMAGE_TAG)"; \
		docker image inspect "$$image" >/dev/null 2>&1 || { echo "$$image not built; run 'make build-images'"; exit 1; }; \
		echo "scan $$image"; docker save "$$image" -o "$(SCAN_DIR)/$$name.tar"; \
		$(TRIVY_RUN) --output "/scan/$$name.json" --input "/scan/$$name.tar" || exit 1; \
		$(SCAN_GATE) --report "$(SCAN_DIR)/$$name.json" --image "$$image" --platform $(HOST_PLATFORM) || status=1; \
	done; \
	for ref in $$($(UV_RUN) python scripts/ci/release_check.py --print-third-party); do \
		name="third-party-$$(printf '%s' "$$ref" | tr -c 'A-Za-z0-9.-' '_' | cut -c1-120)"; \
		echo "scan $$ref"; \
		$(TRIVY_RUN) --output "/scan/$$name.json" --platform linux/amd64 --image-src remote "$$ref" || exit 1; \
		$(SCAN_GATE) --report "$(SCAN_DIR)/$$name.json" --image "$$ref" --platform linux/amd64 || status=1; \
	done; \
	echo "findings without a fix: $(SCAN_DIR)/no-fix.txt"; exit $$status

# The wiki test image of the rights proof (MediaWiki on Debian 13) is not a
# component image, so the image workflow does not build it. Its Debian packages
# pass the same gate: no HIGH or CRITICAL finding with a fix.
RP_WIKI_IMAGE ?= papaia-studio-rp/mediawiki-oauth:local

.PHONY: rights-proof-image-scan
rights-proof-image-scan: ## Build the wiki test image of the rights proof and scan its Debian packages (no HIGH/CRITICAL with a fix)
	@mkdir -p $(SCAN_DIR); rm -f $(SCAN_DIR)/no-fix.txt
	docker build -t "$(RP_WIKI_IMAGE)" $(COMPOSE_DIR)/rights-proof/mediawiki
	docker save "$(RP_WIKI_IMAGE)" -o "$(SCAN_DIR)/rp-mediawiki.tar"
	$(TRIVY_RUN) --pkg-types os --output /scan/rp-mediawiki.json --input /scan/rp-mediawiki.tar
	$(SCAN_GATE) --report $(SCAN_DIR)/rp-mediawiki.json --image "$(RP_WIKI_IMAGE)" --platform $(HOST_PLATFORM)

.PHONY: sbom
sbom: ## CycloneDX SBOMs for the source tree and every built image (requires syft)
	@command -v syft >/dev/null 2>&1 || { echo "syft is required: https://github.com/anchore/syft"; exit 1; }
	mkdir -p $(SBOM_DIR)
	syft dir:. -o cyclonedx-json=$(SBOM_DIR)/source.cdx.json
	@for df in $(DOCKERFILES); do \
		name="$$(basename "$$(dirname "$$df")")"; \
		image="$(IMAGE_PREFIX)-$$name:$(IMAGE_TAG)"; \
		if docker image inspect "$$image" >/dev/null 2>&1; then \
			syft "docker:$$image" -o "cyclonedx-json=$(SBOM_DIR)/$$name.cdx.json"; \
		else echo "image $$image not built; run 'make build-images' first"; fi; \
	done

# ---------------------------------------------------------------------------
# Local stack
# ---------------------------------------------------------------------------
.PHONY: compose-up
compose-up: ## Start the standalone stack (deploy/compose)
	@test -f $(COMPOSE_ENV) || { echo "$(COMPOSE_ENV) missing: copy $(COMPOSE_DIR)/.env.example and fill it in"; exit 1; }
	$(COMPOSE) up -d --build --wait

.PHONY: compose-down
compose-down: ## Stop the standalone stack (volumes are kept)
	$(COMPOSE) down

# Test overlays and services of release 0.2 (deploy/compose/README.md).
RP_COMPOSE := $(COMPOSE) -f $(COMPOSE_DIR)/rights-proof/docker-compose.rights-proof.yml
ENTRA_COMPOSE := $(COMPOSE) -f $(COMPOSE_DIR)/docker-compose.entra-mock.yml
MAIL_COMPOSE := $(COMPOSE) -f $(COMPOSE_DIR)/docker-compose.mail-test.yml
SPEECH_COMPOSE := $(COMPOSE) -f $(COMPOSE_DIR)/docker-compose.speech-test.yml
SUITE_COMPOSE := $(COMPOSE) -f $(COMPOSE_DIR)/docker-compose.suite-test.yml
SUITE_DEMO_COMPOSE := $(SUITE_COMPOSE) -f $(COMPOSE_DIR)/docker-compose.speech-test.yml -f $(COMPOSE_DIR)/docker-compose.suite-demo.yml
LOADTEST_PEAK_VUS ?= 30
K6_IMAGE ?= docker.io/grafana/k6:1.3.0@sha256:3ddc8b1a33a2c3d8edc6e99b6a762ae36cba08788463458f5e6a7703e14eb77d
LOADTEST_PROFILE ?= load
# Comma-separated development users; empty: the six of the script.
LOADTEST_USERS ?=

.PHONY: mssql-test-up
mssql-test-up: ## Start the MS SQL test database with synthetic orders (profile mssql-test)
	$(COMPOSE_DIR)/mssql/make-test-cert.sh
	$(COMPOSE) --profile mssql-test up -d --wait mssql
	$(COMPOSE) --profile mssql-test run --rm mssql-seed

.PHONY: rights-proof-up
rights-proof-up: ## Start the stack with the real papaia MCP servers and seed them (M2)
	@test -f $(COMPOSE_ENV) || { echo "$(COMPOSE_ENV) missing"; exit 1; }
	$(RP_COMPOSE) --profile dev --profile rights-proof up -d --build --wait
	$(RP_COMPOSE) --profile rights-proof run --rm rights-proof-seed

.PHONY: rights-proof-test
rights-proof-test: ## Run the rights-proof suite against `make rights-proof-up` (about 25 minutes)
	cd tests/e2e && PAPAIA_STUDIO_E2E_RIGHTS_PROOF=1 npx playwright test -c rights-proof/playwright.config.ts

.PHONY: entra-mock-up
entra-mock-up: ## Start the stack signing in against the mock Entra ID and Graph (S7)
	@test -f $(COMPOSE_ENV) || { echo "$(COMPOSE_ENV) missing"; exit 1; }
	$(ENTRA_COMPOSE) --profile dev --profile entra-mock up -d --build --wait

.PHONY: mail-test-up
mail-test-up: ## Start the stack with mail over STARTTLS, a webhook stub and the works-council digest (S12, M8)
	@test -f $(COMPOSE_ENV) || { echo "$(COMPOSE_ENV) missing"; exit 1; }
	$(COMPOSE_DIR)/mailpit/make-test-cert.sh
	$(MAIL_COMPOSE) --profile dev up -d --build --wait

# The full-stack projects of Playwright exist only for a known address: the one
# in the environment, else the public URL of the stack's own env file.
E2E_BASE_URL ?= $(shell sed -n 's/^PAPAIA_STUDIO_PUBLIC_URL=//p' $(COMPOSE_ENV) 2>/dev/null | tail -n 1)
PAPAIA_STUDIO_E2E_BASE_URL ?= $(E2E_BASE_URL)
NEEDS_STACK = @test -n "$(PAPAIA_STUDIO_E2E_BASE_URL)" || { echo "no stack to test: set PAPAIA_STUDIO_E2E_BASE_URL, or PAPAIA_STUDIO_PUBLIC_URL in $(COMPOSE_ENV)"; exit 1; }

.PHONY: mail-test
mail-test: ## Run the mail and webhook suite against `make mail-test-up`
	$(NEEDS_STACK)
	cd tests/e2e && PAPAIA_STUDIO_E2E_BASE_URL="$(PAPAIA_STUDIO_E2E_BASE_URL)" PAPAIA_STUDIO_E2E_MAIL=1 npx playwright test full-stack/mail.spec.ts

.PHONY: speech-test-up
speech-test-up: ## Start the stack with a stand-in for the speech model (fixed answers, ADR-0090)
	@test -f $(COMPOSE_ENV) || { echo "$(COMPOSE_ENV) missing"; exit 1; }
	$(SPEECH_COMPOSE) --profile dev up -d --build --wait

.PHONY: speech-test
speech-test: ## Run the voice suite against `make speech-test-up`
	$(NEEDS_STACK)
	cd tests/e2e && PAPAIA_STUDIO_E2E_BASE_URL="$(PAPAIA_STUDIO_E2E_BASE_URL)" PAPAIA_STUDIO_E2E_SPEECH=1 npx playwright test full-stack/speech.spec.ts

# The builder MCP server needs its secret on both sides. The env file of the dev
# profile may leave it empty, so a value of this start only is taken unless the
# environment has one.
.PHONY: suite-test-up
suite-test-up: ## Start the stack beside a stand-in for papaia Flow, found in a platform catalog (ADR-0091)
	@test -f $(COMPOSE_ENV) || { echo "$(COMPOSE_ENV) missing"; exit 1; }
	$(COMPOSE_DIR)/suite-double/prepare.sh
	@PAPAIA_STUDIO_BUILDER_CLIENT_SECRET="$${PAPAIA_STUDIO_BUILDER_CLIENT_SECRET:-$$(openssl rand -hex 32)}" \
		$(SUITE_COMPOSE) --profile dev --profile builder up -d --build --wait

.PHONY: suite-demo-up
suite-demo-up: ## Start the suite test stack with every stand-in (model, speech, wiki, Flow) and seed it, for a click-through of the templates
	@test -f $(COMPOSE_ENV) || { echo "$(COMPOSE_ENV) missing"; exit 1; }
	$(COMPOSE_DIR)/suite-double/prepare.sh
	@PAPAIA_STUDIO_BUILDER_CLIENT_SECRET="$${PAPAIA_STUDIO_BUILDER_CLIENT_SECRET:-$$(openssl rand -hex 32)}" \
		$(SUITE_DEMO_COMPOSE) --profile dev --profile builder up -d --build --wait
	$(MAKE) suite-demo-seed

.PHONY: suite-demo-seed
suite-demo-seed: ## Pin the wiki's tool, enable the template workflows and publish the decision app (`make suite-demo-up` runs it)
	$(NEEDS_STACK)
	npm run build -w @papaia-studio/sdk && npm run vendor -w @papaia-studio/templates
	cd tests/e2e && PAPAIA_STUDIO_E2E_BASE_URL="$(PAPAIA_STUDIO_E2E_BASE_URL)" npx playwright test -c suite/seed.config.ts

.PHONY: suite-demo-down
suite-demo-down: ## Stop the stack of `make suite-demo-up` (volumes are kept)
	$(SUITE_DEMO_COMPOSE) --profile dev --profile builder down

.PHONY: suite-test
suite-test: ## Run the suite tests against `make suite-test-up`
	$(NEEDS_STACK)
	cd tests/e2e && PAPAIA_STUDIO_E2E_BASE_URL="$(PAPAIA_STUDIO_E2E_BASE_URL)" npx playwright test -c suite/playwright.config.ts

.PHONY: entra-test
entra-test: ## Run the Entra suite against `make entra-mock-up`
	cd tests/e2e && PAPAIA_STUDIO_E2E_ENTRA=1 npx playwright test -c entra/playwright.config.ts

.PHONY: loadtest
loadtest: ## k6 load test against a running dev stack (LOADTEST_PROFILE=smoke|load|hold|soak)
	@test -f $(COMPOSE_ENV) || { echo "$(COMPOSE_ENV) missing"; exit 1; }
	@# Only these two values are read: the env file is a Compose file, not a shell
	@# script (an unquoted PAPAIA_STUDIO_OIDC_SCOPES=openid profile email breaks `source`).
	public_url="$$(sed -n 's/^PAPAIA_STUDIO_PUBLIC_URL=//p' $(COMPOSE_ENV) | tail -n 1)"; \
	password="$$(sed -n 's/^PAPAIA_STUDIO_DEV_USER_PASSWORD=//p' $(COMPOSE_ENV) | tail -n 1)"; \
	docker run --rm --network host -v "$(CURDIR)/deploy/loadtest/k6:/scripts" -w /scripts \
	  -e PUBLIC_URL="$${public_url}" -e USER_PASSWORD="$${password}" \
	  -e INSECURE_TLS=1 -e PROFILE=$(LOADTEST_PROFILE) -e PEAK_VUS=$(LOADTEST_PEAK_VUS) \
	  -e USERS="$(LOADTEST_USERS)" $(K6_IMAGE) run /scripts/studio.js
