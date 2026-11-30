#!/bin/bash
# Installs a throw-away MediaWiki (sqlite) for the rights-proof overlay on
# first start, creates the bot password the wiki MCP server reads with, the
# OAuth 2.0 consumer it links people's own wiki accounts through (writes run
# only as the person, WIKI_ATTRIBUTION=per_user_required) and the two
# synthetic pages, then runs Apache (as www-data on port 8080). Test harness
# only.
set -euo pipefail

data=/var/www/data
settings="${data}/LocalSettings.php"
cd /var/www/html

if [[ ! -f "$settings" ]]; then
  php maintenance/run.php install \
    --dbtype sqlite --dbpath "$data" --dbname rp_wiki \
    --server http://rp-mediawiki:8080 --scriptpath "" \
    --lang en --pass "$RP_WIKI_ADMIN_PASSWORD" --confpath "$data" \
    "Rights proof wiki" Admin
  # shellcheck disable=SC2016 # a literal PHP variable
  printf '\n$wgEnableBotPasswords = true;\n' >> "$settings"
  ln -sf "$settings" LocalSettings.php
  php maintenance/run.php createBotPassword \
    --appid rp --grants basic,highvolume,editpage Admin "$RP_WIKI_BOT_PASSWORD"
  echo "Synthetic finance page RP-A (rights proof)." |
    php maintenance/run.php edit --user Admin --summary seed "Finance/RP-A"
  echo "Synthetic sales page RP-B (rights proof)." |
    php maintenance/run.php edit --user Admin --summary seed "Sales/RP-B"
  # Extension:OAuth (built into the image) and the server's consumer.
  printf "\nrequire '/rp/oauth-settings.php';\n" >> "$settings"
  openssl genrsa -out "$data/oauth2.key" 2048 2>/dev/null
  openssl rsa -in "$data/oauth2.key" -pubout -out "$data/oauth2.pub" 2>/dev/null
  php maintenance/run.php update --quick >/dev/null
  MW_INSTALL_PATH=/var/www/html php /rp/CreateConsumer.php \
    --callback "${RP_WIKI_MCP_CALLBACK}" --output /var/www/oauth/consumer.json
  chmod 0644 /var/www/oauth/consumer.json
fi
# Runs as www-data (the image's USER): the link is owned by the user Apache
# runs as, which the kernel's protected_symlinks requires in the sticky,
# world-writable /var/www/html of the php image.
ln -sf "$settings" LocalSettings.php
exec apache2-foreground
