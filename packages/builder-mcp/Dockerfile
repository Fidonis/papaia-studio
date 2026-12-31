# syntax=docker/dockerfile:1
# papaia-studio-builder-mcp: MCP server for chat clients that draft and check apps (spec section 11).
# It never publishes. Build context is the repository root:
#   docker build -f packages/builder-mcp/Dockerfile -t papaia-studio-builder-mcp .
# Run with a read-only root filesystem; the service writes nothing to disk:
#   docker run --read-only --cap-drop ALL --security-opt no-new-privileges \
#     -e PAPAIA_STUDIO_PUBLIC_URL=https://tools.example.com \
#     -e PAPAIA_STUDIO_BUILDER_CLIENT_SECRET_FILE=/run/secrets/builder_client_secret \
#     papaia-studio-builder-mcp

# Images are pinned by tag and digest in the ARGs below; hadolint cannot see through ARGs.
# hadolint global ignore=DL3006
ARG PYTHON_IMAGE=python:3.12-slim-bookworm@sha256:935c3c5b12357a7e10caa9c1e6ca5692344d97cf229832ef584be2cec9fc03df
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.11.28@sha256:0f36cb9361a3346885ca3677e3767016687b5a170c1a6b88465ec14aefec90aa
ARG NODE_IMAGE=node:22.23.5-alpine3.23@sha256:6868d4695b947ee120bffaa463fecd68cde370d7bfec92955e7c8ac576b4f475

FROM ${UV_IMAGE} AS uv

# Drafts start from the templates with the block runtime and the SDK vendored
# into them. They are built here from packages/blocks and packages/sdk of the
# same commit (.dockerignore keeps any copy in the working tree out), so an
# image never ships the runtime of an earlier build (ADR-0119).
# The files are JavaScript and CSS, the same on every platform: the stage runs
# on the machine that builds, never under emulation.
FROM --platform=$BUILDPLATFORM ${NODE_IMAGE} AS templates
# The release build sets the commit time (scripts/release_images.py); installers read it.
ARG SOURCE_DATE_EPOCH
WORKDIR /src
ENV CI=true \
    npm_config_fund=false \
    npm_config_audit=false \
    npm_config_update_notifier=false
COPY package.json package-lock.json ./
COPY packages/sdk/package.json packages/sdk/
COPY packages/blocks/package.json packages/blocks/
COPY templates/package.json templates/
# The block runtime's bundler loads its code for this platform from an optional
# dependency; the check names a binding npm left out, and one more attempt is a
# clean install (the same steps as apps/console/Dockerfile).
COPY apps/console/scripts/native-bindings.mjs apps/console/scripts/
RUN for attempt in 1 2; do \
      npm ci --ignore-scripts --include-workspace-root \
        --workspace @papaia-studio/sdk \
        --workspace @papaia-studio/blocks \
        --workspace @papaia-studio/templates \
      && node apps/console/scripts/native-bindings.mjs && exit 0; \
      echo "npm ci attempt ${attempt}: a native binding is missing" >&2; \
    done; exit 1
COPY tsconfig.base.json ./
COPY packages/sdk packages/sdk
COPY packages/blocks packages/blocks
COPY templates templates
RUN npm run build --workspace @papaia-studio/sdk \
 && npm run vendor --workspace @papaia-studio/templates
# The prompt pack's examples carry the SDK too (as `npm run check` vendors them).
WORKDIR /src/templates
RUN node scripts/vendor-sdk.mjs prompt-pack/examples/dashboard prompt-pack/examples/form \
 && rm -rf node_modules

FROM ${PYTHON_IMAGE} AS build
# The release build sets the commit time (scripts/release_images.py); installers read it.
ARG SOURCE_DATE_EPOCH
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv
WORKDIR /src
COPY . .
# uv_cache.json records the build time of the local packages (installer state,
# not read at run time); dropping it and its RECORD line keeps the venv reproducible.
# The bytecode is compiled by one process in a fixed order: uv's parallel workers
# now and then write another, equally valid file for the same source.
# -B keeps the interpreter from writing one with a time stamp when it starts.
# .dockerignore drops *.md, but the build backend validates the readme of every
# workspace member; placeholders keep metadata valid without shipping docs.
RUN find packages services -maxdepth 2 -name pyproject.toml -execdir touch README.md \; \
 && uv sync --locked --no-dev --no-editable --package papaia-studio-builder-mcp \
 && find /opt/venv -path '*.dist-info/uv_cache.json' -delete \
 && find /opt/venv -path '*.dist-info/RECORD' -exec sed -i '/\.dist-info\/uv_cache\.json,/d' {} + \
 && PYTHONHASHSEED=0 /opt/venv/bin/python -B -m compileall -q -j 1 /opt/venv/lib

