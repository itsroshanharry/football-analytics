"use client";

import { useState } from "react";
import { WithFlags } from "@/components/Flag";
import { type AgentEvent, type Answer, type EventRow, getEvidence } from "@/lib/api";

const STATUS: Record<Answer["status"], { label: string; tone: "ok" | "warn" | "bad" }> = {
  answered: { label: "Verified answer", tone: "ok" },
  premise_corrected: { label: "Premise corrected", tone: "ok" },
  refused: { label: "Out of scope", tone: "warn" },
  needs_clarification: { label: "Needs clarification", tone: "warn" },
  unverified: { label: "Withheld: could not verify", tone: "bad" },
  provider_error: { label: "Model provider error", tone: "bad" },
};

export function progressLine(e: AgentEvent): string | null {
  switch (e.type) {
    case "stage":
      return e.stage[0].toUpperCase() + e.stage.slice(1) + "…";
    case "plan":
      return `Plan (${e.category}): ${e.steps.length} step${e.steps.length === 1 ? "" : "s"}`;
    case "tool_call":
      return `Calling ${e.tool}`;
    case "tool_result":
      return e.ok ? `${e.tool}: ${e.n_event_ids} events` : `${e.tool} failed: ${e.error ?? ""}`;
    case "verifier":
      return e.ok ? "Verifier: every number checked" : "Verifier rejected a draft; rewriting";
    default:
      return null;
  }
}

export function Progress({ events }: { events: AgentEvent[] }) {
  const lines = events.map((e) => ({ text: progressLine(e), err: e.type === "tool_result" && !e.ok }));
  return (
    <ul className="progress">
      {lines.filter((l) => l.text).map((l, i) => (
        <li key={i} className={l.err ? "err" : undefined}>{l.text}</li>
      ))}
    </ul>
  );
}

export function AnswerCard({ answer, events }: { answer: Answer; events: AgentEvent[] }) {
  const [open, setOpen] = useState(false);
  const [rows, setRows] = useState<EventRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const status = STATUS[answer.status] ?? STATUS.answered;
  const ids = answer.evidence.flatMap((e) => e.event_ids);

  async function toggle() {
    setOpen(!open);
    if (!open && rows === null && ids.length) {
      try {
        setRows(await getEvidence(ids));
      } catch (e) {
        setError(String(e));
      }
    }
  }

  return (
    <div className="msg-bot">
      <div style={{ marginBottom: 6 }}>
        <span className={`badge ${status.tone}`}>{status.label}</span>
        <span className="meta">
          {answer.cached
            ? `Instant · cached answer, verified ${answer.cached_at ? new Date(answer.cached_at * 1000).toLocaleDateString() : "earlier"} · no LLM calls`
            : `${answer.latency_s.toFixed(1)} s · ${answer.llm_calls} LLM calls${answer.cost_usd != null ? ` · $${answer.cost_usd.toFixed(4)}` : ""}`}
        </span>
      </div>
      <p>{answer.answer}</p>
      {answer.key_numbers.length > 0 && (
        <div className="keys">
          {answer.key_numbers.map((k, i) => <span key={i}><WithFlags text={k.label} />: {k.value}</span>)}
        </div>
      )}
      {answer.evidence.length > 0 && (
        <button className="link" onClick={toggle}>{open ? "Hide evidence" : "Show evidence"}</button>
      )}
      {open && (
        <div className="evidence">
          <div><strong>How it was answered</strong></div>
          <Progress events={events} />
          <div><strong>Tool calls</strong></div>
          <ul>
            {answer.evidence.map((e, i) => (
              <li key={i}>
                <code>{e.tool}({JSON.stringify(e.arguments)})</code> · {e.n_event_ids} StatsBomb events
              </li>
            ))}
          </ul>
          {error && <div className="meta">Could not load events: {error}</div>}
          {rows && rows.length > 0 && (
            <>
              <div><strong>Events</strong> (first {rows.length} of {ids.length})</div>
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr><th>Minute</th><th>Type</th><th>Team</th><th>Player</th><th>Outcome</th><th>Pattern</th><th>Event ID</th></tr>
                  </thead>
                  <tbody>
                    {rows.map((r) => (
                      <tr key={r.id}>
                        <td>{r.clock_minute}&apos;</td><td>{r.type}</td><td>{r.team}</td>
                        <td>{r.player ?? ""}</td><td>{r.outcome ?? ""}</td><td>{r.play_pattern ?? ""}</td>
                        <td><code>{r.id.slice(0, 8)}</code></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </div>
      )}
    </div>
  );
}
