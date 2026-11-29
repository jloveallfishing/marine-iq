#!/usr/bin/env bash
# Isolated GoTrue and Mailpit only. No published ports or external SMTP.
set -euo pipefail
cd "$(dirname "$0")/../.."
prefix=marinecast-invite-$$
export MC_INVITE_TEST_SECRET
MC_INVITE_TEST_SECRET=$(python -c 'import secrets; print(secrets.token_hex(32))')
cleanup() {
  docker rm -f "$prefix-auth" "$prefix-mail" "$prefix-db" "$prefix-runner" >/dev/null 2>&1 || true
  docker network rm "$prefix" >/dev/null 2>&1 || true
}
trap cleanup EXIT
no_proxy_env=(-e HTTP_PROXY= -e HTTPS_PROXY= -e ALL_PROXY= -e http_proxy= -e https_proxy= -e all_proxy=)
for image in postgres:16 axllent/mailpit:v1.24 python:3.12-alpine supabase/gotrue:v2.183.0; do
  docker image inspect "$image" >/dev/null 2>&1 || docker pull "$image"
done
docker network create --internal "$prefix" >/dev/null
docker run -d --name "$prefix-db" --network "$prefix" --network-alias db \
  -e POSTGRES_HOST_AUTH_METHOD=trust postgres:16 >/dev/null
for i in {1..30}; do
  if docker exec "$prefix-db" pg_isready -h localhost -U postgres >/dev/null; then break; fi
  sleep 1
done
docker exec "$prefix-db" psql -q -U postgres -v ON_ERROR_STOP=1 -c "create schema auth; alter role postgres set search_path = auth, public"
docker run -d --name "$prefix-mail" --network "$prefix" --network-alias mail axllent/mailpit:v1.24 >/dev/null
docker run -d --name "$prefix-runner" --network "$prefix" --network-alias templates \
  "${no_proxy_env[@]}" -e MC_INVITE_TEST_SECRET python:3.12-alpine python -m http.server 8000 --directory /tmp >/dev/null
docker cp supabase/templates/invite.html "$prefix-runner:/tmp/invite.html"
docker cp supabase/tests/invite_auth.py "$prefix-runner:/tmp/invite_auth.py"
docker run -d --name "$prefix-auth" --network "$prefix" --network-alias auth \
  "${no_proxy_env[@]}" -e API_EXTERNAL_URL=http://auth:9999 -e GOTRUE_API_HOST=0.0.0.0 -e GOTRUE_API_PORT=9999 \
  -e GOTRUE_DB_DRIVER=postgres -e GOTRUE_DB_DATABASE_URL='postgres://postgres@db:5432/postgres?sslmode=disable' \
  -e GOTRUE_SITE_URL=https://app.example.invalid -e GOTRUE_URI_ALLOW_LIST='https://app.example.invalid/beta-auth.html?flow=invite' \
  -e GOTRUE_DISABLE_SIGNUP=true -e GOTRUE_EXTERNAL_EMAIL_ENABLED=true -e GOTRUE_PASSWORD_MIN_LENGTH=12 \
  -e GOTRUE_JWT_SECRET="$MC_INVITE_TEST_SECRET" -e GOTRUE_JWT_ADMIN_ROLES=service_role \
  -e GOTRUE_MAILER_OTP_EXP=12 -e GOTRUE_MAILER_TEMPLATES_INVITE=http://templates:8000/invite.html \
  -e GOTRUE_SMTP_HOST=mail -e GOTRUE_SMTP_PORT=1025 -e GOTRUE_SMTP_MAX_FREQUENCY=1s \
  -e GOTRUE_SMTP_ADMIN_EMAIL=accounts@example.invalid supabase/gotrue:v2.183.0 >/dev/null
if ! docker exec "$prefix-runner" python /tmp/invite_auth.py; then
  docker logs "$prefix-auth"
  exit 1
fi