FROM ${PYTHON_IMAGE}
# The release build sets the commit time (scripts/release_images.py); installers read it.
ARG SOURCE_DATE_EPOCH
# CVE-2025-6020 (HIGH): the pinned base ships the pam packages at
# 1.5.2-6+deb12u2; no digest of the tag carries the fixed 1.5.2-6+deb12u3 yet.
# CVE-2026-124851 and CVE-2026-85091 (HIGH): it ships libzstd1 1.5.4+dfsg2-5
# and zlib1g 1:1.2.13.dfsg-1; bookworm-security has the fixed +deb12u1, and the
# newest digest of the tag carries neither fix either.
# CVE-2026-136270 (HIGH) in libc6 and libc-bin 2.36-9+deb12u14 and
# CVE-2026-53613 (HIGH) in the util-linux packages 2.38.1-5+deb12u3 are fixed
# in bookworm-security as well, and so is CVE-2026-150246 (HIGH) in login and
# passwd 1:4.13+dfsg1-1+deb12u2. This step upgrades exactly these eighteen
# packages from bookworm-security in the runtime stage and goes away with the
# next base re-pin that includes them. It
# removes the package lists, logs and caches apt and dpkg write, so two builds
# of one commit still give the same image (docs/operations/release.md).
RUN apt-get update \
 && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends --only-upgrade \
      libpam-modules=1.5.2-6+deb12u3 \
      libpam-modules-bin=1.5.2-6+deb12u3 \
      libpam-runtime=1.5.2-6+deb12u3 \
      libpam0g=1.5.2-6+deb12u3 \
      libzstd1=1.5.4+dfsg2-5+deb12u1 \
      zlib1g=1:1.2.13.dfsg-1+deb12u1 \
      libc6=2.36-9+deb12u15 \
      libc-bin=2.36-9+deb12u15 \
      bsdutils=1:2.38.1-5+deb12u4 \
      libblkid1=2.38.1-5+deb12u4 \
      libmount1=2.38.1-5+deb12u4 \
      libsmartcols1=2.38.1-5+deb12u4 \
      libuuid1=2.38.1-5+deb12u4 \
      mount=2.38.1-5+deb12u4 \
      util-linux=2.38.1-5+deb12u4 \
      util-linux-extra=2.38.1-5+deb12u4 \
      login=1:4.13.1+dfsg1-0+deb12u1 \
      passwd=1:4.13.1+dfsg1-0+deb12u1 \
 && apt-get clean \
 && rm -rf /var/lib/apt/lists/* /var/cache/apt/*.bin /var/log/apt /var/log/dpkg.log \
      /var/log/alternatives.log \
      /var/cache/debconf/*-old /var/lib/dpkg/*-old /var/cache/ldconfig/aux-cache
# Version metadata (docs/operations/release.md): the build refuses to run without
# VERSION and KIT_VERSION, so no image leaves without its labels.
ARG VERSION
ARG KIT_VERSION
ARG REVISION=unknown
LABEL org.opencontainers.image.title="papaia-studio-builder-mcp" \
      org.opencontainers.image.description="MCP server that lets chat clients draft and check papaia Studio apps without publishing rights" \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.vendor="Fidonis GmbH and contributors" \
      org.opencontainers.image.source="https://github.com/Fidonis/papaia-studio" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.revision="${REVISION}" \
      de.fidonis.papaia-kit.version="${KIT_VERSION}"
RUN { [ -n "${VERSION}" ] && [ -n "${KIT_VERSION}" ]; } || { echo "build arguments VERSION and KIT_VERSION are required" >&2; exit 1; } \
 && groupadd --system --gid 10001 papaia-studio \
 && useradd --system --uid 10001 --gid papaia-studio --no-create-home --shell /usr/sbin/nologin papaia-studio
COPY --from=build /opt/venv /opt/venv
COPY LICENSE THIRD_PARTY_LICENSES.md /usr/share/doc/papaia-studio/
COPY --from=templates /src/templates /opt/papaia-studio/templates
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PAPAIA_STUDIO_TEMPLATES_DIR=/opt/papaia-studio/templates \
    PAPAIA_STUDIO_BUILDER_HOST=0.0.0.0 \
    PAPAIA_STUDIO_BUILDER_PORT=8090
USER 10001:10001
EXPOSE 8090
HEALTHCHECK --interval=10s --timeout=3s --retries=3 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8090/healthz', timeout=2)"]
ENTRYPOINT ["papaia-studio-builder-mcp"]
