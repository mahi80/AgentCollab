#!/bin/bash
# Move the hosted platform (Vajra) from Render to AWS, from your own computer (WSL or Linux).
#
#   export RENDER_API_KEY=...            # Render → Account Settings → API Keys (never printed)
#   ./migrate.sh plan                    # what it would do, changing nothing
#   ./migrate.sh all                     # every step in order, asking before each one that changes anything
#   ./migrate.sh <step>                  # one step: preflight settings server wait files stop dump restore start
#                                        #           dns check rollback
#
# Needs: aws (signed in to the account), terraform, docker, jq, curl, ssh, dig. The addresses do not change
# (app.<domain> and <name>.<domain>), so Google sign-in, the GitHub App, PhonePe and the runners keep working.
# Render is only suspended, never deleted: `./migrate.sh rollback` resumes it. Delete it yourself a week later.
set -euo pipefail
cd "$(dirname "$0")"

RENDER_SERVICE="${RENDER_SERVICE:-srv-dcblass9v7es739c2930}"   # vajra-platform
RENDER_DB_NAME="${RENDER_DB_NAME:-vajra-platform-db}"
RENDER_SSH="${RENDER_SSH:-}"            # the service's Connect → SSH address, e.g. srv-...@ssh.singapore.render.com
REGION="${REGION:-ap-south-1}"
DOMAIN="${DOMAIN:-vajra.ink}"
SSM_PREFIX="${SSM_PREFIX:-/vajra/env}"
WORK="${WORK:-$HOME/vajra-migration}"   # the dump and the files on their way (deleted at the end)
# set by the stack itself on the server, whatever Render had
SKIP_KEYS="AGENTCOLLAB_DATABASE_URL DATABASE_URL PGPASSWORD AGENTCOLLAB_FILES AGENTCOLLAB_DB AGENTCOLLAB_HOST AGENTCOLLAB_PORT PORT AGENTCOLLAB_TRUSTED_PROXIES RENDER"

say() { printf '\n\033[1m== %s\033[0m\n' "$*"; }
ok() { printf '   ✓ %s\n' "$*"; }
die() { printf '   ✗ %s\n' "$*" >&2; exit 1; }
ask() {
  [ "${YES:-}" = 1 ] && return 0
  read -r -p "   $* [y/N] " a; [ "$a" = y ] || [ "$a" = Y ] || die "stopped; nothing after this step was done"
}
render() { # render GET|POST path
  curl -fsS -X "$1" "https://api.render.com/v1$2" -H "Authorization: Bearer $RENDER_API_KEY" -H "Accept: application/json"
}
tf_out() { terraform output -raw "$1"; }
on_server() { # run a command on the server through SSM and print its output; fails if it fails
  local id cmd status
  id=$(tf_out instance_id)
  cmd=$(aws ssm send-command --region "$REGION" --instance-ids "$id" --document-name AWS-RunShellScript \
        --parameters "commands=[\"$1\"]" --timeout-seconds 3600 --query Command.CommandId --output text)
  while :; do
    sleep 5
    status=$(aws ssm get-command-invocation --region "$REGION" --command-id "$cmd" --instance-id "$id" \
             --query Status --output text 2>/dev/null || echo Pending)
    case "$status" in Pending|InProgress|Delayed) continue ;; esac
    aws ssm get-command-invocation --region "$REGION" --command-id "$cmd" --instance-id "$id" \
      --query '[StandardOutputContent,StandardErrorContent]' --output text | sed 's/^/   | /'
    [ "$status" = Success ] || die "on the server: $status"
    return 0
  done
}

step_preflight() {
  say "1. Preflight: tools, AWS, Render"
  for t in aws terraform docker jq curl ssh dig; do command -v "$t" >/dev/null || die "$t is not installed"; done
  ok "tools found"
  aws sts get-caller-identity --query Account --output text >/dev/null || die "aws is not signed in (aws login, or aws configure)"
  ok "AWS account $(aws sts get-caller-identity --query Account --output text), region $REGION"
  [ -n "${RENDER_API_KEY:-}" ] || die "export RENDER_API_KEY first (Render → Account Settings → API Keys)"
  local name; name=$(render GET "/services/$RENDER_SERVICE" | jq -r .name) || die "Render did not answer for $RENDER_SERVICE"
  ok "Render service: $name ($RENDER_SERVICE)"
  render GET "/postgres?name=$RENDER_DB_NAME" | jq -e 'length>0' >/dev/null || die "no Render database named $RENDER_DB_NAME"
  ok "Render database: $RENDER_DB_NAME"
  [ -n "$RENDER_SSH" ] || die "set RENDER_SSH to the service's SSH address (Render → vajra-platform → Connect → SSH)"
  ok "Render SSH: $RENDER_SSH"
  terraform init -input=false >/dev/null && ok "terraform ready"
}

