# syntax=docker/dockerfile:1
# papaia-studio-console: the shell (React static bundle) served by unprivileged nginx.
# Build context is the repository root:
#   docker build -f apps/console/Dockerfile -t papaia-studio-console .
# Run with a read-only root filesystem and a tmpfs on /tmp:
#   docker run --read-only --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges \
#     --user 10001:10001 -e PAPAIA_STUDIO_USERCONTENT_URL=https://apps.example.com \
#     -e PAPAIA_STUDIO_GATEWAY_UPSTREAM=papaia-studio-gateway:8080 papaia-studio-console

# Images are pinned by tag and digest in the ARGs below; hadolint cannot see through ARGs.
# hadolint global ignore=DL3006
ARG NODE_IMAGE=node:22.23.5-alpine3.23@sha256:6868d4695b947ee120bffaa463fecd68cde370d7bfec92955e7c8ac576b4f475
ARG NGINX_IMAGE=nginxinc/nginx-unprivileged:1.30.6-alpine@sha256:f5116ed4606f3eb015dd4a8e28cb9b351476dc0ad4bc6e9f93b19cec130cdf03

# The console is JavaScript and CSS, the same on every platform. The stage runs on
# the machine that builds, never under emulation: node crashes there now and then
# ("Illegal instruction"), and the build takes many times as long.
FROM --platform=$BUILDPLATFORM ${NODE_IMAGE} AS build
# The release build sets the commit time (scripts/release_images.py); installers read it.
ARG SOURCE_DATE_EPOCH
WORKDIR /src
ENV CI=true \
    npm_config_fund=false \
    npm_config_audit=false \
    npm_config_update_notifier=false
# Manifests first so that the dependency layer is cached across source changes.
COPY package.json package-lock.json ./
COPY packages/sdk/package.json packages/sdk/
COPY packages/blocks/package.json packages/blocks/
COPY apps/console/package.json apps/console/
COPY templates/package.json templates/
# The console depends on the kit's npm package as the vendored tarball
# (package-lock.json resolves it from vendor/papaia-kit/js), so it has to be
# in place before `npm ci`.
COPY vendor/papaia-kit/js vendor/papaia-kit/js
# The block runtime's build tools (rolldown) are dev dependencies of its workspace.
# npm skips an optional dependency it cannot fetch or unpack without failing,
# and the bundler (rolldown, lightningcss) loads its code for this platform from
# one (@rolldown/binding-linux-x64-musl on amd64). The check names a binding left
# out right here; npm ci starts from an empty node_modules, so one more attempt
# is a clean install, and a second miss fails the build.
COPY apps/console/scripts/native-bindings.mjs apps/console/scripts/
RUN for attempt in 1 2; do \
      npm ci --ignore-scripts --include-workspace-root \
        --workspace @papaia-studio/console \
        --workspace @papaia-studio/sdk \
        --workspace @papaia-studio/blocks \
        --workspace @papaia-studio/templates \
      && node apps/console/scripts/native-bindings.mjs && exit 0; \
      echo "npm ci attempt ${attempt}: a native binding is missing" >&2; \
    done; exit 1
COPY tsconfig.base.json ./
COPY packages/sdk packages/sdk
# The builder renders block apps with the block runtime and validates and
# derives their manifests with it (ADR-0058).
COPY packages/blocks packages/blocks
COPY apps/console apps/console
# The kit's stylesheet, fonts and symbols come from the vendored wheel (kit.lock).
COPY kit.lock ./
COPY vendor/papaia-kit vendor/papaia-kit
# The settings form validates against the manifest JSON Schema of the core package.
COPY packages/core/src/papaia_studio_core/schema packages/core/src/papaia_studio_core/schema
# Starter templates are bundled into the builder's template gallery (lazy chunks).
COPY templates templates
# `prebuild` builds the SDK and the block runtime and vendors them (with the
# vetted libraries) into the templates, so that apps created from a template
# are complete; then Vite bundles the console.
RUN npm run build --workspace @papaia-studio/console

FROM ${NGINX_IMAGE}
# The release build sets the commit time (scripts/release_images.py); installers read it.
ARG SOURCE_DATE_EPOCH
# Version metadata (docs/operations/release.md): the build refuses to run without
# VERSION and KIT_VERSION, so no image leaves without its labels.
ARG VERSION
ARG KIT_VERSION
ARG REVISION=unknown
LABEL org.opencontainers.image.title="papaia-studio-console" \
      org.opencontainers.image.description="papaia Studio console: shell, app runner, catalog, builder, reviews and administration" \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.vendor="Fidonis GmbH and contributors" \
      org.opencontainers.image.source="https://github.com/Fidonis/papaia-studio" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.revision="${REVISION}" \
      de.fidonis.papaia-kit.version="${KIT_VERSION}"
