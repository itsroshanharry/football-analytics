"use client";

// Animates a moment from the event data: the ball travels along each pass, carry and
// shot of the build-up; then the players' positions at the shot fade in, and the goal
// (or save) is marked. No video: every point is a StatsBomb coordinate.

import { useEffect, useRef, useState } from "react";
import type { Moment, MomentStep } from "@/lib/api";
import { PitchLines } from "@/components/Pitch";

/** A ring that contrasts the fill: dark around white shirts, white around the rest. */
export function ring(fill: string): string {
  const m = /^#([0-9a-f]{6})$/i.exec(fill);
  if (!m) return "#fff";
  const n = parseInt(m[1], 16);
  const lum = (0.299 * (n >> 16) + 0.587 * ((n >> 8) & 255) + 0.114 * (n & 255)) / 255;
  return lum > 0.7 ? "#111" : "#fff";
}

function stepDuration(s: MomentStep): number {
  const d = Math.hypot(s.end_x - s.x, s.end_y - s.y);
  const base = s.type === "Shot" ? 0.55 : s.type === "Carry" ? 0.9 : 0.6;
  return Math.min(1.4, base + d / 70);
}

export function useReducedMotion(): boolean {
  const [reduced, setReduced] = useState(false);
  useEffect(() => {
    const q = window.matchMedia("(prefers-reduced-motion: reduce)");
    setReduced(q.matches);
    const on = () => setReduced(q.matches);
    q.addEventListener("change", on);
    return () => q.removeEventListener("change", on);
  }, []);
  return reduced;
}

/** Seconds since `playing` became true (or `total` when reduced motion is on). */
function useClock(playing: boolean, total: number, loop: boolean, reduced: boolean): number {
  const [t, setT] = useState(reduced || !playing ? total + 1 : 0);
  const start = useRef<number | null>(null);
  useEffect(() => {
    // Not playing: show the finished move as a still (a thumbnail of the moment).
    if (reduced || !playing) { setT(total + 1); return; }
    let raf = 0;
    start.current = null;
    const tick = (now: number) => {
      if (start.current === null) start.current = now;
      let s = (now - start.current) / 1000;
      if (loop) s = s % (total + 1.6);
      setT(s);
      if (loop || s < total + 1.6) raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [playing, total, loop, reduced]);
  return t;
}

export function Replay({
  moment,
  playing = true,
  loop = false,
  zoom = false,
  labels = true,
}: {
  moment: Moment;
  playing?: boolean;
  loop?: boolean;
  zoom?: boolean; // frame the final third instead of the whole pitch
  labels?: boolean;
}) {
  const reduced = useReducedMotion();
  const durations = moment.steps.map(stepDuration);
  const total = durations.reduce((a, b) => a + b, 0);
  const t = useClock(playing, total, loop, reduced);

  // Where is the ball now, and which steps are done?
  let acc = 0;
  let i = 0;
  for (; i < durations.length && acc + durations[i] <= t; i++) acc += durations[i];
  const finished = i >= moment.steps.length;
  const step = moment.steps[Math.min(i, moment.steps.length - 1)];
  const p = finished ? 1 : Math.min(1, (t - acc) / durations[i]);
  const ease = p < 0.5 ? 2 * p * p : 1 - (-2 * p + 2) ** 2 / 2;
  const ball = step
    ? { x: step.x + (step.end_x - step.x) * ease, y: step.y + (step.end_y - step.y) * ease }
    : { x: 60, y: 40 };
  const done = moment.steps.slice(0, finished ? moment.steps.length : i);
  const after = finished ? Math.min(1, (t - total) / 0.5) : 0;
  const goal = moment.outcome === "Goal";
  const viewBox = zoom ? "78 8 46 64" : "-3 -3 126 86";
  // Kit colours chosen server-side to stay apart from each other and the pitch.
  const ATTACK = moment.colors?.attack ?? "var(--attack)";
  const DEFEND = moment.colors?.defend ?? "var(--defend)";
  const KEEPER = moment.colors?.keeper ?? "var(--keeper)";

  return (
    <svg viewBox={viewBox} className="replay" role="img"
      aria-label={`${moment.title}: replay of ${moment.steps.length} events from StatsBomb data`}>
      <PitchLines />
      {/* the build-up so far */}
      {done.map((s, k) => (
        <g key={k}>
          {/* a halo so dark kits (France navy) still read on the grass */}
          {s.type !== "Shot" && ring(ATTACK) === "#fff" && (
            <line x1={s.x} y1={s.y} x2={s.end_x} y2={s.end_y} stroke="rgba(255,255,255,.55)"
              strokeWidth={0.95} strokeDasharray={s.type === "Carry" ? "1 1" : undefined} />
          )}
          <line x1={s.x} y1={s.y} x2={s.end_x} y2={s.end_y}
            stroke={s.type === "Shot" ? "var(--shot)" : ATTACK}
            strokeWidth={s.type === "Shot" ? 0.7 : 0.5}
            strokeDasharray={s.type === "Carry" ? "1 1" : undefined}
            opacity={s.type === "Shot" ? 1 : 0.9} />
        </g>
      ))}
      {/* the player on the ball */}
      {step && !finished && (
        <g>
          <circle cx={step.x} cy={step.y} r={1.6} fill={ATTACK} stroke={ring(ATTACK)} strokeWidth={0.3} />
          {labels && (
            <text x={step.x} y={step.y - 2.6} className="replay-label" textAnchor="middle">{step.player}</text>
          )}
        </g>
      )}
      {/* positions at the shot */}
      {finished && moment.frame.map((f, k) => (
        <circle key={k} cx={f.x} cy={f.y} r={f.actor ? 1.7 : 1.4}
          fill={f.teammate ? ATTACK : f.keeper ? KEEPER : DEFEND}
          stroke={ring(f.teammate ? ATTACK : f.keeper ? KEEPER : DEFEND)} strokeWidth={0.25} opacity={after} />
      ))}
      {/* the ball */}
      <circle cx={ball.x} cy={ball.y} r={0.9} fill="#fff" stroke="#111" strokeWidth={0.2} />
      {/* goal flash */}
      {finished && goal && (
        <g opacity={after}>
          <rect x={120} y={36} width={2.4} height={8} fill="var(--shot)" opacity={0.85} className="net-ripple" />
          <text x={zoom ? 101 : 100} y={zoom ? 14 : 12} className="replay-banner" textAnchor="middle">GOAL</text>
        </g>
      )}
      {finished && !goal && (
        <text x={zoom ? 101 : 100} y={zoom ? 14 : 12} className="replay-banner" textAnchor="middle" opacity={after}>
          {moment.outcome.toUpperCase()}
        </text>
      )}
    </svg>
  );
}
