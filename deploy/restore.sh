#!/usr/bin/env bash
# Restore the FlowOps database from a backup in deploy/backups/ (run on the server, from the
# repository root):
#
#   deploy/restore.sh deploy/backups/flowops-20261122-023000.dump
#
# Stops the API and worker (nothing writes during the restore), replaces the database with the
# dump, re-runs migrations (a no-op unless the dump is older than the code), starts everything
# and checks readiness. Everything written after the dump was taken is lost: take a fresh backup
# first if the current data matters (`deploy/backup-now.sh`).
set -euo pipefail
cd "$(dirname "$0")/.."
file="${1:?usage: deploy/restore.sh deploy/backups/flowops-YYYYMMDD-HHMMSS.dump}"
name="$(basename "$file")"
test -f "deploy/backups/$name" || { echo "not found in deploy/backups/: $name" >&2; exit 2; }
DC=(docker compose -f deploy/compose.yaml --env-file deploy/.env)

if [ "${FLOWOPS_RESTORE_YES:-}" != "1" ]; then
  read -r -p "Replace the live database with $name? Data written after it is lost. [type yes] " a
  [ "$a" = "yes" ] || { echo "cancelled"; exit 1; }
fi
"${DC[@]}" stop api worker
"${DC[@]}" exec -T backup /bin/sh /opt/flowops/backup.sh restore "/backups/$name"
"${DC[@]}" up -d --wait
echo "restored $name; the stack is up"
