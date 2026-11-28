"""Read StatsBomb open data JSON over HTTP, with an optional gzip cache on disk.

We read the raw JSON files directly (the same files statsbombpy reads) to control
caching, retries and concurrency, and to keep memory low. The repository moved from
statsbomb/open-data to hudl/open-data; the base URL is configurable.
"""

from __future__ import annotations

import gzip
import json
import time
from pathlib import Path
from typing import Any

import httpx

OPEN_DATA_BASE_URL = "https://raw.githubusercontent.com/hudl/open-data/master/data"


class NotFoundError(LookupError):
    """The requested file does not exist in the open data (e.g. no 360 for a match)."""


class OpenData:
    """Thread-safe reader. With `cache_dir`, each file is fetched once and stored as
    `<cache_dir>/<path>.gz`, so re-ingesting works offline."""

    def __init__(
        self,
        base_url: str = OPEN_DATA_BASE_URL,
        cache_dir: Path | None = None,
        *,
        retries: int = 3,
        timeout_s: float = 120.0,
        client: httpx.Client | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.cache_dir = cache_dir
        self.retries = retries
        self._client = client or httpx.Client(timeout=timeout_s, follow_redirects=True)

    def get(self, path: str) -> Any:
        """Parsed JSON for `path` (e.g. "events/3869685.json")."""
        cached = self.cache_dir / f"{path}.gz" if self.cache_dir else None
        if cached and cached.exists():
            with gzip.open(cached, "rb") as f:
                return json.loads(f.read())
        # A dropped connection can deliver a truncated body with status 200, so a
        # download only counts once it parses; corrupt files never reach the cache.
        for attempt in range(self.retries + 1):
            body = self._download(path)
            try:
                data = json.loads(body)
                break
            except json.JSONDecodeError:
                if attempt == self.retries:
                    raise
                time.sleep(2**attempt)
        if cached:
            cached.parent.mkdir(parents=True, exist_ok=True)
            tmp = cached.with_suffix(".tmp")
            tmp.write_bytes(gzip.compress(body))
            tmp.replace(cached)  # atomic: no half-written cache files
        return data

    def _download(self, path: str) -> bytes:
        url = f"{self.base_url}/{path}"
        for attempt in range(self.retries + 1):
            try:
                resp = self._client.get(url)
            except httpx.TransportError:
                if attempt == self.retries:
                    raise
            else:
                if resp.status_code == 404:
                    raise NotFoundError(path)
                if resp.status_code < 500 and resp.status_code != 429:
                    resp.raise_for_status()
                    return resp.content
                if attempt == self.retries:
                    resp.raise_for_status()
            time.sleep(2**attempt)  # back off on 429/5xx/network errors
        raise AssertionError("unreachable")

    # --- the files we use ---------------------------------------------------------

    def competitions(self) -> list[dict[str, Any]]:
        data: list[dict[str, Any]] = self.get("competitions.json")
        return data

    def matches(self, competition_id: int, season_id: int) -> list[dict[str, Any]]:
        data: list[dict[str, Any]] = self.get(f"matches/{competition_id}/{season_id}.json")
        return data

    def events(self, match_id: int) -> list[dict[str, Any]]:
        data: list[dict[str, Any]] = self.get(f"events/{match_id}.json")
        return data

    def lineups(self, match_id: int) -> list[dict[str, Any]]:
        data: list[dict[str, Any]] = self.get(f"lineups/{match_id}.json")
        return data

    def frames(self, match_id: int) -> list[dict[str, Any]]:
        """360 freeze frames, or [] when the match has none."""
        try:
            data: list[dict[str, Any]] = self.get(f"three-sixty/{match_id}.json")
        except NotFoundError:
            return []
        return data
