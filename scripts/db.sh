#!/usr/bin/env bash
# Local PostgreSQL lifecycle for development (user-space server, no root needed).
#   scripts/db.sh init     create the cluster in $PGDATA, roles, and the dev + test databases
#   scripts/db.sh roles    (re)create cluster roles idempotently (safe to re-run)
#   scripts/db.sh start    start the server (logs to $PGDATA/server.log)
#   scripts/db.sh stop     stop the server
#   scripts/db.sh status   show server status
#   scripts/db.sh psql     open psql on the dev database as the owner
#
# Roles (cluster-level, so they are provisioned here and not in Alembic migrations):
#   $FLOWOPS_DB_OWNER_USER  bootstrap superuser; owns databases; runs migrations
#   flowops_app_role        NOLOGIN group role; migrations GRANT table privileges to it
#   $FLOWOPS_DB_APP_USER    LOGIN role used by the application; member of flowops_app_role
# Authentication: Unix-socket connections are trusted (developer convenience). TCP connections,
# which the application uses, require passwords from .env (scram-sha-256).
set -euo pipefail

source "$(dirname "${BASH_SOURCE[0]}")/env.sh"
ENV_FILE="$FLOWOPS_REPO/.env"

read_env() {  # read_env KEY -> value from .env (empty if absent)
  grep -E "^$1=" "$ENV_FILE" 2>/dev/null | head -1 | cut -d= -f2- || true
}

require_secret() {  # require_secret KEY -> prints value or exits
  local v; v="$(read_env "$1")"
  if [[ -z "$v" || "$v" == change-me* ]]; then
    echo "Set $1 in $ENV_FILE (copy .env.example first)" >&2; exit 1
  fi
  printf '%s' "$v"
}

OWNER="$(read_env FLOWOPS_DB_OWNER_USER)"; OWNER="${OWNER:-flowops}"
APP="$(read_env FLOWOPS_DB_APP_USER)";     APP="${APP:-flowops_app}"
SOCK_PSQL=(psql -h "$PGDATA" -U "$OWNER" -v ON_ERROR_STOP=1 -q)

check_socket_path() {  # Unix sockets are limited to 107 bytes; PostgreSQL puts its socket in $PGDATA
  local sock="$PGDATA/.s.PGSQL.$PGPORT"
  if (( ${#sock} > 107 )); then
    echo "PGDATA path too long for PostgreSQL's Unix socket (${#sock} > 107 bytes): $PGDATA" >&2
    echo "Set a shorter PGDATA before sourcing scripts/env.sh, e.g. export PGDATA=\$HOME/flowops-pgdata" >&2
    exit 1
  fi
}

cmd_init() {
  check_socket_path
  if [[ -f "$PGDATA/PG_VERSION" ]]; then
    echo "Cluster already exists in $PGDATA"; cmd_start; cmd_roles; return 0
  fi
  local owner_pw; owner_pw="$(require_secret FLOWOPS_DB_OWNER_PASSWORD)"
  local pwfile; pwfile="$(mktemp)"; trap 'rm -f "$pwfile"' RETURN
  printf '%s\n' "$owner_pw" > "$pwfile"
  initdb -D "$PGDATA" -U "$OWNER" --pwfile="$pwfile" \
         --auth-local=trust --auth-host=scram-sha-256 \
         --encoding=UTF8 --locale=C.UTF-8 >/dev/null
  cat >> "$PGDATA/postgresql.conf" <<CONF

# --- FlowOps AI local development settings ---
port = $PGPORT
listen_addresses = 'localhost'
unix_socket_directories = '$PGDATA'
shared_buffers = 128MB
log_min_duration_statement = 500   # log queries slower than 500 ms
CONF
  cmd_start
  cmd_roles
  echo "Initialised cluster in $PGDATA"
}

cmd_roles() {
  local app_pw; app_pw="$(require_secret FLOWOPS_DB_APP_PASSWORD)"
  local test_db; test_db="$(read_env FLOWOPS_DB_TEST_NAME)"; test_db="${test_db:-flowops_test}"
  local dev_db;  dev_db="$(read_env FLOWOPS_DB_NAME)";       dev_db="${dev_db:-flowops}"
  # The password is passed as a psql variable (:'app_pw'), so it is quoted safely and never
  # appears in the process list or the server log.
  "${SOCK_PSQL[@]}" -d postgres -v app_pw="$app_pw" -v app="$APP" <<'SQL'
SELECT format('CREATE ROLE flowops_app_role NOLOGIN')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'flowops_app_role') \gexec
SELECT format('CREATE ROLE %I LOGIN', :'app')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'app') \gexec
SELECT format('ALTER ROLE %I WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD %L', :'app', :'app_pw') \gexec
SELECT format('GRANT flowops_app_role TO %I', :'app') \gexec
SQL
  for db in "$dev_db" "$test_db"; do
    if ! "${SOCK_PSQL[@]}" -d postgres -Atc "SELECT 1 FROM pg_database WHERE datname='$db'" | grep -q 1; then
      "${SOCK_PSQL[@]}" -d postgres -c "CREATE DATABASE $db OWNER $OWNER"
    fi
  done
  echo "Roles ready: owner=$OWNER, app=$APP (member of flowops_app_role); databases: $dev_db, $test_db"
}

cmd_start() {
  check_socket_path
  if pg_ctl -D "$PGDATA" status >/dev/null 2>&1; then echo "PostgreSQL already running"; return 0; fi
  pg_ctl -D "$PGDATA" -l "$PGDATA/server.log" -w start >/dev/null
  echo "PostgreSQL running on localhost:$PGPORT"
}

cmd_stop()   { pg_ctl -D "$PGDATA" -m fast stop; }
cmd_status() { pg_ctl -D "$PGDATA" status; }
cmd_psql()   { exec psql -h "$PGDATA" -U "$OWNER" -d "$(read_env FLOWOPS_DB_NAME || echo flowops)"; }

case "${1:-}" in
  init|roles|start|stop|status|psql) "cmd_$1" ;;
  *) sed -n '2,10p' "$0"; exit 2 ;;
esac
