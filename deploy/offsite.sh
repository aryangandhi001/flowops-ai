#!/bin/sh
# Encrypted off-site copies of the nightly backups (Phase 13, gap P13). Runs in the "offsite"
# service of deploy/compose.yaml: rclone plus the PostgreSQL client, /backups mounted read-only.
#
#   offsite.sh loop                 watch /backups; copy each new finished dump off-site, check
#                                   it, remove copies older than FLOWOPS_OFFSITE_KEEP_DAYS
#   offsite.sh now                  copy what is missing right away (CI; after backup-now)
#   offsite.sh list                 the copies stored off-site
#   offsite.sh fetch NAME|latest DIR  download and decrypt one copy into DIR (deploy/restore.sh)
#
# Storage is any S3-compatible service (AWS S3, Backblaze B2, Cloudflare R2, Wasabi, MinIO...).
# rclone's crypt layer encrypts every file on this server before upload with
# FLOWOPS_OFFSITE_PASSPHRASE, so the provider only ever stores ciphertext. Without the passphrase
# the copies cannot be read: keep it somewhere other than this server (RUNBOOK "Off-site copies").
# Each result is recorded in system_heartbeats ('offsite'); the worker alerts on a late or failed
# copy. Nothing is written to this server's disk except a downloaded copy during a restore.
set -eu
umask 077                 # a downloaded dump holds business records and password hashes
DIR=/backups
KEEP_DAYS="${FLOWOPS_OFFSITE_KEEP_DAYS:-30}"
INTERVAL="${FLOWOPS_OFFSITE_INTERVAL_SECONDS:-300}"

log() { echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) offsite: $*"; }

configured() { [ -n "${FLOWOPS_OFFSITE_REMOTE:-}" ]; }

configure() {
  : "${FLOWOPS_OFFSITE_S3_ACCESS_KEY_ID:?set FLOWOPS_OFFSITE_S3_ACCESS_KEY_ID in deploy/.env}"
  : "${FLOWOPS_OFFSITE_S3_SECRET_ACCESS_KEY:?set FLOWOPS_OFFSITE_S3_SECRET_ACCESS_KEY in deploy/.env}"
  : "${FLOWOPS_OFFSITE_PASSPHRASE:?set FLOWOPS_OFFSITE_PASSPHRASE in deploy/.env}"
  # rclone reads remotes from RCLONE_CONFIG_<NAME>_<OPTION>: no config file on disk.
  export RCLONE_CONFIG_STORE_TYPE=s3
  export RCLONE_CONFIG_STORE_PROVIDER="${FLOWOPS_OFFSITE_S3_PROVIDER:-Other}"
  export RCLONE_CONFIG_STORE_ACCESS_KEY_ID="$FLOWOPS_OFFSITE_S3_ACCESS_KEY_ID"
  export RCLONE_CONFIG_STORE_SECRET_ACCESS_KEY="$FLOWOPS_OFFSITE_S3_SECRET_ACCESS_KEY"
  if [ -n "${FLOWOPS_OFFSITE_S3_ENDPOINT:-}" ]; then
    export RCLONE_CONFIG_STORE_ENDPOINT="$FLOWOPS_OFFSITE_S3_ENDPOINT"
  fi
  if [ -n "${FLOWOPS_OFFSITE_S3_REGION:-}" ]; then
    export RCLONE_CONFIG_STORE_REGION="$FLOWOPS_OFFSITE_S3_REGION"
  fi
  export RCLONE_CONFIG_OFFSITE_TYPE=crypt
  export RCLONE_CONFIG_OFFSITE_REMOTE="store:$FLOWOPS_OFFSITE_REMOTE"
  export RCLONE_CONFIG_OFFSITE_FILENAME_ENCRYPTION=off    # names are only timestamps
  export RCLONE_CONFIG_OFFSITE_DIRECTORY_NAME_ENCRYPTION=false
  RCLONE_CONFIG_OFFSITE_PASSWORD="$(rclone obscure "$FLOWOPS_OFFSITE_PASSPHRASE")"
  export RCLONE_CONFIG_OFFSITE_PASSWORD
}

record() {   # record ok FILE | record error MESSAGE  (never fails the caller)
  if [ "$1" = ok ]; then
    bytes=$(stat -c %s "$2" 2>/dev/null || echo 0)
    set_ok="last_ok_at = now(), detail = (h.detail - 'error') ||"
    detail="{\"file\": \"$(basename "$2")\", \"bytes\": ${bytes:-0}}"
  else
    set_ok="last_error_at = now(), detail = h.detail ||"
    msg=$(printf '%s' "$2" | tr -d "\"'\\\\" | cut -c1-300)
    detail="{\"error\": \"$msg\"}"
  fi
  psql -q -v ON_ERROR_STOP=1 "$PGDATABASE" -c "INSERT INTO system_heartbeats AS h \
      (component, last_ok_at, last_error_at, detail, updated_at) VALUES ('offsite', \
      CASE WHEN '$1' = 'ok' THEN now() END, CASE WHEN '$1' = 'ok' THEN NULL ELSE now() END, \
      '$detail'::jsonb, now()) ON CONFLICT (component) DO UPDATE SET $set_ok \
      EXCLUDED.detail, updated_at = now()" \
      || log "could not record the result in the database"
}

newest() { ls -1t "$DIR"/flowops-*.dump 2>/dev/null | head -n 1 || true; }

upload() {   # copy every recent finished dump that is not off-site yet; check the newest
  latest=$(newest)
  if [ -z "$latest" ]; then
    log "no finished backup yet"
    return 0
  fi
  name=$(basename "$latest")
  if rclone copy "$DIR" offsite: --include 'flowops-*.dump' --max-age "${KEEP_DAYS}d" \
       --retries 3 --low-level-retries 10 -q \
     && rclone cryptcheck "$DIR" offsite: --include "$name" --one-way -q; then
    rclone delete offsite: --include 'flowops-*.dump' --min-age "${KEEP_DAYS}d" -q \
      || log "could not remove copies older than $KEEP_DAYS days (will retry)"
    record ok "$latest"
    log "copied and checked $name"
    return 0
  fi
  record error "copying $name off-site failed; see the offsite service logs"
  log "FAILED to copy $name (will retry)"
  return 1
}

case "${1:-}" in
  loop)
    if ! configured; then
      log "off-site copies are not configured (FLOWOPS_OFFSITE_REMOTE); idle"
      while true; do sleep 3600; done
    fi
    configure
    last=""
    while true; do
      current=$(newest)
      if [ -n "$current" ] && [ "$current" != "$last" ]; then
        upload && last="$current" || true
      fi
      sleep "$INTERVAL"
    done ;;
  now)
    configured || { log "not configured (FLOWOPS_OFFSITE_REMOTE)"; exit 2; }
    configure
    upload ;;
  list)
    configure
    rclone lsl offsite: --include 'flowops-*.dump' ;;
  fetch)
    want="${2:?usage: offsite.sh fetch NAME|latest DIR}"
    dest="${3:?usage: offsite.sh fetch NAME|latest DIR}"
    configure
    if [ "$want" = latest ]; then
      want=$(rclone lsf offsite: --include 'flowops-*.dump' | sort | tail -n 1)
      [ -n "$want" ] || { log "no off-site copies found"; exit 2; }
    fi
    out="$dest/offsite-$want"
    rclone copyto "offsite:$want" "$out" -q
    log "downloaded and decrypted $want"
    echo "$out" ;;
  *)
    echo "usage: offsite.sh loop|now|list|fetch NAME|latest DIR" >&2
    exit 2 ;;
esac
