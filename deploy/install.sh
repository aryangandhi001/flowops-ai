#!/usr/bin/env bash
# First-time install of FlowOps on one Linux server with Docker. Run from the repository root:
#
#   ./deploy/install.sh
#
# 1. checks Docker and the compose plugin;
# 2. writes deploy/.env (asks the domain and an email; generates every secret) unless it exists;
# 3. builds and starts the stack, waiting until every service is healthy;
# 4. creates the first administrator (asks email, name and password) if none exists.
# Re-running it is safe: existing settings, data and accounts are kept.
#
# Non-interactive (CI, automation): set FLOWOPS_DOMAIN, FLOWOPS_ACME_EMAIL, FLOWOPS_ADMIN_EMAIL,
# FLOWOPS_ADMIN_NAME and FLOWOPS_ADMIN_PASSWORD in the environment.
set -euo pipefail
cd "$(dirname "$0")/.."
ENV_FILE=deploy/.env
DC=(docker compose -f deploy/compose.yaml --env-file "$ENV_FILE")

command -v docker > /dev/null || { echo "Docker is not installed: https://docs.docker.com/engine/install/" >&2; exit 1; }
docker compose version > /dev/null 2>&1 || { echo "the Docker compose plugin is missing" >&2; exit 1; }
command -v openssl > /dev/null || { echo "openssl is needed to generate secrets" >&2; exit 1; }

secret() { openssl rand -base64 48 | tr -d '\n/+=' | cut -c1-48; }

if [ ! -f "$ENV_FILE" ]; then
  domain="${FLOWOPS_DOMAIN:-}"
  email="${FLOWOPS_ACME_EMAIL:-}"
  [ -n "$domain" ] || read -r -p "Public hostname (DNS must already point here), e.g. flowops.example.com: " domain
  [ -n "$email" ] || read -r -p "Contact email for the certificate authority (Let's Encrypt account): " email
  [ -n "$domain" ] || { echo "a hostname is required" >&2; exit 1; }
  [ -n "$email" ] || { echo "an email is required (the certificate authority's contact)" >&2; exit 1; }
  umask 077
  sed -e "s|^FLOWOPS_DOMAIN=.*|FLOWOPS_DOMAIN=$domain|" \
      -e "s|^FLOWOPS_ACME_EMAIL=.*|FLOWOPS_ACME_EMAIL=$email|" \
      -e "s|^FLOWOPS_DB_OWNER_PASSWORD=.*|FLOWOPS_DB_OWNER_PASSWORD=$(secret)|" \
      -e "s|^FLOWOPS_DB_APP_PASSWORD=.*|FLOWOPS_DB_APP_PASSWORD=$(secret)|" \
      -e "s|^FLOWOPS_JWT_SECRET=.*|FLOWOPS_JWT_SECRET=$(secret)|" \
      -e "s|^FLOWOPS_MFA_KEY=.*|FLOWOPS_MFA_KEY=$(secret)|" \
      -e "s|^FLOWOPS_OFFSITE_PASSPHRASE=.*|FLOWOPS_OFFSITE_PASSPHRASE=$(secret)|" \
      deploy/env.example > "$ENV_FILE"
  echo "wrote $ENV_FILE (mode 600). Back it up somewhere safe: without it the backups are hard to use."
fi

# Secrets added by later releases: an existing deploy/.env gets each missing one once; values
# already set are never changed (re-running the installer is otherwise a no-op).
for name in FLOWOPS_MFA_KEY FLOWOPS_OFFSITE_PASSPHRASE; do
  if ! grep -q "^$name=." "$ENV_FILE"; then
    value=$(secret)
    if grep -q "^$name=" "$ENV_FILE"; then
      sed -i "s|^$name=.*|$name=$value|" "$ENV_FILE"
    else
      printf '%s=%s\n' "$name" "$value" >> "$ENV_FILE"
    fi
    echo "added $name to $ENV_FILE (new in this release)"
  fi
done
mkdir -p deploy/backups

echo "building and starting (first build takes a few minutes)..."
"${DC[@]}" up -d --build --wait --wait-timeout 600

admins=$("${DC[@]}" exec -T db psql -U flowops -d flowops -tA \
  -c "SELECT count(*) FROM users WHERE role = 'admin' AND is_active AND password_hash IS NOT NULL")
if [ "$admins" = "0" ]; then
  echo "no administrator yet: creating the first one"
  admin_email="${FLOWOPS_ADMIN_EMAIL:-}"
  admin_name="${FLOWOPS_ADMIN_NAME:-}"
  [ -n "$admin_email" ] || read -r -p "Admin email: " admin_email
  [ -n "$admin_name" ] || read -r -p "Admin name: " admin_name
  if [ -n "${FLOWOPS_ADMIN_PASSWORD:-}" ]; then
    "${DC[@]}" exec -T -e FLOWOPS_ADMIN_PASSWORD api \
      python -m app.admin create-admin --email "$admin_email" --name "$admin_name"
  else
    "${DC[@]}" exec api python -m app.admin create-admin --email "$admin_email" --name "$admin_name"
  fi
fi

domain=$(grep '^FLOWOPS_DOMAIN=' "$ENV_FILE" | cut -d= -f2)
echo
echo "FlowOps is running: https://$domain"
echo "Next: read deploy/RUNBOOK.md: off-site backup copies (store FLOWOPS_OFFSITE_PASSPHRASE from"
echo "deploy/.env somewhere other than this server), upgrades, adding users."
