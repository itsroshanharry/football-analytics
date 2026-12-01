"use client";

// The Report tab: pick a match right here (the header picker is far away), then the
// report loads behind a football flying at the viewer.

import { useEffect, useState } from "react";
import { type Match, reportUrl } from "@/lib/api";
import { Fixture } from "@/components/Flag";
import { MatchPicker } from "@/components/MatchPicker";

const QUICK = ["Final", "3rd Place Final", "Semi-finals"];
const MIN_SHOW_MS = 700; // one flight, so a cached report doesn't just flash

/** A plain football: a white ball with the classic pentagon pattern (no brand). */
export function Football({ size = 96 }: { size?: number }) {
  const pent = (cx: number, cy: number, r: number, rot: number) =>
    Array.from({ length: 5 }, (_, k) => {
      const a = ((rot + 72 * k - 90) * Math.PI) / 180;
      return `${(cx + r * Math.cos(a)).toFixed(2)},${(cy + r * Math.sin(a)).toFixed(2)}`;
    }).join(" ");
  const ring = Array.from({ length: 5 }, (_, k) => {
    const a = ((72 * k - 54) * Math.PI) / 180;
    return { x: 50 + 44 * Math.cos(a), y: 50 + 44 * Math.sin(a), rot: 72 * k + 36 };
  });
  const inner = Array.from({ length: 5 }, (_, k) => {
    const a = ((72 * k - 90) * Math.PI) / 180;
    return { x: 50 + 15 * Math.cos(a), y: 50 + 15 * Math.sin(a) };
  });
  return (
    <svg viewBox="0 0 100 100" width={size} height={size} aria-hidden>
      <defs>
        <clipPath id="ball-clip"><circle cx="50" cy="50" r="47" /></clipPath>
        <radialGradient id="ball-shade" cx="38%" cy="32%" r="75%">
          <stop offset="0%" stopColor="#ffffff" /><stop offset="100%" stopColor="#c9ced6" />
        </radialGradient>
      </defs>
      <circle cx="50" cy="50" r="47" fill="url(#ball-shade)" />
      <g clipPath="url(#ball-clip)" fill="#1d2330" stroke="#1d2330" strokeWidth="1.2">
        <polygon points={pent(50, 50, 15, 0)} />
        {ring.map((p, k) => <polygon key={k} points={pent(p.x, p.y, 14, p.rot)} />)}
        {inner.map((p, k) => (
          <line key={k} x1={p.x} y1={p.y} x2={50 + (ring[(k + 4) % 5].x - 50) * 0.7}
            y2={50 + (ring[(k + 4) % 5].y - 50) * 0.7} fill="none" />
        ))}
      </g>
      <circle cx="50" cy="50" r="47" fill="none" stroke="#1d2330" strokeWidth="2" />
    </svg>
  );
}

function ReportFrame({ match }: { match: Match }) {
  const [loaded, setLoaded] = useState(false);
  const [minDone, setMinDone] = useState(false);
  useEffect(() => {
    const t = setTimeout(() => setMinDone(true), MIN_SHOW_MS);
    return () => clearTimeout(t);
  }, []);
  const ready = loaded && minDone;
  return (
    <div className="report-frame">
      <iframe title="Post-match report" src={reportUrl(match.match_id)} onLoad={() => setLoaded(true)}
        style={{ visibility: ready ? "visible" : "hidden" }} />
      {!ready && (
        <div className="report-loading" role="status">
          <div className="ball-flight"><Football /></div>
          <div className="report-loading-text">
            Building the post-match report for{" "}
            <Fixture home={match.home_team} away={match.away_team}
              homeScore={match.home_score} awayScore={match.away_score} size={12} />
          </div>
        </div>
      )}
    </div>
  );
}

export function ReportPanel({ matches, match, onPick }: {
  matches: Match[]; match: Match | null; onPick: (id: number | null) => void;
}) {
  if (match) {
    return (
      <div className="report-view">
        <div className="report-bar">
          <MatchPicker matches={matches} value={match.match_id} onChange={onPick} />
          <a className="link" href={reportUrl(match.match_id)} target="_blank" rel="noopener noreferrer">
            Open in new tab ↗
          </a>
        </div>
        <ReportFrame key={match.match_id} match={match} />
      </div>
    );
  }
  const quick = matches.filter((m) => QUICK.includes(m.stage))
    .sort((a, b) => QUICK.indexOf(a.stage) - QUICK.indexOf(b.stage));
  return (
    <div className="report-pick">
      <p>Choose a match to see its post-match report: chances, passing, pressing, set pieces and top performers.</p>
      <MatchPicker matches={matches} value={null} onChange={onPick} />
      {quick.length > 0 && (
        <>
          <div className="meta" style={{ marginTop: 14 }}>Or jump to</div>
          <div className="report-quick">
            {quick.map((m) => (
              <button key={m.match_id} className="chip" onClick={() => onPick(m.match_id)}>
                <span className="meta">{m.stage}</span>{" "}
                <Fixture home={m.home_team} away={m.away_team} homeScore={m.home_score} awayScore={m.away_score} size={12} />
              </button>
            ))}
          </div>
        </>
      )}
    </div>
  );
}
