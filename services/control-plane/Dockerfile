# syntax=docker/dockerfile:1
# papaia-studio-control-plane: registry, releases, reviews, qualification, inventory and trail.
# Build context is the repository root:
#   docker build -f services/control-plane/Dockerfile -t papaia-studio-control-plane .
# Run with a read-only root filesystem; git repositories and release bundles live
# on volumes (back them up together with the database):
#   docker run --read-only --cap-drop ALL --security-opt no-new-privileges \
#     -v cp-git:/var/lib/papaia-studio/git -v cp-bundles:/var/lib/papaia-studio/bundles \
#     --env-file control-plane.env papaia-studio-control-plane

# Images are pinned by tag and digest in the ARGs below; hadolint cannot see through ARGs.
# hadolint global ignore=DL3006
ARG PYTHON_IMAGE=python:3.12-slim-bookworm@sha256:935c3c5b12357a7e10caa9c1e6ca5692344d97cf229832ef584be2cec9fc03df
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.11.28@sha256:0f36cb9361a3346885ca3677e3767016687b5a170c1a6b88465ec14aefec90aa

FROM ${UV_IMAGE} AS uv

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
 && uv sync --locked --no-dev --no-editable --package papaia-studio-control-plane \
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
LABEL org.opencontainers.image.title="papaia-studio-control-plane" \
      org.opencontainers.image.description="papaia Studio control plane: registry, releases, reviews, inventory and governance trail" \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.vendor="Fidonis GmbH and contributors" \
      org.opencontainers.image.source="https://github.com/Fidonis/papaia-studio" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.revision="${REVISION}" \
      de.fidonis.papaia-kit.version="${KIT_VERSION}"
RUN { [ -n "${VERSION}" ] && [ -n "${KIT_VERSION}" ]; } || { echo "build arguments VERSION and KIT_VERSION are required" >&2; exit 1; } \
 && groupadd --system --gid 10001 papaia-studio \
 && useradd --system --uid 10001 --gid papaia-studio --no-create-home --shell /usr/sbin/nologin papaia-studio \
 && install -d -o 10001 -g 10001 -m 0700 /var/lib/papaia-studio/git /var/lib/papaia-studio/bundles \
      /var/lib/papaia-studio/erasure
COPY --from=build /opt/venv /opt/venv
COPY LICENSE THIRD_PARTY_LICENSES.md /usr/share/doc/papaia-studio/
# Vetted library copies for the upload fix "CDN script to vendored copy" (M5, S3);
# each file is verified against its SHA-384 before it is written into an app.
COPY templates/vendor-libs /usr/share/papaia-studio/vendor-libs
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PAPAIA_STUDIO_CP_GIT_ROOT=/var/lib/papaia-studio/git \
    PAPAIA_STUDIO_CP_BUNDLE_ROOT=/var/lib/papaia-studio/bundles \
    PAPAIA_STUDIO_CP_PORT=8080 \
    PAPAIA_STUDIO_CP_VENDOR_LIBS_DIR=/usr/share/papaia-studio/vendor-libs
VOLUME ["/var/lib/papaia-studio/git", "/var/lib/papaia-studio/bundles"]
USER 10001:10001
EXPOSE 8080
HEALTHCHECK --interval=10s --timeout=3s --retries=3 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=2)"]
ENTRYPOINT ["papaia-studio-control-plane"]
CMD ["serve"]
