#!/bin/bash
# On the platform's server: `vajra <command>`. migrate.sh calls these through SSM; you can too, in a Session Manager
# shell. The settings come from SSM Parameter Store and are written to the stack's .env (root-only), never printed.
#   env                  write deploy/platform/.env from SSM
#   restore DB FILES     put a database dump and a files tarball (both s3://<bucket>/<key>) into the stack
#   up                   build and start the stack, and wait until the platform is healthy
#   health               the platform's /healthz, from inside
#   offsite              copy ./backups to the bucket
set -euo pipefail
. /etc/vajra.conf
STACK=/opt/AgentCollab/deploy/platform
cd "$STACK"
dc() { docker compose "$@"; }

write_env() {
  umask 077
  local tmp; tmp=$(mktemp)
  aws ssm get-parameters-by-path --region "$REGION" --path "$SSM_PREFIX" --recursive --with-decryption \
    --query 'Parameters[].[Name,Value]' --output json |
  python3 /usr/local/lib/vajra_env.py > "$tmp"
  grep -q '^POSTGRES_PASSWORD=' "$tmp" || { echo "POSTGRES_PASSWORD is missing from $SSM_PREFIX"; exit 1; }
  grep -q '^AGENTCOLLAB_PLATFORM_KEY=' "$tmp" || { echo "AGENTCOLLAB_PLATFORM_KEY is missing from $SSM_PREFIX"; exit 1; }
  echo "DOMAIN='$DOMAIN'" >> "$tmp"
  mv "$tmp" .env && chmod 600 .env
  echo ".env written: $(wc -l < .env) settings"
}

case "${1:-}" in
  env) write_env ;;
  restore)
    db="${2:?the key of the database dump in the bucket}"; files="${3:?the key of the files tarball in the bucket}"
    write_env
    work=$(mktemp -d); trap 'rm -rf "$work"' EXIT
    aws s3 cp --region "$REGION" "s3://$BUCKET/$db" "$work/render.dump" --only-show-errors
    aws s3 cp --region "$REGION" "s3://$BUCKET/$files" "$work/files.tar.gz" --only-show-errors
    dc up -d postgres
    until dc exec -T postgres pg_isready -U vajra -d vajra >/dev/null 2>&1; do sleep 2; done
    tables=$(dc exec -T postgres psql -U vajra -d vajra -tAc "select count(*) from pg_tables where schemaname not in ('pg_catalog','information_schema')")
    if [ "${tables// /}" != "0" ]; then
      echo "the new database already has $tables tables: not restoring over them (drop the postgres-data volume first)"; exit 1
    fi
    dc cp "$work/render.dump" postgres:/tmp/render.dump
    dc exec -T postgres pg_restore -U vajra -d vajra --no-owner --role=vajra --exit-on-error /tmp/render.dump
    dc exec -T postgres rm -f /tmp/render.dump
    dc build -q platform
    dc create platform
    docker run --rm -v platform_platform-files:/data -v "$work:/in:ro" alpine sh -c \
      'mkdir -p /data/files && tar -C /data -xzf /in/files.tar.gz && chown -R 0:0 /data'
    echo "restored: $(dc exec -T postgres psql -U vajra -d vajra -tAc "select count(*) from pg_namespace where nspname not like 'pg_%' and nspname <> 'information_schema'") schemas"
    ;;
  up)
    write_env
    dc up -d --build
    for _ in $(seq 1 60); do
      if [ "$(docker inspect -f '{{.State.Health.Status}}' "$(dc ps -q platform)" 2>/dev/null)" = healthy ]; then
        echo "platform healthy"; dc ps; exit 0
      fi
      sleep 5
    done
    echo "the platform did not become healthy:"; dc logs --tail 80 platform; exit 1
    ;;
  health) dc exec -T platform python -c "import urllib.request;print(urllib.request.urlopen('http://127.0.0.1:8765/healthz').read().decode())" ;;
  offsite) aws s3 sync --region "$REGION" "$STACK/backups" "s3://$BUCKET/nightly/" --only-show-errors && echo "backups copied to s3://$BUCKET/nightly/" ;;
  *) sed -n '2,10p' "$0"; exit 2 ;;
esac
