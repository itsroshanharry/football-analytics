#!/usr/bin/env bash
# Build the eval's data from StatsBomb's public open-data repo, for CI (ADR-034): the
# WC 2022 database, the xG model (trained on the other competitions, WC 2022 held
# out), the xT grid and the derived tables. Nothing here is committed: CI keeps the
# result in the repository's private Actions cache (ADR-003).
set -euo pipefail

uv run faa ingest                 # WC 2022: 64 matches with 360 frames
uv run faa xg build-data          # pooled training shots from the other competitions (slow)
uv run faa xg train
uv run faa xg score               # shots_enriched
uv run faa xt build-data
uv run faa xt fit                 # artifacts/xt/grid.json
uv run faa metrics build          # possessions, passes_enriched
ls -la data/analyst.duckdb artifacts/xt/grid.json
