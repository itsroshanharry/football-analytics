"""Exact-match answer cache for the chat (ADR-033).

Read-through: a question is looked up by its normalized text before the agent runs.
Write-on-success: an answer is stored only if the verifier passed it. Because the data
is fixed (WC 2022), a verified answer stays correct until the code, prompts, model or
database change; every entry carries a fingerprint of those, and entries with another
fingerprint are never served (and are pruned on start).

Not semantic: "Who pressed more in the final?" and "...in the semi-final?" are
different questions with different numbers, and a similarity match would serve
unverified numbers for the wrong match.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import time
import unicodedata
from pathlib import Path
from typing import Any

CACHEABLE = {"answered", "premise_corrected"}
# What an answer depends on: change any of these and old answers stop matching.
FINGERPRINT_PACKAGES = ("agent", "tools", "metrics", "models", "llm")


_QUOTES = {0x2018: "'", 0x2019: "'", 0x201C: '"', 0x201D: '"'}  # curly to straight


def normalize(question: str) -> str:
    """Case, spacing, curly quotes and trailing punctuation don't change the question."""
    q = unicodedata.normalize("NFKC", question).lower()
    q = q.translate(_QUOTES)
    q = re.sub(r"\s+", " ", q).strip()
    return q.rstrip(" ?!.")


def fingerprint(src_root: Path, db_path: Path, model_specs: str) -> str:
    """A hash of the code and prompts the answer came from, the model chain and the
    database (size and modification time)."""
    h = hashlib.sha256(model_specs.encode())
    for pkg in FINGERPRINT_PACKAGES:
        for f in sorted((src_root / pkg).rglob("*")):
            if f.is_file() and f.suffix in {".py", ".md", ".json"}:
                h.update(f.relative_to(src_root).as_posix().encode())
                h.update(f.read_bytes())
    if db_path.is_file():
        st = db_path.stat()
        h.update(f"{st.st_size}:{st.st_mtime_ns}".encode())
    return h.hexdigest()[:16]


class AnswerCache:
    """The cache. `path=None` keeps it in memory (tests)."""

    def __init__(self, path: Path | None, version: str) -> None:
        self.version = version
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path) if path else ":memory:", check_same_thread=False)
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS answers (key TEXT PRIMARY KEY, version TEXT NOT NULL,"
            " answer TEXT NOT NULL, events TEXT NOT NULL, created REAL NOT NULL,"
            " hits INTEGER NOT NULL DEFAULT 0)"
        )
        self.db.execute("DELETE FROM answers WHERE version != ?", [version])
        self.db.commit()

    @staticmethod
    def key(question: str, match_id: int | None = None) -> str:
        return normalize(question) + (f"|match={match_id}" if match_id is not None else "")

    def has(self, question: str, match_id: int | None = None) -> bool:
        row = self.db.execute("SELECT 1 FROM answers WHERE key = ? AND version = ?",
                              [self.key(question, match_id), self.version]).fetchone()  # fmt: skip
        return row is not None

    def get(self, question: str, match_id: int | None = None) -> dict[str, Any] | None:
        k = self.key(question, match_id)
        row = self.db.execute(
            "SELECT answer, events, created FROM answers WHERE key = ? AND version = ?",
            [k, self.version],
        ).fetchone()
        if row is None:
            return None
        self.db.execute("UPDATE answers SET hits = hits + 1 WHERE key = ?", [k])
        self.db.commit()
        return {"answer": json.loads(row[0]), "events": json.loads(row[1]), "created": row[2]}

    def put(
        self,
        question: str,
        answer: dict[str, Any],
        events: list[dict[str, Any]],
        match_id: int | None = None,
    ) -> bool:
        """Store a verified answer; anything else (refusals, clarifications, withheld or
        failed answers) is not cached. Returns whether it was stored."""
        if not answer.get("verified") or answer.get("status") not in CACHEABLE:
            return False
        self.db.execute(
            "INSERT OR REPLACE INTO answers (key, version, answer, events, created, hits)"
            " VALUES (?, ?, ?, ?, ?, 0)",
            [self.key(question, match_id), self.version, json.dumps(answer),
             json.dumps(events), time.time()],
        )  # fmt: skip
        self.db.commit()
        return True

    def stats(self) -> dict[str, int]:
        n, hits = self.db.execute("SELECT count(*), COALESCE(sum(hits), 0) FROM answers").fetchone()
        return {"answers": int(n), "hits": int(hits)}