# The base image ships nginx 1.30.6 with critical findings fixed in 1.30.7 of its
# own package source, and modules plus curl the console never loads. Drop them and
# pin the fixed packages (image scan: no critical finding with a fix). Remove the
# pins when the base image carries these versions. The Alpine branch keeps only
# the newest revision of a package: when a pinned version leaves it, the build
# fails instead of installing another one; move the pin and pin the image again.
# OpenSSL is pinned as well: the base image's 3.5.9 carries a high finding fixed
# in 3.5.10 of the Alpine branch; so are busybox, busybox-binsh and ssl_client
# (1.37.0-r31 carries CVE-2026-140044, fixed in 1.37.0-r32). musl and musl-utils
# 1.2.6-r5 fix CVE-2026-107891, r3 only in part, and OVE-20261229-0001.
# The install log carries the time of the build and goes. The busybox upgrade
# adds the account klogd with the day of the build as its last password change
# in /etc/shadow; every such day later than SOURCE_DATE_EPOCH becomes the day of
# SOURCE_DATE_EPOCH, so one commit gives one image whatever day it is built.
USER 0
RUN { [ -n "${VERSION}" ] && [ -n "${KIT_VERSION}" ]; } || { echo "build arguments VERSION and KIT_VERSION are required" >&2; exit 1; } \
 && apk del --no-cache nginx-module-geoip nginx-module-image-filter nginx-module-njs nginx-module-xslt curl \
 && apk add --no-cache nginx=1.30.9-r0 brotli-libs=1.2.1-r0 musl=1.2.6-r5 musl-utils=1.2.6-r5 zlib=1.4-r0 libssl3=3.5.10-r0 libcrypto3=3.5.10-r0 \
    busybox=1.37.0-r35 busybox-binsh=1.37.0-r35 ssl_client=1.37.0-r35 \
 && rm -f /var/log/apk.log \
 && if [ -n "${SOURCE_DATE_EPOCH}" ]; then \
      day=$((SOURCE_DATE_EPOCH / 86400)); \
      awk -F: -v OFS=: -v day="${day}" "\$3 ~ /^[0-9]+\$/ && \$3 > day + 0 { \$3 = day } { print }" /etc/shadow > /tmp/shadow \
      && cat /tmp/shadow > /etc/shadow && rm -f /tmp/shadow; \
    fi
# The base image's own entrypoint scripts edit files under /etc/nginx; they are
# replaced by docker-entrypoint.sh, which writes only to /tmp.
COPY apps/console/nginx/nginx.conf /etc/nginx/nginx.conf
COPY apps/console/nginx/console.conf.template apps/console/nginx/security-headers.conf.template apps/console/nginx/routes.conf.template apps/console/nginx/proxy-headers.conf /etc/papaia-studio/
COPY --chmod=0755 apps/console/docker-entrypoint.sh /usr/local/bin/papaia-studio-console-entrypoint
COPY --chmod=0755 apps/console/usercontent-origin.sh /usr/local/bin/papaia-studio-usercontent-origin
# Static files only: every document of the console, the kit's files under /_kit/
# and the specimen come from the gateway, which renders the kit frame around the
# bundle named by the build's manifest (ADR-0084). index.html is the Vite dev
# server's entry and is not shipped.
COPY --from=build /src/apps/console/dist/favicon.svg /src/apps/console/dist/sw.js /src/apps/console/dist/manifest.webmanifest /src/apps/console/dist/offline.html /src/apps/console/dist/offline.css /src/apps/console/dist/apple-touch-icon.png /src/apps/console/dist/icon-192.png /src/apps/console/dist/icon-512.png /src/apps/console/dist/icon-maskable-512.png /usr/share/nginx/html/
COPY --from=build /src/apps/console/dist/assets/ /usr/share/nginx/html/assets/
COPY LICENSE THIRD_PARTY_LICENSES.md /usr/share/doc/papaia-studio/
ENV PAPAIA_STUDIO_DEFAULT_LOCALE=de
USER 10001:10001
EXPOSE 8080
STOPSIGNAL SIGQUIT
HEALTHCHECK --interval=10s --timeout=3s --retries=3 \
  CMD ["wget", "-q", "-O", "/dev/null", "http://127.0.0.1:8080/healthz"]
ENTRYPOINT ["/usr/local/bin/papaia-studio-console-entrypoint"]