step_settings() {
  say "2. Settings: Render's environment → SSM Parameter Store ($SSM_PREFIX, encrypted)"
  local all cursor="" page n=0
  all=$(mktemp); trap 'rm -f "$all"' RETURN
  echo '[]' > "$all"
  while :; do
    page=$(render GET "/services/$RENDER_SERVICE/env-vars?limit=100${cursor:+&cursor=$cursor}")
    jq -s '.[0] + [.[1][] | .envVar]' "$all" <(echo "$page") > "$all.n" && mv "$all.n" "$all"
    cursor=$(echo "$page" | jq -r 'last | .cursor // empty')
    [ "$(echo "$page" | jq length)" -ge 100 ] && [ -n "$cursor" ] || break
  done
  echo "   names to copy (values are never shown):"
  jq -r --arg skip "$SKIP_KEYS" '.[] | .key as $k | select(($skip|split(" ")|index($k))|not) | $k' "$all" | sed 's/^/     /'
  jq -e '.[] | select(.key=="AGENTCOLLAB_PLATFORM_KEY")' "$all" >/dev/null || die "Render has no AGENTCOLLAB_PLATFORM_KEY"
  ask "put these in SSM under $SSM_PREFIX?"
  while IFS= read -r row; do
    jq -n --argjson r "$row" --arg p "$SSM_PREFIX" \
      '{Name: ($p + "/" + $r.key), Value: $r.value, Type: "SecureString", Overwrite: true}' |
      aws ssm put-parameter --region "$REGION" --cli-input-json file:///dev/stdin >/dev/null
    n=$((n + 1))
  done < <(jq -c --arg skip "$SKIP_KEYS" '.[] | select((.key as $k | $skip|split(" ")|index($k))|not)' "$all")
  ok "$n settings stored"
  if ! aws ssm get-parameter --region "$REGION" --name "$SSM_PREFIX/POSTGRES_PASSWORD" >/dev/null 2>&1; then
    jq -n --arg p "$SSM_PREFIX" --arg v "$(openssl rand -hex 24)" \
      '{Name: ($p + "/POSTGRES_PASSWORD"), Value: $v, Type: "SecureString"}' |
      aws ssm put-parameter --region "$REGION" --cli-input-json file:///dev/stdin >/dev/null
    ok "a new POSTGRES_PASSWORD made for the server's database"
  fi
}

step_server() {
  say "3. The server: EC2 ($REGION), its IP, a backups bucket, daily disk snapshots"
  terraform plan -input=false -out=tfplan -var "region=$REGION" -var "domain=$DOMAIN" -var "ssm_prefix=$SSM_PREFIX"
  ask "create it? (about US\$35 a month: t3.medium, 40 GB disk, snapshots, backups)"
  terraform apply -input=false tfplan && rm -f tfplan
  ok "server $(tf_out instance_id) at $(tf_out server_ip)"
}

step_wait() {
  say "4. Waiting for the server to finish setting itself up"
  local id; id=$(tf_out instance_id)
  for _ in $(seq 1 60); do
    [ "$(aws ssm describe-instance-information --region "$REGION" --filters "Key=InstanceIds,Values=$id" \
         --query 'length(InstanceInformationList)' --output text)" = 1 ] && break
    sleep 10
  done
  for _ in $(seq 1 60); do
    if on_server "test -x /usr/local/bin/vajra && grep -q 'vajra server ready' /var/log/vajra-boot.log" 2>/dev/null; then
      ok "server ready"; return 0
    fi
    sleep 10
  done
  die "the server is not ready after 10 minutes: look at /var/log/vajra-boot.log ($(tf_out session))"
}

step_files() {
  say "5. The uploaded files: Render's disk → $WORK → the bucket"
  mkdir -p "$WORK" && chmod 700 "$WORK"
  ask "copy the files from Render now (the service is still running)?"
  ssh -o StrictHostKeyChecking=accept-new "$RENDER_SSH" 'tar -C /data -czf - files' > "$WORK/files.tar.gz"
  tar -tzf "$WORK/files.tar.gz" >/dev/null || die "the files archive is not readable"
  aws s3 cp --region "$REGION" "$WORK/files.tar.gz" "s3://$(tf_out backups_bucket)/migration/files.tar.gz" --only-show-errors
  ok "files: $(du -h "$WORK/files.tar.gz" | cut -f1), $(tar -tzf "$WORK/files.tar.gz" | grep -vc '/$') files"
}

step_stop() {
  say "6. Stop Render: suspend vajra-platform so nothing changes while the database is copied"
  echo "   From here until step 11, app.vajra.ink and every workspace are offline (about 15–30 minutes)."
  echo "   Runners keep trying and pick up again on their own. './migrate.sh rollback' undoes this."
  ask "suspend the Render service now?"
  render POST "/services/$RENDER_SERVICE/suspend" >/dev/null
  ok "Render service suspended"
}

