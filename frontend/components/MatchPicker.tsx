"use client";

// The match selector: a searchable listbox with flags, grouped by stage. A native
// <select> can't show images, hence the custom control (keyboard: arrows, Enter, Esc).

import { useEffect, useId, useMemo, useRef, useState } from "react";
import type { Match } from "@/lib/api";
import { Fixture } from "@/components/Flag";

const STAGES = ["Final", "3rd Place Final", "Semi-finals", "Quarter-finals", "Round of 16", "Group Stage"];
type Row = { id: number | null; match: Match | null };

export function MatchPicker({ matches, value, onChange, large = false }: {
  matches: Match[]; value: number | null; onChange: (id: number | null) => void; large?: boolean;
}) {
  const uid = useId(); // two pickers can be on the page (chat and report)
  const optId = (i: number) => `${uid}-opt-${i}`;
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const root = useRef<HTMLDivElement | null>(null);
  const input = useRef<HTMLInputElement | null>(null);
  const current = matches.find((m) => m.match_id === value) ?? null;

  // Rows in display order: "all matches", then each stage, latest first.
  const groups = useMemo(() => {
    const q = query.trim().toLowerCase();
    const hit = (m: Match) => !q || `${m.home_team} ${m.away_team} ${m.stage} ${m.match_date}`.toLowerCase().includes(q);
    return STAGES.map((stage) => ({
      stage,
      rows: matches.filter((m) => m.stage === stage && hit(m))
        .sort((a, b) => b.match_date.localeCompare(a.match_date))
        .map((m) => ({ id: m.match_id, match: m }) as Row),
    })).filter((g) => g.rows.length);
  }, [matches, query]);
  const rows: Row[] = useMemo(
    () => [...(query.trim() ? [] : [{ id: null, match: null }]), ...groups.flatMap((g) => g.rows)],
    [groups, query],
  );

  useEffect(() => {
    if (!open) return;
    setActive(Math.max(0, rows.findIndex((r) => r.id === value)));
    input.current?.focus();
    const away = (e: MouseEvent) => { if (!root.current?.contains(e.target as Node)) setOpen(false); };
    document.addEventListener("mousedown", away);
    return () => document.removeEventListener("mousedown", away);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);
  useEffect(() => { setActive(0); }, [query]);
  useEffect(() => {
    document.getElementById(optId(active))?.scrollIntoView({ block: "nearest" });
  }, [active]);

  function pick(r: Row | undefined) {
    if (!r) return;
    onChange(r.id);
    setOpen(false);
    setQuery("");
  }

  function key(e: React.KeyboardEvent) {
    if (e.key === "ArrowDown") { e.preventDefault(); setActive((a) => Math.min(rows.length - 1, a + 1)); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setActive((a) => Math.max(0, a - 1)); }
    else if (e.key === "Enter") { e.preventDefault(); pick(rows[active]); }
    else if (e.key === "Escape") { e.preventDefault(); setOpen(false); }
  }

  let n = -1; // running option index across the groups
  const option = (r: Row, label: React.ReactNode) => {
    n += 1;
    const i = n;
    return (
      <li key={r.id ?? "all"} id={optId(i)} role="option" aria-selected={r.id === value}
        className={`picker-opt${i === active ? " active" : ""}${r.id === value ? " selected" : ""}`}
        onMouseEnter={() => setActive(i)} onMouseDown={(e) => { e.preventDefault(); pick(r); }}>
        {label}
      </li>
    );
  };

  return (
    <div className={`picker${large ? " large" : ""}`} ref={root}>
      <button type="button" className="picker-button" aria-haspopup="listbox" aria-expanded={open}
        aria-label={current ? `Match: ${current.home_team} v ${current.away_team}` : "Match: all of FIFA World Cup 2022"}
        onClick={() => setOpen(!open)}>
        {current ? (
          <>
            <Fixture home={current.home_team} away={current.away_team}
              homeScore={current.home_score} awayScore={current.away_score} size={large ? 18 : 14} />
            {!large && <span className="meta">{current.stage}</span>}
          </>
        ) : <span>All of FIFA World Cup 2022</span>}
        <span aria-hidden className="picker-caret">▾</span>
      </button>
      {open && (
        <div className="picker-pop">
          <input ref={input} className="picker-search" placeholder="Search a team or stage…"
            role="combobox" aria-expanded aria-controls={`${uid}-list`} aria-autocomplete="list"
            aria-activedescendant={optId(active)}
            value={query} onChange={(e) => setQuery(e.target.value)} onKeyDown={key} />
          <ul id={`${uid}-list`} role="listbox" aria-label="Matches" className="picker-list">
            {!query.trim() && option({ id: null, match: null }, <span>All of FIFA World Cup 2022</span>)}
            {groups.map((g) => (
              <li key={g.stage} role="presentation">
                <div className="picker-stage">{g.stage}</div>
                <ul role="group" aria-label={g.stage}>
                  {g.rows.map((r) => option(r, (
                    <>
                      <Fixture home={r.match!.home_team} away={r.match!.away_team}
                        homeScore={r.match!.home_score} awayScore={r.match!.away_score} />
                      <span className="meta">{r.match!.match_date}</span>
                    </>
                  )))}
                </ul>
              </li>
            ))}
            {!rows.length && <li className="meta picker-empty">No match found</li>}
          </ul>
        </div>
      )}
    </div>
  );
}
