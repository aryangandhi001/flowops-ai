#!/bin/sh
# FlowOps database backups. Runs inside the "backup" service of deploy/compose.yaml
# (pg_dump/pg_restore 16, PGHOST/PGUSER/PGPASSWORD/PGDATABASE set there).
#
#   backup.sh loop             daily at FLOWOPS_BACKUP_TIME (container TZ), keep KEEP_DAYS days
#   backup.sh now              one backup immediately; prints the file name
#   backup.sh restore FILE     replace the live database with FILE (stop api and worker first:
#                              deploy/restore.sh does all of it)
#   backup.sh verify FILE      restore FILE into a scratch database and check it, live data untouched
#
# Dumps are custom-format (pg_dump -Fc: compressed, restorable table by table) and readable by
# root only: they hold business records and password hashes. Copy them off the server too
# (RUNBOOK.md "Backups"): a backup on the same disk does not survive losing the disk.
set -eu
umask 077
DIR=/backups
KEEP_DAYS="${FLOWOPS_BACKUP_KEEP_DAYS:-14}"

log() { echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) backup: $*"; }

# Tell FlowOps how the backup went (Phase 12, P7). This container has no internet: the worker
# reads the row, alerts the admins and pings the backup monitor. Never fails the backup itself.
record() {   # record ok FILE | record error MESSAGE
    free=$(df -Pk "$DIR" | awk 'NR==2 {print $4}'); total=$(df -Pk "$DIR" | awk 'NR==2 {print $2}')
    if [ "$1" = ok ]; then
        set_ok="last_ok_at = now(), detail = (h.detail - 'error') ||"
        detail="{\"file\": \"$(basename "$2")\", \"free_kb\": ${free:-0}, \"total_kb\": ${total:-0}}"
    else
        set_ok="last_error_at = now(), detail = h.detail ||"
        msg=$(printf '%s' "$2" | tr -d "\"'\\\\" | cut -c1-300)
        detail="{\"error\": \"$msg\", \"free_kb\": ${free:-0}, \"total_kb\": ${total:-0}}"
    fi
    psql -q -v ON_ERROR_STOP=1 "$PGDATABASE" -c "INSERT INTO system_heartbeats AS h \
        (component, last_ok_at, last_error_at, detail, updated_at) VALUES ('backup', \
        CASE WHEN '$1' = 'ok' THEN now() END, CASE WHEN '$1' = 'ok' THEN NULL ELSE now() END, \
        '$detail'::jsonb, now()) ON CONFLICT (component) DO UPDATE SET $set_ok \
        EXCLUDED.detail, updated_at = now()" \
        || log "could not record the result in the database (older schema?)"
}

# Data retention (Phase 13, P10; DPDP): after each good backup, clear old free text as the owner
# (flowops_apply_retention, migration 0009). A failure is logged and recorded, never fatal.
retention() {
  text_days="${FLOWOPS_RETENTION_TEXT_DAYS:-365}"; email_days="${FLOWOPS_RETENTION_EMAIL_DAYS:-90}"
  if result=$(psql -tA -v ON_ERROR_STOP=1 "$PGDATABASE" \
       -c "SELECT flowops_apply_retention($text_days, $email_days)" 2>&1); then
    log "retention: $result"
    psql -q "$PGDATABASE" -c "INSERT INTO system_heartbeats AS h (component, last_ok_at, \
        detail, updated_at) VALUES ('retention', now(), '$result'::jsonb, now()) \
        ON CONFLICT (component) DO UPDATE SET last_ok_at = now(), detail = EXCLUDED.detail, \
        updated_at = now()" || log "could not record the retention result"
  else
    log "retention FAILED: $result"
    psql -q "$PGDATABASE" -c "INSERT INTO system_heartbeats AS h (component, last_error_at, \
        updated_at) VALUES ('retention', now(), now()) ON CONFLICT (component) DO UPDATE \
        SET last_error_at = now(), updated_at = now()" || true
  fi
}

backup_now() {
    # Called as `backup_now || ...`, where sh ignores `set -e`: every step that matters returns
    # on failure explicitly, so a failed dump is never renamed or recorded as good.
    stamp=$(date -u +%Y%m%d-%H%M%S)
    tmp="$DIR/.flowops-$stamp.dump.partial"
    out="$DIR/flowops-$stamp.dump"
    pg_dump --format=custom --compress=6 --file="$tmp" "$PGDATABASE" || { rm -f "$tmp"; return 1; }
    pg_restore --list "$tmp" > /dev/null || { rm -f "$tmp"; return 1; }   # readable end to end
    mv "$tmp" "$out" || return 1                  # only complete dumps get the final name
    log "wrote $out ($(du -h "$out" | cut -f1))"
    record ok "$out"
    retention
    # Housekeeping as the owner role (the app role has no DELETE anywhere).
    psql -q -v ON_ERROR_STOP=1 -c \
        "DELETE FROM rate_limit_buckets WHERE window_start < now() - interval '1 day'" "$PGDATABASE"
    find "$DIR" -name 'flowops-*.dump' -mtime +"$KEEP_DAYS" -print -delete | while read -r f; do
        log "removed old $f"; done
    echo "$out"
}

restore_into() {   # restore_into DATABASE FILE
    db="$1"; file="$2"
    test -f "$file" || { log "no such file: $file"; exit 2; }
    pg_restore --list "$file" > /dev/null
    psql -q -v ON_ERROR_STOP=1 -d postgres -c "DROP DATABASE IF EXISTS \"$db\" WITH (FORCE)"
    psql -q -v ON_ERROR_STOP=1 -d postgres -c "CREATE DATABASE \"$db\" OWNER flowops"
    pg_restore --exit-on-error --dbname="$db" "$file"
    log "restored $file into $db"
}

check_db() {       # basic sanity: migrated, has the system principal and policies
    db="$1"
    rev=$(psql -tA -d "$db" -c "SELECT version_num FROM alembic_version")
    users=$(psql -tA -d "$db" -c "SELECT count(*) FROM users")
    policies=$(psql -tA -d "$db" -c "SELECT count(*) FROM business_policies WHERE is_active")
    log "$db: schema $rev, $users users, $policies active policies"
    test -n "$rev" && test "$users" -ge 1 && test "$policies" -ge 1
}

case "${1:-}" in
    loop)
        at="${FLOWOPS_BACKUP_TIME:-02:30}"
        log "daily backups at $at ($(date +%Z)), keeping $KEEP_DAYS days in $DIR"
        while true; do
            now=$(date +%s)
            next=$(date -d "today $at" +%s 2>/dev/null || date -d "$at" +%s)
            [ "$next" -le "$now" ] && next=$((next + 86400))
            sleep $((next - now))
            backup_now || { log "FAILED (will retry tomorrow; check the logs)"
                            record error "the nightly backup failed; see the backup service logs"; }
        done ;;
    now) backup_now || { record error "a manual backup failed; see the backup service logs"
                         exit 1; } ;;
    restore) restore_into "$PGDATABASE" "${2:?usage: backup.sh restore FILE}"; check_db "$PGDATABASE" ;;
    verify)
        restore_into flowops_restore_check "${2:?usage: backup.sh verify FILE}"
        check_db flowops_restore_check
        psql -q -d postgres -c "DROP DATABASE flowops_restore_check WITH (FORCE)"
        log "verify OK: ${2}" ;;
    *) echo "usage: backup.sh loop|now|restore FILE|verify FILE" >&2; exit 2 ;;
esac
