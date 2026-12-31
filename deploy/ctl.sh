#!/usr/bin/env bash
# Operate the production stack on one Linux server. Run from anywhere: deploy/ctl.sh <command>.
# Commands are safe to repeat. Nothing here overwrites .env.production or deletes the database
# volume; the two commands that replace data (restore, demo-reset) take a backup first and ask.
set -euo pipefail
cd "$(dirname "$0")/.."

ENV_FILE="${THENEWHR_ENV_FILE:-.env.production}"
BACKUP_DIR="${THENEWHR_BACKUP_DIR:-backups}"
dc() { docker compose --env-file "$ENV_FILE" -f docker-compose.prod.yml "$@"; }
need_env() { [ -f "$ENV_FILE" ] || { echo "No $ENV_FILE. Run: deploy/ctl.sh init" >&2; exit 1; }; }
setting() { grep -E "^$1=" "$ENV_FILE" | tail -1 | cut -d= -f2-; }
psql_db() { dc exec -T db psql -U thenewhr -d thenewhr -v ON_ERROR_STOP=1 "$@"; }
confirm() {  # confirm <word> <question>; THENEWHR_CONFIRM=<word> answers it for automation
  local answer="${THENEWHR_CONFIRM:-}"
  [ -n "$answer" ] || { read -r -p "$2 Type $1 to continue: " answer; }
  [ "$answer" = "$1" ] || { echo "Cancelled." >&2; exit 1; }
}
wait_ready() {
  for _ in $(seq 90); do
    [ "$(docker inspect -f '{{.State.Health.Status}}' "$(dc ps -q app)" 2>/dev/null)" = healthy ] && return 0
    sleep 2
  done
  echo "The application did not become healthy. See: deploy/ctl.sh logs app" >&2; return 1
}

cmd_setup_server() {  # once per server, as root: Docker, firewall, and the kernel setting the sandbox needs
  [ "$(id -u)" = 0 ] || { echo "Run as root: sudo deploy/ctl.sh setup-server" >&2; exit 1; }
  . /etc/os-release
  case "$ID" in ubuntu|debian) ;; *) echo "Only Ubuntu and Debian are handled; install Docker Engine yourself." >&2; exit 1;; esac
  apt-get update
  apt-get install -y ca-certificates curl git ufw unattended-upgrades
  if ! command -v docker >/dev/null; then  # Docker's own apt repository, as in docs.docker.com/engine/install
    install -m 0755 -d /etc/apt/keyrings
    curl -fsSL "https://download.docker.com/linux/$ID/gpg" -o /etc/apt/keyrings/docker.asc
    echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/$ID $VERSION_CODENAME stable" > /etc/apt/sources.list.d/docker.list
    apt-get update
    apt-get install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin
  fi
  # Ubuntu 23.10+ blocks unprivileged user namespaces through AppArmor; bubblewrap in the judge needs them.
  if [ -e /proc/sys/kernel/apparmor_restrict_unprivileged_userns ]; then
    echo "kernel.apparmor_restrict_unprivileged_userns=0" > /etc/sysctl.d/60-thenewhr-sandbox.conf
    sysctl --system >/dev/null
  fi
  if [ "$(awk '/MemTotal/{print $2}' /proc/meminfo)" -lt 3500000 ] && ! swapon --show | grep -q .; then
    fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile >/dev/null && swapon /swapfile
    echo "/swapfile none swap sw 0 0" >> /etc/fstab
  fi
  ufw allow OpenSSH && ufw allow 80/tcp && ufw allow 443/tcp && ufw allow 443/udp && ufw --force enable
  [ -n "${SUDO_USER:-}" ] && usermod -aG docker "$SUDO_USER" && echo "Log out and in again so $SUDO_USER can use Docker."
  echo "Server ready. Next: deploy/ctl.sh init"
}

cmd_init() {  # create .env.production with fresh secrets; never touches an existing file
  if [ -f "$ENV_FILE" ]; then echo "$ENV_FILE exists; left unchanged."; return; fi
  ( umask 077
    sed -e "s/^POSTGRES_PASSWORD=.*/POSTGRES_PASSWORD=$(openssl rand -hex 24)/" \
        -e "s/^THENEWHR_JWT_SECRET=.*/THENEWHR_JWT_SECRET=$(openssl rand -hex 32)/" \
        -e "s/^THENEWHR_JUDGE_TOKEN=.*/THENEWHR_JUDGE_TOKEN=$(openssl rand -hex 32)/" \
        .env.production.example > "$ENV_FILE" )
  echo "Created $ENV_FILE (mode 600). Set THENEWHR_DOMAIN and any API keys in it, then: deploy/ctl.sh deploy"
}

