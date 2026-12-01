"""Report cache under data/reports: `<id>.html` plus `<id>.narrative.json`.

The summary is the only part that costs an LLM call, so it is stored on its own. When
the HTML layout changes (RENDER_VERSION), a cached page is rebuilt from the data and
the stored summary, at no cost (ADR-031).
"""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

from faa.report.build import Narrative, Report
from faa.report.render import RENDER_VERSION, render_html

_VERSION_TAG = f'<meta name="faa-render" content="{RENDER_VERSION}">'


def html_path(reports_dir: Path, match_id: int) -> Path:
    return reports_dir / f"{match_id}.html"


def narrative_path(reports_dir: Path, match_id: int) -> Path:
    return reports_dir / f"{match_id}.narrative.json"


def is_current(html: str) -> bool:
    return _VERSION_TAG in html


def load_narrative(reports_dir: Path, match_id: int) -> Narrative | None:
    path = narrative_path(reports_dir, match_id)
    if not path.is_file():
        return None
    return Narrative(**json.loads(path.read_text(encoding="utf-8")))


def save(report: Report, reports_dir: Path, match_id: int, out: Path | None = None) -> Path:
    """Write the page (to `out` or the cache) and, if there is one, the summary."""
    path = out or html_path(reports_dir, match_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_html(report), encoding="utf-8")
    if report.narrative is not None:
        n = narrative_path(reports_dir, match_id)
        n.parent.mkdir(parents=True, exist_ok=True)
        n.write_text(json.dumps(asdict(report.narrative), ensure_ascii=False, indent=1),
                     encoding="utf-8")  # fmt: skip
    return path
