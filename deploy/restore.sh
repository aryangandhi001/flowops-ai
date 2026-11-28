#!/usr/bin/env bash
# Restore the FlowOps database from a backup in deploy/backups/ (run on the server, from the
# repository root):
#
#   deploy/restore.sh deploy/backups/flowops-20261122-023000.dump
#   deploy/restore.sh --from-offsite [latest|flowops-20261122-023000.dump]
#
# --from-offsite downloads and decrypts the copy from the off-site storage first (the offsite
# service, deploy/offsite.sh), into deploy/backups/offsite-<name>, then restores it as usual.
#
# Stops the API and worker (nothing writes during the restore), replaces the database with the
# dump, re-runs migrations (a no-op unless the dump is older than the code), starts everything
# and checks readiness. Everything written after the dump was taken is lost: take a fresh backup
# first if the current data matters (`deploy/backup-now.sh`).
set -euo pipefail
cd "$(dirname "$0")/.."
DC=(docker compose -f deploy/compose.yaml --env-file deploy/.env)
if [ "${1:-}" = "--from-offsite" ]; then
  # DAC_OVERRIDE: write the downloaded copy into deploy/backups whoever owns it (mode 0700).
  fetched=$("${DC[@]}" run --rm --no-deps --cap-add DAC_OVERRIDE -v "$PWD/deploy/backups:/restore" offsite \
    fetch "${2:-latest}" /restore | tail -n 1)
  file="deploy/backups/$(basename "$fetched")"
  echo "downloaded from off-site storage: $file"
else
  file="${1:?usage: deploy/restore.sh deploy/backups/flowops-YYYYMMDD-HHMMSS.dump | --from-offsite [latest|NAME]}"
fi
name="$(basename "$file")"
test -f "deploy/backups/$name" || { echo "not found in deploy/backups/: $name" >&2; exit 2; }

if [ "${FLOWOPS_RESTORE_YES:-}" != "1" ]; then
  read -r -p "Replace the live database with $name? Data written after it is lost. [type yes] " a
  [ "$a" = "yes" ] || { echo "cancelled"; exit 1; }
fi
"${DC[@]}" stop api worker
"${DC[@]}" exec -T backup /bin/sh /opt/flowops/backup.sh restore "/backups/$name"
"${DC[@]}" up -d --wait
echo "restored $name; the stack is up"