step_dump() {
  say "7. The database: Render → $WORK → the bucket"
  local id url
  id=$(render GET "/postgres?name=$RENDER_DB_NAME" | jq -r '.[0].postgres.id')
  url=$(render GET "/postgres/$id/connection-info" | jq -r .externalConnectionString)
  [ -n "$url" ] && [ "$url" != null ] || die "Render gave no external address for the database (allow external access in its settings)"
  mkdir -p "$WORK" && chmod 700 "$WORK"
  # the address reaches docker through the environment, never the command line
  DBURL="$url" docker run --rm -e DBURL -v "$WORK:/out" postgres:18 \
    sh -c 'pg_dump "$DBURL" -Fc --no-owner --no-acl -f /out/render.dump'
  unset url
  docker run --rm -v "$WORK:/in:ro" postgres:18 pg_restore -l /in/render.dump >/dev/null || die "the dump is not readable"
  aws s3 cp --region "$REGION" "$WORK/render.dump" "s3://$(tf_out backups_bucket)/migration/render.dump" --only-show-errors
  ok "database dump: $(du -h "$WORK/render.dump" | cut -f1), $(docker run --rm -v "$WORK:/in:ro" postgres:18 pg_restore -l /in/render.dump | grep -c 'TABLE DATA') tables"
}

step_restore() {
  say "8. Restore on the server"
  on_server "/usr/local/bin/vajra restore migration/render.dump migration/files.tar.gz"
  ok "database and files restored"
}

step_start() {
  say "9. Start the platform on the server"
  on_server "/usr/local/bin/vajra up && /usr/local/bin/vajra health"
  ok "platform running on the server"
}

step_dns() {
  local ip; ip=$(tf_out server_ip)
  say "10. DNS: point the domain at the server"
  cat <<TXT
   At the DNS provider for $DOMAIN, set these two records (replace what points at Render):

     Name            Type   Value
     $DOMAIN         A      $ip
     *.$DOMAIN       A      $ip

   If the domain is on Cloudflare, make both "DNS only" (grey cloud): the server gets its own certificates.
   Remove any CNAME for app.$DOMAIN or *.$DOMAIN that points at Render.
TXT
  ask "done? (this waits until the change is visible)"
  for _ in $(seq 1 90); do
    if [ "$(dig +short "app.$DOMAIN" @1.1.1.1 | tail -1)" = "$ip" ]; then ok "app.$DOMAIN → $ip"; return 0; fi
    sleep 20
  done
  die "app.$DOMAIN does not resolve to $ip after 30 minutes; check the records, then run './migrate.sh check'"
}

step_check() {
  say "11. Check from outside"
  local v
  v=$(curl -fsS --retry 10 --retry-delay 6 --retry-all-errors "https://app.$DOMAIN/healthz") || die "https://app.$DOMAIN/healthz does not answer yet"
  ok "app.$DOMAIN: $v"
  curl -fsS "https://e2e-test.$DOMAIN/openapi.json" | jq -r '"   ✓ e2e-test workspace on " + .info.version' || echo "   ! e2e-test did not answer (its certificate may take a minute)"
  rm -rf "$WORK" && ok "local copies of the dump and files deleted (they stay in the bucket under migration/)"
  cat <<TXT

   Done. Now:
   - open app.$DOMAIN, sign in, open a workspace and look at its projects and files
   - Render stays suspended: delete the service and its database after a week of running here
   - shell on the server: $(tf_out session)
   - backups: nightly on the server, copied to s3://$(tf_out backups_bucket)/nightly/, disk snapshots daily
TXT
}

step_rollback() {
  say "Rollback: Render back on"
  ask "resume the Render service?"
  render POST "/services/$RENDER_SERVICE/resume" >/dev/null
  ok "Render resumed. Point the DNS back at Render (its custom-domain records) if you changed it."
  echo "   The AWS server keeps running; 'terraform destroy' removes it (its bucket keeps the dump and files)."
}

plan() {
  cat <<TXT
What './migrate.sh all' does, in order (it asks before each step that changes something):

  1 preflight  tools, AWS sign-in, Render API key, service $RENDER_SERVICE, database $RENDER_DB_NAME
  2 settings   copy Render's environment (names shown, values never) into SSM $SSM_PREFIX, encrypted
  3 server     terraform: an EC2 t3.medium in $REGION, a fixed IP, HTTP/HTTPS only, a backups bucket,
               daily disk snapshots — about US\$35 a month
  4 wait       until the server has installed Docker and the stack
  5 files      the uploaded files from Render's disk over SSH, into the bucket
  6 stop       SUSPEND the Render service (Vajra offline from here to step 11, about 15–30 minutes)
  7 dump       the Render database (pg_dump), into the bucket
  8 restore    on the server: the database and the files into the stack
  9 start      on the server: the stack up, platform healthy
 10 dns        you change two A records ($DOMAIN, *.$DOMAIN) to the server's IP; it waits until they show
 11 check      https://app.$DOMAIN/healthz and a workspace, from outside

Render is never deleted. './migrate.sh rollback' resumes it.
TXT
}

case "${1:-plan}" in
  plan) plan ;;
  all)
    plan; ask "start?"
    for s in preflight settings server wait files stop dump restore start dns check; do "step_$s"; done ;;
  preflight|settings|server|wait|files|stop|dump|restore|start|dns|check|rollback) "step_$1" ;;
  *) echo "usage: $0 plan|all|preflight|settings|server|wait|files|stop|dump|restore|start|dns|check|rollback"; exit 2 ;;
esac
