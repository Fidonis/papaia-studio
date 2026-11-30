# Reverse proxy image for the standalone stack.
#
# The upstream image keeps its state directories root-owned, which forces the
# proxy to run as root. This thin layer hands them to an unprivileged user so
# the container runs as non-root with a read-only root filesystem and no
# capabilities (it listens on 8080/8443; the host maps 80/443 to them).
ARG CADDY_IMAGE=docker.io/library/caddy:2.10.2-alpine
# The tag is pinned in the ARG default above; hadolint cannot see through ARGs.
# hadolint ignore=DL3006
FROM ${CADDY_IMAGE}

# The upstream binary carries the cap_net_bind_service file capability, which
# cannot be honoured under cap_drop ALL + no-new-privileges (exec fails). The
# proxy only binds unprivileged ports, so a copy without the capability is used.
RUN install -m 0755 /usr/bin/caddy /usr/bin/caddy.nocap \
 && mv /usr/bin/caddy.nocap /usr/bin/caddy \
 && addgroup -S -g 10001 papaia-studio \
 && adduser -S -D -H -u 10001 -G papaia-studio papaia-studio \
 && mkdir -p /data/caddy /config/caddy \
 && chown -R 10001:10001 /data /config

COPY --chown=root:root Caddyfile /etc/caddy/Caddyfile

USER 10001:10001
ENV XDG_DATA_HOME=/data \
    XDG_CONFIG_HOME=/config
EXPOSE 8080 8443
HEALTHCHECK --interval=10s --timeout=3s --retries=6 \
  CMD ["wget", "-q", "-O", "/dev/null", "http://127.0.0.1:8081/healthz"]
