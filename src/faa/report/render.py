"""Render a Report as one self-contained HTML file (charts and logo inlined)."""

from __future__ import annotations

import base64
import html
import json
from typing import Any

from faa.attribution import html_attribution
from faa.report.build import Report, Section
from faa.teams import flag_data_uri

RENDER_VERSION = 2  # bump when the page layout changes: cached pages are rebuilt

CSS = """
:root { --ink:#1d2330; --muted:#5b6474; --line:#e3e6ec; --bg:#ffffff; --panel:#f6f7f9;
        --home:#257de0; --away:#f47230; }
* { box-sizing: border-box; }
body { margin:0; background:var(--bg); color:var(--ink);
       font: 15px/1.5 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; }
main { max-width: 1040px; margin: 0 auto; padding: 24px 16px 48px; }
header { border-bottom: 1px solid var(--line); padding-bottom: 16px; margin-bottom: 24px; }
.meta { color: var(--muted); font-size: 13px; }
.score { display:flex; align-items:baseline; gap:16px; flex-wrap:wrap; margin:8px 0; }
.score .team { font-size: 26px; font-weight: 650; }
.score .home { color: var(--home); } .score .away { color: var(--away); }
.score .flag { height: 22px; width: auto; border-radius: 3px; box-shadow: 0 0 0 1px var(--line);
               align-self: center; }
.score .goals { font-size: 34px; font-weight: 700; font-variant-numeric: tabular-nums; }
.summary { background: var(--panel); border-radius: 8px; padding: 16px 18px; margin: 16px 0; }
.summary .label { font-size: 12px; color: var(--muted); text-transform: uppercase;
                  letter-spacing: .04em; margin-bottom: 4px; }
.keys { display:flex; flex-wrap:wrap; gap:8px; margin-top:12px; }
.keys span { background:#fff; border:1px solid var(--line); border-radius:999px;
             padding:2px 10px; font-size:13px; }
section { margin: 32px 0; }
h2 { font-size: 19px; margin: 0 0 12px; }
table { border-collapse: collapse; width: 100%; margin: 8px 0 16px; font-size: 14px; }
th, td { text-align: left; padding: 6px 8px; border-bottom: 1px solid var(--line); }
td { font-variant-numeric: tabular-nums; }
caption { text-align:left; color: var(--muted); font-size: 13px; padding-bottom: 4px; }
.charts { display:grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap:16px; }
figure { margin:0; } figure img { width:100%; height:auto; border:1px solid var(--line);
                                   border-radius:6px; }
figcaption { color: var(--muted); font-size: 13px; margin-top: 4px; }
details { color: var(--muted); font-size: 13px; }
details code { font-size: 12px; }
footer { border-top: 1px solid var(--line); margin-top: 40px; padding-top: 16px;
         display:flex; justify-content:space-between; flex-wrap:wrap; gap:12px;
         color: var(--muted); font-size: 12px; }
"""


def _e(v: Any) -> str:
    return html.escape("" if v is None else str(v))


def _table(t: dict[str, Any]) -> str:
    cap = f"<caption>{_e(t['caption'])}</caption>" if t.get("caption") else ""
    head = "".join(f"<th>{_e(c)}</th>" for c in t["columns"])
    body = "".join(
        "<tr>" + "".join(f"<td>{_e(v)}</td>" for v in row) + "</tr>" for row in t["rows"]
    )
    return f"<table>{cap}<thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def _section(s: Section) -> str:
    tables = "".join(_table(t) for t in s.tables)
    charts = "".join(
        f'<figure><img alt="{_e(c.title)}" src="data:image/png;base64,'
        f'{base64.b64encode(c.png).decode("ascii")}"></figure>'  # the title is in the image
        for c in s.charts
    )
    evidence = "".join(
        f"<li><code>{_e(ev.tool)}({_e(json.dumps(ev.params, ensure_ascii=False))})</code>: "
        f"{ev.n_event_ids} StatsBomb events</li>"
        for ev in s.evidence
    )
    return (
        f'<section id="{_e(s.id)}"><h2>{_e(s.title)}</h2>{tables}'
        + (f'<div class="charts">{charts}</div>' if charts else "")
        + f"<details><summary>Evidence ({len(s.evidence)} tool calls)</summary><ul>{evidence}</ul>"
        "</details></section>"
    )


def _flag(team: str) -> str:
    uri = flag_data_uri(team)
    return f'<img class="flag" src="{uri}" alt="" title="{_e(team)} flag">' if uri else ""


def render_html(report: Report) -> str:
    m = report.match
    home, away = m["home_team"], m["away_team"]
    n = report.narrative
    if n and n.text:
        keys = "".join(f"<span>{_e(k['label'])}: {_e(k['value'])}</span>" for k in n.key_numbers)
        summary = (
            '<div class="summary"><div class="label">Summary (written by '
            f"{_e(n.model)}, every number checked against the data)</div>"
            f'<p>{_e(n.text)}</p><div class="keys">{keys}</div></div>'
        )
    elif n:
        summary = f'<div class="summary"><div class="label">Summary</div><p>{_e(n.note)}</p></div>'
    else:
        summary = ""
    sections = "".join(_section(s) for s in report.sections)
    title = f"{home} {m['home_score']}-{m['away_score']} {away}"
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_e(title)} | Post-match report</title>
<meta name="faa-render" content="{RENDER_VERSION}"><style>{CSS}</style></head>
<body><main>
<header><div class="meta">FIFA World Cup 2022 · {_e(m["stage"])} · {_e(m["match_date"])} · {_e(m.get("stadium"))}</div>
<div class="score">{_flag(home)}<span class="team home">{_e(home)}</span>
<span class="goals">{_e(m["home_score"])}&ndash;{_e(m["away_score"])}</span>
<span class="team away">{_e(away)}</span>{_flag(away)}</div>
<div class="meta">Scores exclude penalty shootouts. Report built in {report.build_seconds:.1f} s.</div>
</header>
{summary}
{sections}
<footer><span>Every number comes from tested code over StatsBomb event data; the summary is checked by a verifier.</span>
{html_attribution()}</footer>
</main></body></html>
"""  # noqa: E501
