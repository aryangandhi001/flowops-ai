#!/bin/sh
# Create the restricted application role and the test database (ADR-0014: two roles).
# Production (deploy/compose.yaml) sets FLOWOPS_DB_TEST_NAME to an empty string: no test database.
# Runs as the Postgres image's init script (docker compose) and as a CI step, so both set up the
# database exactly like scripts/db.sh does locally. The owner is POSTGRES_USER (the cluster's
# bootstrap superuser, as `initdb -U flowops` makes it locally); the app role can SELECT/INSERT/
# UPDATE through flowops_app_role and nothing more (migrations grant the table privileges).
set -eu
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres \
  -v app="${FLOWOPS_DB_APP_USER:-flowops_app}" -v app_pw="${FLOWOPS_DB_APP_PASSWORD:?FLOWOPS_DB_APP_PASSWORD is required}" \
  -v test_db="${FLOWOPS_DB_TEST_NAME-flowops_test}" -v owner="$POSTGRES_USER" <<'SQL'
SELECT 'CREATE ROLE flowops_app_role NOLOGIN'
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'flowops_app_role') \gexec
SELECT format('CREATE ROLE %I LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD %L', :'app', :'app_pw')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'app') \gexec
SELECT format('GRANT flowops_app_role TO %I', :'app') \gexec
SELECT format('CREATE DATABASE %I OWNER %I', :'test_db', :'owner')
WHERE :'test_db' <> '' AND NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = :'test_db') \gexec
SQL
echo "flowops: app role and test database ready"
