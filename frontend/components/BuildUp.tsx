"use client";

// The agent's progress as a passing move: kick-off at the plan, a pass up the pitch for
// each tool call, a shot when the answer is written, and a goal when the verifier
// approves it. A rejected draft is played back for another attempt.

import type { AgentEvent } from "@/lib/api";
import { PitchLines } from "@/components/Pitch";

type Spot = { x: number; y: number; label: string; kind: "kick" | "pass" | "shot" | "back" | "goal" | "fail" };

const LANES = [28, 52, 34, 58, 30, 50];

export function spots(events: AgentEvent[]): Spot[] {
  const out: Spot[] = [{ x: 18, y: 40, label: "kick-off: your question", kind: "kick" }];
  let calls = 0;
  for (const e of events) {
    if (e.type === "plan") out.push({ x: 30, y: 40, label: `plan: ${e.category}`, kind: "pass" });
    if (e.type === "tool_call") {
      calls += 1;
      out.push({ x: Math.min(92, 38 + calls * 11), y: LANES[calls % LANES.length], label: e.tool, kind: "pass" });
    }
    if (e.type === "tool_result" && !e.ok) {
      const last = out[out.length - 1];
      out.push({ x: Math.max(30, last.x - 12), y: last.y, label: `${e.tool} failed, retrying`, kind: "fail" });
    }
    if (e.type === "stage" && e.stage === "writing the answer") out.push({ x: 104, y: 40, label: "composing", kind: "shot" });
    if (e.type === "verifier") {
      out.push(e.ok
        ? { x: 120, y: 40, label: "verified: goal", kind: "goal" }
        : { x: 84, y: 40, label: "verifier sent it back", kind: "back" });
    }
  }
  return out;
}

export function BuildUp({ events }: { events: AgentEvent[] }) {
  const s = spots(events);
  const ball = s[s.length - 1];
  const scored = ball.kind === "goal";
  return (
    <div className="buildup">
      <svg viewBox="-3 -3 126 86" role="img" aria-label={`Agent progress: ${ball.label}`}>
        <PitchLines />
        {s.slice(1).map((p, i) => {
          const a = s[i];
          return (
            <line key={i} x1={a.x} y1={a.y} x2={p.x} y2={p.y}
              stroke={p.kind === "back" || p.kind === "fail" ? "var(--defend)" : p.kind === "goal" || p.kind === "shot" ? "var(--shot)" : "var(--attack)"}
              strokeWidth={p.kind === "goal" ? 0.9 : 0.6} strokeDasharray={p.kind === "back" ? "1.5 1" : undefined}
              className="buildup-line" />
          );
        })}
        {s.slice(0, -1).map((p, i) => (
          <circle key={i} cx={p.x} cy={p.y} r={1.6} fill="var(--attack)" stroke="#fff" strokeWidth={0.3} />
        ))}
        <g className="buildup-ball" style={{ transform: `translate(${ball.x}px, ${ball.y}px)` }}>
          <circle r={1.3} fill="#fff" stroke="#111" strokeWidth={0.25} />
        </g>
        {scored && <rect x={120} y={36} width={2.4} height={8} fill="var(--shot)" className="net-ripple" />}
        <text x={ball.x > 90 ? 90 : ball.x} y={ball.y - 4} className="replay-label buildup-label"
          textAnchor="middle">{ball.label}</text>
      </svg>
    </div>
  );
}
