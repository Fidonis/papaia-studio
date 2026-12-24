#!/bin/sh
# Stands in for gosu, which the official entrypoint calls only when it was
# started as root. The papaia Studio image runs as user 70:70 (postgres in the
# Alpine image) and holds no program that changes the user.
cat >&2 <<'TEXT'
papaia-studio-postgres: refusing to start as root.
This image runs PostgreSQL as user 70:70. Remove the user setting of the
container or set it to 70:70 (Compose: user: "70:70"); the data directory must
belong to that user (chown -R 70:70 <directory>).
TEXT
exit 1
