#!/usr/bin/env bash
# Deploy the committed code (HEAD) to the server and restart it (docs/DEPLOY.md).
#   deploy/deploy.sh          code only
#   deploy/deploy.sh --data   also upload the database, reports and model artefacts
# Uncommitted changes are NOT deployed: commit first.
set -euo pipefail

HOST="${FAA_HOST:-ubuntu@143.47.225.214}"
KEY="${FAA_SSH_KEY:-$HOME/.ssh/oracle_faa}"
SSH=(ssh -i "$KEY" -o BatchMode=yes "$HOST")
cd "$(git rev-parse --show-toplevel)"

echo "code: $(git rev-parse --short HEAD)"
git archive --format=tar HEAD | gzip | "${SSH[@]}" \
  'rm -rf /opt/faa/src.new && mkdir /opt/faa/src.new && tar xz -C /opt/faa/src.new \
   && rm -rf /opt/faa/src && mv /opt/faa/src.new /opt/faa/src \
   && cp /opt/faa/src/deploy/docker-compose.yml /opt/faa/docker-compose.yml    && cat /opt/faa/src/deploy/Caddyfile > /opt/faa/Caddyfile'

if [ "${1:-}" = "--data" ]; then
  # Only what the app reads. It stays on our own server, never published (ADR-003).
  echo "data: analyst.duckdb, reports, artefacts"
  tar cz data/analyst.duckdb data/reports artifacts | "${SSH[@]}" \
    'cd /opt/faa && sudo tar xz --no-same-owner \
     && sudo chown -R 10001:10001 data && sudo chown -R ubuntu:ubuntu artifacts'
fi

"${SSH[@]}" 'cd /opt/faa && docker compose up -d --build   && docker compose exec -T caddy caddy reload --config /etc/caddy/Caddyfile --adapter caddyfile   && docker compose ps'
