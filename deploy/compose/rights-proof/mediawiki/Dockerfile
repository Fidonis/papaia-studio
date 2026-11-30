# MediaWiki of the rights-proof overlay with Extension:OAuth, so the wiki MCP
# server can run as in production (WIKI_ATTRIBUTION=per_user_required: writes
# only as the person's own wiki account, never through the bot). Test harness
# only. Base image, Debian packages and extension are pinned (REL1_44 branch
# head of 2026-11-16).
FROM docker.io/library/composer:2.8.12@sha256:5248900ab8b5f7f880c2d62180e40960cd87f60149ec9a1abfd62ac72a02577c AS composer

FROM docker.io/library/mediawiki:1.44.6@sha256:6f0d98ed0de83befd57eafae0fd34f87513d36bf4b05dd78b029b964fa1b2b22

ARG EXTENSION_OAUTH_COMMIT=112500e63dfb212dd5441b5a1ca4de85dd7eb336

COPY --from=composer /usr/bin/composer /usr/local/bin/composer

SHELL ["/bin/bash", "-o", "pipefail", "-c"]

# Test image only (owner decision on STUDIO-049): even the newest 1.44 digest
# (1.44.6, Debian 13.6, checked 2026-11-25 on amd64 and arm64) ships Debian
# packages with HIGH and CRITICAL findings that have a fix, among them libzstd1
# 1.5.7+dfsg-1 (CVE-2026-124851) and zlib1g 1:1.3.dfsg+really1.3.1-1+b1
# (CVE-2026-85091). Every installed package is therefore upgraded to the state
# of one snapshot.debian.org timestamp: reproducible, signature checks on
# (Debian archive keyring), no new package (apt-get upgrade never installs
# or removes one). Check-Valid-Until is off only because the Release files of
# a past snapshot have expired; the signatures are still verified. Move the
# timestamp forward together with the base digest.
ARG DEBIAN_SNAPSHOT=20261125T000000Z
# hadolint ignore=DL3005,DL3008
RUN printf '%s' "${DEBIAN_SNAPSHOT}" | grep -Eqx '[0-9]{8}T[0-9]{6}Z' \
    && printf '%s\n' \
         'Types: deb' \
         "URIs: https://snapshot.debian.org/archive/debian/${DEBIAN_SNAPSHOT}" \
         'Suites: trixie trixie-updates' \
         'Components: main' \
         'Signed-By: /usr/share/keyrings/debian-archive-keyring.pgp' \
         'Check-Valid-Until: no' \
         '' \
         'Types: deb' \
         "URIs: https://snapshot.debian.org/archive/debian-security/${DEBIAN_SNAPSHOT}" \
         'Suites: trixie-security' \
         'Components: main' \
         'Signed-By: /usr/share/keyrings/debian-archive-keyring.pgp' \
         'Check-Valid-Until: no' \
         > /etc/apt/sources.list.d/debian.sources \
    && apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get upgrade -y --no-install-recommends \
         -o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold \
    && apt-get install -y --no-install-recommends git unzip \
    && git init -q extensions/OAuth \
    && git -C extensions/OAuth fetch -q --depth 1 \
         https://github.com/wikimedia/mediawiki-extensions-OAuth.git "$EXTENSION_OAUTH_COMMIT" \
    && git -C extensions/OAuth checkout -q FETCH_HEAD \
    && rm -rf extensions/OAuth/.git \
    && COMPOSER_ALLOW_SUPERUSER=1 composer install --working-dir=extensions/OAuth \
         --no-dev --no-interaction --no-progress \
    && rm /usr/local/bin/composer \
    && apt-get purge -y git unzip && apt-get autoremove -y \
    && rm -rf /var/lib/apt/lists/* /root/.composer

COPY oauth-settings.php CreateConsumer.php /rp/

# Apache runs as www-data (uid 33) on an unprivileged port; the data and
# OAuth volumes start out owned by it, so the init script needs no root.
RUN sed -ri 's/^Listen 80$/Listen 8080/' /etc/apache2/ports.conf \
    && sed -ri 's/<VirtualHost \*:80>/<VirtualHost *:8080>/' /etc/apache2/sites-available/000-default.conf \
    && mkdir -p /var/www/data /var/www/oauth \
    && chown -R www-data:www-data /var/www/data /var/www/oauth /var/run/apache2 /var/lock/apache2 /var/log/apache2

USER 33:33
EXPOSE 8080
