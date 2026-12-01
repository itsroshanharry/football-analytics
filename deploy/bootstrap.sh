#!/usr/bin/env bash
# One-time server setup (Ubuntu 24.04): Docker, the /opt/faa layout, and the env file
# template. Run on the server:  sudo bash bootstrap.sh
set -euo pipefail

apt-get update -q
apt-get install -y -q docker.io docker-compose-v2 >/dev/null
systemctl enable --now docker
usermod -aG docker ubuntu

mkdir -p /opt/faa/{src,data,artifacts,logs}
chown ubuntu:ubuntu /opt/faa /opt/faa/src /opt/faa/artifacts
chown -R 10001:10001 /opt/faa/data /opt/faa/logs   # the app container's user

if [ ! -f /opt/faa/.env ]; then
  cat > /opt/faa/.env <<'ENV'
# The server's settings. Fill in PRIME_API_KEY (a separate key for this server).
FAA_DOMAIN=pitchbrief.online
FAA_LLM_MODEL=prime:openai/gpt-6-luna
FAA_LLM_FALLBACK_MODELS=prime:openai/gpt-oss-120b,prime:google/gemini-2.5-flash
FAA_LLM_EFFORT=low
FAA_CHAT_QUESTION_USD=0.05
FAA_CHAT_VISITOR_DAILY_USD=0.50
FAA_CHAT_VISITOR_PER_HOUR=10
FAA_CHAT_SITE_DAILY_USD=2.00
FAA_CHAT_MAX_CONCURRENT=10
PRIME_API_KEY=
ENV
  chown ubuntu:ubuntu /opt/faa/.env
  chmod 600 /opt/faa/.env
fi
echo "bootstrap done: docker $(docker --version | cut -d' ' -f3)"
