# Troubleshooting the production stack

Start with `deploy/ctl.sh status` and `deploy/ctl.sh logs <caddy|app|db|judge>`.

| Symptom | Likely cause | What to do |
| --- | --- | --- |
| `deploy` stops with "Set THENEWHR_DOMAIN" | Placeholder still in `.env.production` | Set the domain or an `sslip.io` name. |
| App restarts in a loop; log says `Unsafe production configuration: ...` | A setting the server refuses | The message lists each one (short secret, demo mode, real email in the public demo, no request limit, no model budget). Fix `.env.production`, run `deploy` again. |
| Log says `THENEWHR_PUBLIC_DEMO refuses to start` | The database holds a non-demo organisation | This database is not a demonstration database. Use a separate server, or set `THENEWHR_PUBLIC_DEMO=0`. |
| Browser shows a certificate error or the site does not load | DNS not pointing at the server yet, or ports 80/443 closed in the cloud firewall | `deploy/ctl.sh logs caddy` shows the issuer's error. Fix DNS or the firewall; Caddy retries by itself. |
| Smoke test: sandbox not available, or `mode` is not `remote_worker:bwrap` | Host blocks unprivileged user namespaces | `sudo deploy/ctl.sh setup-server` sets `kernel.apparmor_restrict_unprivileged_userns=0`. If the provider forbids it, coding questions stay in human review; code is never run unisolated. |
| "Pool overlaps with other one" when starting | `172.31.250.0/24` is used on the host | Set `THENEWHR_EDGE_SUBNET` to a free /24. |
| Port 80 or 443 already in use | Another web server on the host | Stop it, or set `THENEWHR_BIND` to a free address. |
| HTTP 429 "Too many requests" | Request limit per address | Raise `THENEWHR_RATE_LIMIT_PER_MINUTE` (many judges behind one address share a limit). |
| Model-backed steps answer "read by rules only" or go to human review | NVIDIA unreachable, key wrong, per-minute pacing, or the daily budget is used up | `deploy/ctl.sh status` shows the providers. The budget resets at 00:00 UTC or on restart. This is the designed fallback, not a failure. |
| No spans in Future AGI | Keys missing or wrong | `docker compose --env-file .env.production -f docker-compose.prod.yml exec app python scripts/verify_future_agi_cloud.py` exits 6 if the collector refuses the spans. Export failures never stop a recruitment step. |
| Video does not connect in a group discussion | Strict NAT; there is no TURN relay | Use the text discussion, which is always available. |
| Disk filling up | Old images and build cache | `docker image prune -f` and `docker builder prune -f`. Logs are already capped at 50 MB per service. |
| Out of memory during `deploy` | Frontend build on a 2 GB server without swap | `setup-server` adds swap; or use a 4 GB server. |
| An update went wrong | | `deploy/ctl.sh rollback`; if the update included a migration, `deploy/ctl.sh restore <the backup update took>`. |
| Judges changed or deleted the demo data | | `deploy/ctl.sh demo-reset`. |
