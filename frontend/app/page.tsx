"use client";

import { useEffect, useRef, useState } from "react";
import { AnswerCard, Progress } from "@/components/AnswerCard";
import { BuildUp } from "@/components/BuildUp";
import { Fixture } from "@/components/Flag";
import { Intro } from "@/components/Intro";
import { MatchPicker } from "@/components/MatchPicker";
import { MomentsReel } from "@/components/MomentsReel";
import {
  type AgentEvent, type Answer, type Match, type Moment, type Usage,
  chartUrl, chatSocket, getMatches, getMoments, getUsage, reportUrl,
} from "@/lib/api";

type Turn = { id: number; question: string; events: AgentEvent[]; answer?: Answer; error?: string; limit?: string };

const EXAMPLES = [
  "Who pressed more intensely in the final, by PPDA?",
  "Which team pressed most intensely across the whole World Cup?",
  "Show me France's pass network in the final.",
  "Why did Mbappé score four goals in the final?",
];

export default function Home() {
  const [matches, setMatches] = useState<Match[]>([]);
  const [matchId, setMatchId] = useState<number | null>(null);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [tab, setTab] = useState<"charts" | "report">("charts");
  const [apiError, setApiError] = useState<string | null>(null);
  const [moments, setMoments] = useState<Moment[]>([]);
  const [intro, setIntro] = useState(true);
  const [usage, setUsage] = useState<Usage | null>(null);
  const ws = useRef<WebSocket | null>(null);
  const bottom = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    getMatches().then(setMatches).catch((e) => setApiError(`Backend not reachable: ${e}`));
    getMoments().then(setMoments).catch(() => setIntro(false));
    getUsage().then(setUsage);
    return () => ws.current?.close();
  }, []);
  useEffect(() => {
    bottom.current?.scrollIntoView({ behavior: "smooth" });  // braces: an effect may only return a cleanup
  }, [turns]);

  const charts = turns.flatMap((t) => t.answer?.charts ?? []);
  const match = matches.find((m) => m.match_id === matchId) ?? null;

  function update(id: number, f: (t: Turn) => Turn) {
    setTurns((ts) => ts.map((t) => (t.id === id ? f(t) : t)));
  }

  function socket(): Promise<WebSocket> {
    if (ws.current && ws.current.readyState === WebSocket.OPEN) return Promise.resolve(ws.current);
    return new Promise((resolve, reject) => {
      const s = chatSocket();
      s.onopen = () => resolve(s);
      s.onerror = () => reject(new Error("WebSocket failed: is `uv run faa api serve` running?"));
      ws.current = s;
    });
  }

  async function ask(question: string, forMatch: number | null = matchId) {
    const q = question.trim();
    if (!q || busy) return;
    const id = Date.now();
    setTurns((ts) => [...ts, { id, question: q, events: [] }]);
    setInput("");
    setBusy(true);
    try {
      const s = await socket();
      s.onmessage = (m) => {
        const e = JSON.parse(m.data) as AgentEvent;
        if (e.type === "answer") {
          // Hold the build-up's goal for a moment before the answer replaces it.
          const show = () => {
            update(id, (t) => ({ ...t, answer: e.answer }));
            if (e.answer.charts.length) setTab("charts");
            setBusy(false);
            getUsage().then(setUsage);
          };
          if (e.answer.verified) setTimeout(show, 900); else show();
        } else if (e.type === "limit") {
          update(id, (t) => ({ ...t, limit: e.message }));
          setBusy(false);
          getUsage().then(setUsage);
        } else if (e.type === "error") {
          update(id, (t) => ({ ...t, error: e.message }));
          setBusy(false);
        } else {
          update(id, (t) => ({ ...t, events: [...t.events, e] }));
        }
      };
      s.onclose = () => setBusy(false);
      s.send(JSON.stringify({ question: q, match_id: forMatch }));
    } catch (e) {
      update(id, (t) => ({ ...t, error: String(e) }));
      setBusy(false);
    }
  }

  function askAbout(m: Moment) {
    setMatchId(m.match_id);
    ask(m.question, m.match_id);
  }

  const penalty = moments.find((m) => m.id === "final-winning-penalty") ?? null;

  return (
    <div className="app">
      {intro && <Intro moment={penalty} onDone={() => setIntro(false)} />}
      <header className="topbar">
        <h1>Football Analyst Agent</h1>
        <MatchPicker matches={matches} value={matchId} onChange={setMatchId} />
        <button className="btn" disabled={!match} onClick={() => setTab("report")}>
          Post-match report
        </button>
        {apiError && <span className="meta" style={{ color: "var(--bad)" }}>{apiError}</span>}
      </header>

      <div className="main">
        <section className="chat" aria-label="Chat">
          {match && (
            <div className="scoreboard" aria-label="Selected match">
              <span className="scoreboard-stage">{match.stage} · {match.match_date}</span>
              <Fixture home={match.home_team} away={match.away_team}
                homeScore={match.home_score} awayScore={match.away_score} size={20} />
              <button className="link" onClick={() => setMatchId(null)}>All matches</button>
            </div>
          )}
          <div className="messages">
            {turns.length === 0 && (
              <div className="welcome">
                <p className="lead">Ask about any World Cup 2022 match. Every number is computed from StatsBomb event data and checked before it is shown.</p>
                <div className="examples">
                  {EXAMPLES.map((x) => (
                    <button key={x} className="chip" onClick={() => ask(x)}>{x}</button>
                  ))}
                </div>
                <MomentsReel moments={moments} onAsk={askAbout} />
              </div>
            )}
            {turns.map((t) => (
              <div key={t.id} style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                <div className="msg-user">{t.question}</div>
                {t.answer ? (
                  <AnswerCard answer={t.answer} events={t.events} />
                ) : t.limit ? (
                  <div className="msg-bot"><span className="badge warn">Limit reached</span> {t.limit}</div>
                ) : t.error ? (
                  <div className="msg-bot"><span className="badge bad">Error</span> {t.error}</div>
                ) : (
                  <div className="msg-bot pending">
                    <BuildUp events={t.events} />
                    <Progress events={t.events.length ? t.events : [{ type: "stage", stage: "sending" }]} />
                  </div>
                )}
              </div>
            ))}
            <div ref={bottom} />
          </div>
          <form className="composer" onSubmit={(e) => { e.preventDefault(); ask(input); }}>
            <textarea
              aria-label="Question"
              placeholder={match ? `Ask about ${match.home_team} vs ${match.away_team}…` : "Ask about the World Cup 2022…"}
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); ask(input); } }}
            />
            <div className="composer-side">
              <button className="btn primary" type="submit" disabled={busy || !input.trim()}>
                {busy ? "Working…" : "Ask"}
              </button>
              {usage && (
                <span className="meta" title="A limit per visitor keeps this free demo affordable">
                  {usage.site_open && usage.visitor_budget_left
                    ? `${usage.questions_left_this_hour} of ${usage.per_hour} left this hour`
                    : "Daily limit reached"}
                </span>
              )}
            </div>
          </form>
        </section>

        <aside className="side" aria-label="Charts and report">
          <div className="tabs">
            <button className={tab === "charts" ? "on" : ""} onClick={() => setTab("charts")}>
              Charts{charts.length ? ` (${charts.length})` : ""}
            </button>
            <button className={tab === "report" ? "on" : ""} onClick={() => setTab("report")}>Report</button>
          </div>
          <div className="side-body">
            {tab === "charts" &&
              (charts.length ? (
                [...charts].reverse().map((c) => <img key={c} src={chartUrl(c)} alt="Chart from the agent" />)
              ) : (
                <p className="meta">Charts the agent draws appear here. Try “Show me France’s pass network in the final.”</p>
              ))}
            {tab === "report" &&
              (match ? (
                <iframe title="Post-match report" src={reportUrl(match.match_id)} />
              ) : (
                <p className="meta">Pick a match above to see its post-match report.</p>
              ))}
          </div>
        </aside>
      </div>

      <footer className="footer">
        <span>Numbers come from tested code, never from the language model.</span>
        <span className="attribution">
          Data: StatsBomb
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src="/statsbomb_logo.png" alt="StatsBomb logo" />
        </span>
      </footer>
    </div>
  );
}
