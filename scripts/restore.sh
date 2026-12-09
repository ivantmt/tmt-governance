#!/bin/sh
# Restore a database dump made by backup.sh:
#   sh restore.sh /volume1/backups/tmt-governance/db-YYYYMMDD-HHMMSS.dump
# The app is stopped during the restore. Rehearse this on a copy at least once a quarter.
set -eu
DUMP="$1"
APP_DIR="${APP_DIR:-/volume1/docker/tmt-governance/app}"
. "$APP_DIR/.env"
docker stop tmt-governance-web
docker exec -i tmt-governance-db pg_restore -U "${POSTGRES_USER:-governance}" -d "${POSTGRES_DB:-governance}" \
  --clean --if-exists --no-owner < "$DUMP"
docker start tmt-governance-web
echo "Restored $DUMP"
