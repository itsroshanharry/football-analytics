"use client";

// Great moments of WC 2022 as replays from the event data, with a button that asks the
// agent a question about each one.

import { useState } from "react";
import type { Moment } from "@/lib/api";
import { Fixture, Flag } from "@/components/Flag";
import { Replay } from "@/components/Replay";

function when(m: Moment): string {
  return m.period === 5 ? "shootout" : `${m.clock_minute}'`;
}

function Card({ m, autoplay, onAsk }: { m: Moment; autoplay: boolean; onAsk: (m: Moment) => void }) {
  const [hover, setHover] = useState(false);
  const [run, setRun] = useState(0); // bump to replay
  const playing = autoplay || hover;
  return (
    <article className="moment" onMouseEnter={() => setHover(true)} onMouseLeave={() => setHover(false)}
      onFocus={() => setHover(true)} onBlur={() => setHover(false)}>
      <div className="moment-pitch">
        <Replay key={run} moment={m} playing={playing} loop={playing} labels={false} />
      </div>
      <div className="moment-body">
        <h3>{m.title}</h3>
        <div className="moment-fixture">
          <Fixture home={m.home_team} away={m.away_team} homeScore={m.home_score} awayScore={m.away_score} size={12} />
        </div>
        <div className="meta">{m.stage} · {when(m)}</div>
        <div className="kit-legend" aria-label="Colours in the replay">
          <span><i style={{ background: m.colors.attack }} /><Flag team={m.team} size={10} />{m.team}</span>
          <span><i style={{ background: m.colors.defend }} /><Flag team={m.opponent} size={10} />{m.opponent}</span>
        </div>
        <div className="moment-actions">
          <button className="link" onClick={() => setRun(run + 1)}>Replay</button>
          <button className="btn small" onClick={() => onAsk(m)}>Ask about this</button>
        </div>
      </div>
    </article>
  );
}

export function MomentsReel({ moments, onAsk }: { moments: Moment[]; onAsk: (m: Moment) => void }) {
  if (!moments.length) return null;
  const reel = moments.filter((m) => m.id !== "final-winning-penalty");
  return (
    <section className="reel" aria-label="Great moments of the 2022 World Cup">
      <h2>Great moments, replayed from the data</h2>
      <p className="meta">Every dot and line is a StatsBomb event: the build-up, then where everyone stood at the shot. Hover to play.</p>
      <div className="reel-grid">
        {reel.map((m, i) => <Card key={m.id} m={m} autoplay={i === 0} onAsk={onAsk} />)}
      </div>
    </section>
  );
}
