# The app: the FastAPI backend serving the static UI (ADR-029), built for the server's
# CPU (ARM on Oracle's free tier, x86 elsewhere). No data or keys are baked in: the
# database, model artefacts and .env are mounted at run time (ADR-003, ADR-032).

# --- 1. the UI, as a static export ---------------------------------------------------
FROM node:22.14.0-bookworm-slim AS ui
WORKDIR /ui
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# --- 2. the Python app ----------------------------------------------------------------
FROM python:3.12.11-slim-bookworm
COPY --from=ghcr.io/astral-sh/uv:0.13.8 /uv /uvx /bin/
ENV PYTHONUNBUFFERED=1 PYTHONUTF8=1 UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy \
    MPLCONFIGDIR=/tmp/matplotlib FAA_DATA_DIR=/app/data FAA_LOGS_DIR=/app/logs
WORKDIR /app
# Dependencies first, so code changes don't reinstall them.
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src/ src/
RUN uv sync --frozen --no-dev
COPY --from=ui /ui/out frontend/out
RUN useradd --create-home --uid 10001 faa && mkdir -p /app/data /app/artifacts /app/logs \
    && chown -R faa /app/data /app/logs
USER faa
ENV PATH="/app/.venv/bin:$PATH"
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4)"
CMD ["faa", "api", "serve", "--host", "0.0.0.0", "--port", "8000"]
