# syntax=docker/dockerfile:1
# papaia-studio-postgres: the official PostgreSQL 16 image without its Go helper gosu.
# Build context is the repository root:
#   docker build -f services/postgres/Dockerfile -t papaia-studio-postgres .
# Run with a read-only root filesystem, as Compose and the add-on do:
#   docker run --read-only --tmpfs /tmp --tmpfs /var/run/postgresql:mode=1777 --cap-drop ALL \
#     --security-opt no-new-privileges -e POSTGRES_PASSWORD=... \
#     -v data:/var/lib/postgresql/data papaia-studio-postgres
# Server, entrypoint, /docker-entrypoint-initdb.d, PGDATA and every variable are the
# ones of the official image (ADR-0101).

# Images are pinned by tag and digest in the ARG below; hadolint cannot see through ARGs.
# hadolint global ignore=DL3006
# The sort order of text comes from the C library (musl) and from ICU of this base. Indexes
# of existing databases rely on it: before a move to another digest, compare both and the
# steps in docs/operations/release.md, section "The PostgreSQL image".
ARG POSTGRES_IMAGE=postgres:16.16-alpine@sha256:e7642ac3e515e24afb33f63eb6a21f3326e4c0ae6110129f5ef206ee48502c93

FROM ${POSTGRES_IMAGE}
# The release build sets the commit time (scripts/release_images.py); installers read it.
ARG SOURCE_DATE_EPOCH
# Version metadata (docs/operations/release.md): the build refuses to run without
# VERSION and KIT_VERSION, so no image leaves without its labels.
ARG VERSION
ARG KIT_VERSION
ARG REVISION=unknown
LABEL org.opencontainers.image.title="papaia-studio-postgres" \
      org.opencontainers.image.description="PostgreSQL 16 for papaia Studio: the official Alpine image without gosu" \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.vendor="Fidonis GmbH and contributors" \
      org.opencontainers.image.source="https://github.com/Fidonis/papaia-studio" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.revision="${REVISION}" \
      de.fidonis.papaia-kit.version="${KIT_VERSION}"
# gosu (and su-exec, a link to it) is a Go program built with go1.24.6, whose standard
# library carries the findings. The entrypoint uses it only when it starts as root; this
# image never does, and start-as-root.sh takes its place with a clear refusal.
# CVE-2026-124747 (HIGH): the base ships busybox, busybox-binsh and ssl_client 1.38.0-r9,
# fixed in 1.38.0-r12, and CVE-2026-155441 (not rated yet) in krb5-libs 1.22.4-r0 is fixed in
# 1.22.5-r0; no digest of the tag carries the fixes yet. Exactly these four packages are
# upgraded; the step goes away with the next base re-pin that includes them. The Alpine
# branch keeps only the newest revision of a package: when a pinned version leaves it, the
# build fails instead of installing another one; move the pin and pin the image again.
# The install log carries the time of the build and goes. An account the upgrade adds gets
# the day of the build as its last password change in /etc/shadow; every such day later than
# SOURCE_DATE_EPOCH becomes the day of SOURCE_DATE_EPOCH, so one commit gives one image.
RUN { [ -n "${VERSION}" ] && [ -n "${KIT_VERSION}" ]; } || { echo "build arguments VERSION and KIT_VERSION are required" >&2; exit 1; } \
 && rm -f /usr/local/bin/gosu /usr/local/bin/su-exec \
 && apk add --no-cache busybox=1.38.0-r13 busybox-binsh=1.38.0-r13 ssl_client=1.38.0-r13 krb5-libs=1.22.5-r0 \
 && rm -f /var/log/apk.log \
 && if [ -n "${SOURCE_DATE_EPOCH}" ]; then \
      day=$((SOURCE_DATE_EPOCH / 86400)); \
      awk -F: -v OFS=: -v day="${day}" "\$3 ~ /^[0-9]+\$/ && \$3 > day + 0 { \$3 = day } { print }" /etc/shadow > /tmp/shadow \
      && cat /tmp/shadow > /etc/shadow && rm -f /tmp/shadow; \
    fi
COPY --chmod=0755 services/postgres/start-as-root.sh /usr/local/bin/gosu
COPY LICENSE THIRD_PARTY_LICENSES.md /usr/share/doc/papaia-studio/
USER 70:70