cmd_deploy() {  # build and start (or restart with the current code); migrations run when the app starts
  need_env
  case "$(setting THENEWHR_DOMAIN)" in ""|CHANGE-ME*) echo "Set THENEWHR_DOMAIN in $ENV_FILE first." >&2; exit 1;; esac
  if docker image inspect thenewhr:current >/dev/null 2>&1; then docker tag thenewhr:current thenewhr:previous; fi
  dc build
  dc up -d --remove-orphans
  wait_ready
  cmd_smoke
}

cmd_update() {  # fast-forward to origin/main, back up, rebuild, restart
  need_env
  git pull --ff-only
  if [ -n "$(dc ps -q db 2>/dev/null)" ]; then cmd_backup; fi
  cmd_deploy
}

cmd_rollback() {  # put the previous image back. The database is not changed: restore a backup if a migration must be undone.
  need_env
  docker image inspect thenewhr:previous >/dev/null 2>&1 || { echo "No previous image on this server." >&2; exit 1; }
  docker tag thenewhr:current thenewhr:failed
  docker tag thenewhr:previous thenewhr:current
  dc up -d --no-build
  wait_ready
  cmd_smoke
}

cmd_smoke() {  # checks from inside the stack and through Caddy; exits non-zero on the first failure
  need_env; wait_ready
  local domain; domain="$(setting THENEWHR_DOMAIN)"
  dc exec -T app python - <<'PY'
import json, os, socket, urllib.request
from thenewhr import sandbox
from thenewhr.config import production_config_errors
assert production_config_errors() == [], production_config_errors()
live = json.load(urllib.request.urlopen("http://127.0.0.1:8080/api/live", timeout=5))
health = json.load(urllib.request.urlopen("http://127.0.0.1:8080/api/health", timeout=10))  # includes a database query
assert health == {"status": "ok"}, "anonymous health must not show details"
box = sandbox.isolation_status()
assert box["available"] and box["network_isolated"] and box["mode"] == "remote_worker:bwrap", box
out = sandbox.run_code("python", "import socket\ntry:\n    socket.create_connection(('1.1.1.1', 53), 2); print('NET')\nexcept OSError: print('no network')\nprint(open('/etc/hostname').read() if False else 'ran')")
assert "NET" not in out.stdout and "ran" in out.stdout, out
print(f"app: mode={live['mode']} database=ok sandbox={box['mode']} network_isolated={box['network_isolated']} candidate code ran without network")
PY
  if dc exec -T judge env | grep -Eq "THENEWHR_DB_URL|JWT|FI_|SMTP|POSTGRES|NVIDIA"; then echo "The judge holds application secrets." >&2; exit 1; fi
  for target in "db 5432" "1.1.1.1 443"; do
    if dc exec -T judge python -c "import socket,sys; socket.create_connection((sys.argv[1], int(sys.argv[2])), 3)" $target 2>/dev/null; then
      echo "The judge can reach $target." >&2; exit 1
    fi
  done
  echo "judge: holds no application secrets, cannot reach the database or the internet"
  # Through Caddy, from this server: the site answers over HTTPS and the API browser is not public.
  local base="https://$domain" pin="$domain:443:127.0.0.1" code=000
  for _ in $(seq 30); do code=$(curl -sk -o /dev/null -w '%{http_code}' --resolve "$pin" "$base/api/live" || true); [ "$code" = 200 ] && break; sleep 2; done
  [ "$code" = 200 ] || { echo "HTTPS through Caddy failed (HTTP $code). See: deploy/ctl.sh logs caddy" >&2; exit 1; }
  [ "$(curl -sk -o /dev/null -w '%{http_code}' --resolve "$pin" "$base/api/docs")" = 404 ] || { echo "API docs are public." >&2; exit 1; }
  curl -skI --resolve "$pin" "$base/" | grep -qi '^strict-transport-security' || { echo "Security headers are missing." >&2; exit 1; }
  [ "$(curl -s -o /dev/null -w '%{http_code}' --resolve "$domain:80:127.0.0.1" "http://$domain/")" = 308 ] || { echo "HTTP is not redirected to HTTPS." >&2; exit 1; }
  echo "caddy: HTTPS answers, HTTP redirects, security headers set, API docs not public"
  echo "Smoke test passed."
}

cmd_backup() {  # one compressed dump per call, kept outside the containers
  need_env
  mkdir -p "$BACKUP_DIR"; chmod 700 "$BACKUP_DIR"
  local file="$BACKUP_DIR/thenewhr-$(date -u +%Y%m%dT%H%M%SZ).dump"
  ( umask 077; dc exec -T db pg_dump -U thenewhr -Fc thenewhr > "$file" )
  [ -s "$file" ] || { echo "Backup is empty." >&2; rm -f "$file"; exit 1; }
  echo "Backup written: $file ($(du -h "$file" | cut -f1))"
}

cmd_restore() {  # restore <file>: replaces the database with the dump, after backing up what is there
  need_env
  local file="${1:-}"
  [ -f "$file" ] || { echo "Usage: deploy/ctl.sh restore <backup file>" >&2; exit 1; }
  confirm RESTORE "This replaces the whole database of $(setting THENEWHR_DOMAIN) with $file."
  cmd_backup
  dc stop app
  dc exec -T db pg_restore -U thenewhr -d thenewhr --clean --if-exists --no-owner --single-transaction < "$file"
  dc start app
  wait_ready
  echo "Restored from $file."
}

demo_only() {  # refuse unless both the settings file and the running application say this is the public demo
  [ "$(setting THENEWHR_PUBLIC_DEMO)" = 1 ] || { echo "Refused: THENEWHR_PUBLIC_DEMO is not 1 in $ENV_FILE." >&2; exit 1; }
  dc exec -T app python -c "
import json, urllib.request
from sqlalchemy import func, select
from thenewhr.db import SessionLocal
from thenewhr.models import Organization
from thenewhr.seed import DEMO_ORG
assert json.load(urllib.request.urlopen('http://127.0.0.1:8080/api/live'))['mode'] == 'public_demo', 'the running application is not the public demo'
with SessionLocal() as db:
    # The shared template org and every isolated visitor workspace are synthetic.
    # Refuse only if a real (non-synthetic) organisation is present.
    real = db.scalar(select(func.count()).select_from(Organization).where(
        Organization.name != DEMO_ORG, Organization.is_demo.isnot(True)))
    assert not real, 'a non-synthetic organisation exists'
" || { echo "Refused: this is not a synthetic-only demonstration database." >&2; exit 1; }
}

cmd_demo_seed() {  # add one synthetic campaign with 20 synthetic candidates, taken through every stage
  need_env; demo_only
  dc exec -T app python scripts/demo_end_to_end.py --base-url http://127.0.0.1:8080
}

cmd_demo_reset() {  # empty the demonstration database and seed it again
  need_env; demo_only
  confirm RESET "This deletes everything visitors entered in the demonstration at $(setting THENEWHR_DOMAIN)."
  cmd_backup
  dc stop app
  psql_db -q -c "DROP SCHEMA public CASCADE; CREATE SCHEMA public;"
  dc start app   # migrations rebuild the schema and the demo accounts are created again
  wait_ready
  cmd_demo_seed
}

cmd_status() {  # what is running, health details, disk and memory
  need_env
  dc ps
  dc exec -T app python -c "
import json
from thenewhr import llm, sandbox
from thenewhr.config import settings
from thenewhr.db import engine
with engine.connect() as c: c.exec_driver_sql('select 1')
print(json.dumps({'database': 'ok', 'sandbox': sandbox.isolation_status(), 'public_demo': settings.public_demo,
                  'future_agi_export_configured': settings.future_agi_observe, 'models': llm.provider_status()}, indent=1, default=str))
" || echo "The application container is not answering: deploy/ctl.sh logs app"
  docker stats --no-stream --format 'table {{.Name}}\t{{.CPUPerc}}\t{{.MemUsage}}' $(dc ps -q)
  df -h / | tail -1 | awk '{print "disk: " $3 " used of " $2 " (" $5 ")"; if ($5+0 > 85) print "WARNING: disk is over 85% full"}'
  docker system df --format 'docker {{.Type}}: {{.Size}} ({{.Reclaimable}} reclaimable)'
}

cmd_logs() { need_env; dc logs --tail "${TAIL:-100}" "$@"; }
cmd_stop() { need_env; dc stop; }   # containers stop; volumes and data stay

case "${1:-}" in
  setup-server|init|deploy|update|rollback|smoke|backup|restore|demo-seed|demo-reset|status|logs|stop)
    name="cmd_${1//-/_}"; shift; "$name" "$@";;
  *) sed -n 's/^cmd_\([a-z_]*\)() {  # \(.*\)/  \1  \2/p' "$0" | tr _ - ; exit 1;;
esac
