# Deployment

Data: StatsBomb.

The public demo runs on one always-on server, so it loads instantly (no free-tier cold start). Decisions: ADR-032.

```
visitor → Cloudflare (proxy, cache, DDoS protection) → Caddy (HTTPS) → app (FastAPI + static UI)
```

| Piece | Where | Cost |
|---|---|---|
| Server | Oracle Cloud Always Free, UK South (London): VM.Standard.A1.Flex, 2 OCPUs, 12 GB, Ubuntu 24.04 (ARM) | free (the A1 allowance is 1,500 OCPU-hours and 9,000 GB-hours a month: exactly 2 OCPUs and 12 GB all month) |
| Domain | `pitchbrief.online`, Hostinger, 1 year | ₹137 incl. fees and GST; auto-renew off (renewal ₹3,489) |
| DNS and proxy | Cloudflare free plan: records proxied (orange cloud), SSL mode Full (strict), Always Use HTTPS, TLS ≥ 1.2, AI-training crawlers blocked | free |
| HTTPS | Caddy, automatic Let's Encrypt certificates | free |
| LLM | Prime Inference, prepaid wallet; spend capped by the chat limits below | per question, about $0.002 |

## Files

| File | What it does |
|---|---|
| `Dockerfile` | Builds the UI (static export) and the Python app; no data or keys inside |
| `deploy/docker-compose.yml` | The app plus Caddy; only Caddy publishes ports (80, 443) |
| `deploy/Caddyfile` | HTTPS, `www` → apex redirect, security headers, the visitor's real IP (`X-Real-IP`, from `CF-Connecting-IP` only when the request comes from Cloudflare's ranges), and an abort for any request not from Cloudflare (no bypassing it via the server IP) |
| `deploy/bootstrap.sh` | One-time server setup: Docker, `/opt/faa`, an `.env` template (mode 600) |
| `deploy/deploy.sh` | Uploads the committed code (`git archive HEAD`), optionally the data (`--data`), and restarts |

Server layout: `/opt/faa/{src, data, artifacts, logs, .env, docker-compose.yml}`.

## Deploy

```bash
deploy/deploy.sh          # code only (commit first: uncommitted changes are not deployed)
deploy/deploy.sh --data   # also data/analyst.duckdb, data/reports, artifacts/
```

The data goes only to our own server and is never published or downloadable (ADR-003): the API serves aggregates and the few event fields that back a claim.

## Secrets

The server's `.env` holds a separate Prime key for the server, so it can be revoked without touching local work. The owner pastes it in over SSH; it is never in git, the image, or a log. The file is `chmod 600`.

## Chat limits (`faa.api.limits`)

All configurable in the server's `.env`:

| Setting | Default | Meaning |
|---|---|---|
| `FAA_CHAT_QUESTION_USD` | 0.05 | hard cap per question (the metered client stops beyond it) |
| `FAA_CHAT_VISITOR_DAILY_USD` | 0.50 | measured spend per visitor per UTC day |
| `FAA_CHAT_VISITOR_PER_HOUR` | 10 | questions per visitor in any rolling hour |
| `FAA_CHAT_SITE_DAILY_USD` | 2.00 | measured spend for the whole site per UTC day |
| `FAA_CHAT_MAX_CONCURRENT` | 10 | questions running at once, site-wide |

A question is reserved at its cap when it starts (parallel tabs can't slip past) and settled at its measured cost. Visitors are a salted hash of their IP; IPs are not stored. Past a limit the chat says when it resets, and the reports and replays keep working. `GET /api/usage` tells the UI how many questions are left.

## Answer cache

Verified answers are cached by exact question text (`faa.api.answer_cache`, ADR-033) in `data/cache/answers.sqlite`, and served free without touching the visitor's limits. After a deploy that changes the agent, tools, metrics, prompts, model or data, the fingerprint changes and the cache starts empty. It is **not** re-warmed as part of a deploy (owner's call, 2026-12-01): the first visitor to ask a question gets a live, verified answer, and everyone after them gets it from the cache. `faa api warm-cache` remains for a manual pre-warm, but deploys don't run it.

## Server notes

- **Verified 2026-12-01:** through Cloudflare every page and the chat WebSocket work; the app sees the visitor's real IP (Caddy's `client_ip`), not Cloudflare's; HTTPS straight to the server IP is refused. Plain HTTP on port 80 still answers with a redirect, which certificate renewal needs.
- **Updates:** all packages updated and the kernel moved to 7.0.0-1017-oracle on 2026-12-01 (rebooted; containers and firewall rules come back on their own). `unattended-upgrades` installs security updates daily but does not reboot: when `/var/run/reboot-required` exists (a kernel or libc update), reboot by hand (`sudo reboot`, about a minute of downtime).
- `deploy.sh` writes `/opt/faa/Caddyfile` in place and reloads Caddy: a bind-mounted single file that is replaced (new inode) leaves the container reading the old copy.

- Oracle's Ubuntu image has its own `iptables` firewall that rejects everything but SSH, on top of the cloud security list. Ports 80 and 443 were opened in both and saved with `netfilter-persistent`.
- The free-tier account is not upgraded to Pay As You Go, so it cannot be billed. Oracle may stop an Always Free instance that stays idle (95th-percentile CPU under 20% for 7 days); it can be restarted from the console.
