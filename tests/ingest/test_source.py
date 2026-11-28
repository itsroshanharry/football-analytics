import gzip
import json
from pathlib import Path

import httpx
import pytest

from faa.ingest.source import NotFoundError, OpenData


def _client(handler: object) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))  # type: ignore[arg-type]


def test_get_caches_gzip_and_reuses_it(tmp_path: Path) -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(200, content=json.dumps([{"match_id": 1}]).encode())

    src = OpenData("https://x/data", cache_dir=tmp_path, client=_client(handler))
    assert src.matches(43, 106) == [{"match_id": 1}]
    assert src.matches(43, 106) == [{"match_id": 1}]
    assert calls == ["/data/matches/43/106.json"]  # second read came from the cache
    assert (tmp_path / "matches/43/106.json.gz").exists()


def test_missing_360_returns_empty_and_404_raises(tmp_path: Path) -> None:
    src = OpenData("https://x", client=_client(lambda r: httpx.Response(404)))
    assert src.frames(123) == []
    with pytest.raises(NotFoundError):
        src.events(123)


def test_retries_server_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("faa.ingest.source.time.sleep", lambda s: None)
    replies = iter([httpx.Response(503), httpx.Response(429), httpx.Response(200, content=b"[]")])
    src = OpenData("https://x", client=_client(lambda r: next(replies)), retries=3)
    assert src.lineups(1) == []


def test_truncated_body_is_retried_and_never_cached(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("faa.ingest.source.time.sleep", lambda s: None)
    replies = iter(
        [httpx.Response(200, content=b'[{"a": 1}, {"b"'), httpx.Response(200, content=b"[]")]
    )
    src = OpenData("https://x", cache_dir=tmp_path, client=_client(lambda r: next(replies)))
    assert src.frames(7) == []
    with gzip.open(tmp_path / "three-sixty/7.json.gz", "rb") as f:
        assert f.read() == b"[]"
    always_bad = OpenData(
        "https://x", client=_client(lambda r: httpx.Response(200, content=b"[")), retries=1
    )
    with pytest.raises(json.JSONDecodeError):
        always_bad.events(1)


def test_gives_up_after_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("faa.ingest.source.time.sleep", lambda s: None)
    src = OpenData("https://x", client=_client(lambda r: httpx.Response(500)), retries=1)
    with pytest.raises(httpx.HTTPStatusError):
        src.events(1)
