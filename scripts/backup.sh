#!/bin/sh
# Nightly backup: database dump + uploaded documents.
# Schedule in DSM: Control Panel > Task Scheduler > Create > Scheduled Task > User-defined script,
# user root, daily, command:  sh /volume1/docker/tmt-governance/app/scripts/backup.sh
# Then add BACKUP_DIR to a Hyper Backup task that copies it OFF the NAS.
set -eu

APP_DIR="${APP_DIR:-/volume1/docker/tmt-governance/app}"
BACKUP_DIR="${BACKUP_DIR:-/volume1/backups/tmt-governance}"
KEEP_DAYS="${KEEP_DAYS:-30}"
STAMP="$(date +%Y%m%d-%H%M%S)"

. "$APP_DIR/.env"
mkdir -p "$BACKUP_DIR"
umask 077

docker exec tmt-governance-db pg_dump -U "${POSTGRES_USER:-governance}" -d "${POSTGRES_DB:-governance}" -Fc \
  > "$BACKUP_DIR/db-$STAMP.dump"
tar -czf "$BACKUP_DIR/media-$STAMP.tar.gz" -C "$DATA_DIR" media

# Fail loudly if the dump is empty.
[ -s "$BACKUP_DIR/db-$STAMP.dump" ] || { echo "Database dump is empty" >&2; exit 1; }

# Prune backups older than KEEP_DAYS (only files this script created).
find "$BACKUP_DIR" -maxdepth 1 -type f -name 'db-*.dump' -mtime +"$KEEP_DAYS" -delete
find "$BACKUP_DIR" -maxdepth 1 -type f -name 'media-*.tar.gz' -mtime +"$KEEP_DAYS" -delete
echo "Backup written: $BACKUP_DIR/db-$STAMP.dump"
