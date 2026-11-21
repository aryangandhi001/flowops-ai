#!/usr/bin/env bash
# Take a backup immediately (before an upgrade or a restore). Prints the file name.
set -euo pipefail
cd "$(dirname "$0")/.."
docker compose -f deploy/compose.yaml --env-file deploy/.env exec -T backup \
  /bin/sh /opt/flowops/backup.sh now | tail -1 | sed 's#^/backups/#deploy/backups/#'
