"use client";

// The opening: the final's winning penalty, replayed from StatsBomb data. The ball
// flies in, the team converges on the scorer, then the camera pulls back and the
// overlay fades into the app. Once per session; skippable; off for reduced motion.

import { useEffect, useMemo, useRef, useState } from "react";
import type { Moment } from "@/lib/api";
import { PitchLines } from "@/components/Pitch";
import { ring, useReducedMotion } from "@/components/Replay";
import { Fixture, Flag } from "@/components/Flag";
import { useTeams } from "@/lib/teams";

const SEEN_KEY = "faa-intro-seen";
const T = { shot: 0.9, shotEnd: 1.55, huddle: 1.9, out: 3.9, end: 4.8 }; // seconds
const CONFETTI = ["#75aadb", "#ffffff", "#f6b40e"]; // until the team table loads

function ease(p: number): number {
  const c = Math.max(0, Math.min(1, p));
  return c < 0.5 ? 2 * c * c : 1 - (-2 * c + 2) ** 2 / 2;
}

export function Intro({ moment, onDone }: { moment: Moment | null; onDone: () => void }) {
  const reduced = useReducedMotion();
  const teams = useTeams();
  const [t, setT] = useState(0);
  const finished = useRef(false);

  const finish = () => {
    if (finished.current) return;
    finished.current = true;
    try { sessionStorage.setItem(SEEN_KEY, "1"); } catch { /* private mode */ }
    onDone();
  };

  useEffect(() => {
    let seen = false;
    try { seen = sessionStorage.getItem(SEEN_KEY) === "1"; } catch { /* ignore */ }
    if (seen || reduced) { finish(); return; }
    if (!moment) return;
    let raf = 0;
    let start: number | null = null;
    const tick = (now: number) => {
      if (start === null) start = now;
      const s = (now - start) / 1000;
      setT(s);
      if (s < T.end) raf = requestAnimationFrame(tick);
      else finish();
    };
    raf = requestAnimationFrame(tick);
    const key = (e: KeyboardEvent) => { if (e.key === "Escape" || e.key === "Enter") finish(); };
    window.addEventListener("keydown", key);
    return () => { cancelAnimationFrame(raf); window.removeEventListener("keydown", key); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [moment, reduced]);

  // Ten teammates start spread around the box and run to the scorer.
  const runners = useMemo(
    () => Array.from({ length: 10 }, (_, i) => {
      const a = (i / 10) * Math.PI + Math.PI / 2;
      return { x: 96 + 14 * Math.cos(a), y: 40 + 30 * Math.sin(a), delay: (i % 4) * 0.07 };
    }),
    [],
  );
  const confetti = useMemo(
    () => Array.from({ length: 70 }, (_, i) => ({
      left: (i * 37) % 100, delay: (i % 10) * 0.12, dur: 1.8 + (i % 7) * 0.25,
      shade: i, rot: (i * 53) % 360,
    })),
    [],
  );

  if (finished.current) return null;
  if (!moment) {
    return (
      <div className="intro" onClick={finish} role="dialog" aria-label="Loading">
        <button className="intro-skip" onClick={(e) => { e.stopPropagation(); finish(); }}>Skip</button>
      </div>
    );
  }
  const shot = moment.steps[moment.steps.length - 1];
  const keeper = moment.frame.find((f) => f.keeper) ?? { x: 119.5, y: 40 };
  const pShot = ease((t - T.shot) / (T.shotEnd - T.shot));
  const ball = { x: shot.x + (shot.end_x - shot.x) * pShot, y: shot.y + (shot.end_y - shot.y) * pShot };
  const dive = (shot.end_y >= 40 ? -1 : 1) * 4 * ease((t - T.shot - 0.1) / 0.5); // the wrong way
  const scored = t >= T.shotEnd;
  const pHuddle = ease((t - T.huddle) / 1.1);
  const pOut = ease((t - T.out) / (T.end - T.out));
  const score = moment.shootout;
  const winner = score ? Object.entries(score).sort((a, b) => b[1] - a[1])[0] : null;
  const loser = score ? Object.entries(score).sort((a, b) => a[1] - b[1])[0] : null;
  const palette = (winner && teams[winner[0]]?.flag_colors) || CONFETTI;
  const kit = moment.colors?.attack ?? "var(--attack)";
  const keeperKit = moment.colors?.keeper ?? "var(--keeper)";
  // Camera: tight on the box, then pull back to the whole pitch.
  const vb = {
    x: 70 - 73 * pOut, y: 6 - 9 * pOut, w: 56 + 70 * pOut, h: 68 + 18 * pOut,
  };

  return (
    <div className="intro" style={{ opacity: 1 - pOut, transform: `scale(${1 + 0.06 * (1 - pOut)})` }}
      onClick={finish} role="dialog" aria-label="Intro: the winning penalty of the 2022 final">
      <svg viewBox={`${vb.x} ${vb.y} ${vb.w} ${vb.h}`} className="intro-pitch" preserveAspectRatio="xMidYMid slice">
        <PitchLines />
        <circle cx={keeper.x} cy={keeper.y + dive} r={1.1} fill={keeperKit} stroke={ring(keeperKit)} strokeWidth={0.25} />
        {runners.map((r, i) => {
          const p = ease((t - T.huddle - r.delay) / 1.0);
          const tx = shot.x + Math.cos(i) * 1.4;
          const ty = shot.y + Math.sin(i) * 1.4;
          return (
            <circle key={i} cx={r.x + (tx - r.x) * p} cy={r.y + (ty - r.y) * p} r={1.0}
              fill={kit} stroke={ring(kit)} strokeWidth={0.2} opacity={pHuddle > 0 ? 1 : 0} />
          );
        })}
        <circle cx={shot.x} cy={shot.y} r={1.15} fill={kit} stroke={ring(kit)} strokeWidth={0.25} />
        <circle cx={ball.x} cy={ball.y} r={0.55} fill="#fff" stroke="#111" strokeWidth={0.15} />
        {scored && <rect x={120} y={36} width={2.4} height={8} fill="var(--shot)" className="net-ripple" />}
      </svg>
      {scored && (
        <div className="confetti" aria-hidden>
          {confetti.map((c, i) => (
            <i key={i} style={{ left: `${c.left}%`, background: palette[c.shade % palette.length], animationDelay: `${c.delay}s`,
              animationDuration: `${c.dur}s`, transform: `rotate(${c.rot}deg)` }} />
          ))}
        </div>
      )}
      <div className="intro-caption" style={{ opacity: Math.min(1, t / 0.6) }}>
        <div className="intro-fixture">
          <Fixture home={moment.home_team} away={moment.away_team}
            homeScore={moment.home_score} awayScore={moment.away_score} size={18} />
        </div>
        <div className="intro-kicker">{moment.stage} · {moment.stadium ?? ""} · {moment.date}</div>
        {!scored && <div className="intro-title">Penalty shootout. {moment.player} steps up.</div>}
        {scored && (
          <div className="intro-title">
            {moment.player} scores.{" "}
            {winner && loser && (
              <span className="intro-winner">
                <Flag team={winner[0]} size={30} />{winner[0]} win {winner[1]}–{loser[1]} on penalties.
              </span>
            )}
          </div>
        )}
        <div className="intro-source">Replayed from StatsBomb event data · Data: StatsBomb</div>
      </div>
      <button className="intro-skip" onClick={(e) => { e.stopPropagation(); finish(); }}>Skip</button>
    </div>
  );
}
