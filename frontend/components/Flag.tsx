"use client";

// Country flags (flag-icons SVGs, MIT, served by the API). Not emoji: Windows does not
// draw flag emoji, it shows the letters instead.

import { Fragment } from "react";
import { flagUrl, splitTeams, useTeams } from "@/lib/teams";

export function Flag({ team, size = 14 }: { team: string; size?: number }) {
  const t = useTeams()[team];
  if (!t) return null;
  return (
    // eslint-disable-next-line @next/next/no-img-element
    <img className="flag" src={flagUrl(t)} alt="" title={`${team} flag`}
      style={{ height: size, width: (size * 4) / 3 }} />
  );
}

/** The text with a flag before each team name in it. */
export function WithFlags({ text, size = 12 }: { text: string; size?: number }) {
  const teams = useTeams();
  return (
    <>
      {splitTeams(text, teams).map((p, i) =>
        typeof p === "string" ? <Fragment key={i}>{p}</Fragment> : (
          <span key={i} className="team-name"><Flag team={p.team} size={size} />{p.team}</span>
        ),
      )}
    </>
  );
}

/** "🇦🇷 Argentina 3–3 France 🇫🇷" with real flags. */
export function Fixture({ home, away, homeScore, awayScore, size = 14 }: {
  home: string; away: string; homeScore?: number; awayScore?: number; size?: number;
}) {
  const score = homeScore == null || awayScore == null ? "v" : `${homeScore}–${awayScore}`;
  return (
    <span className="fixture">
      <Flag team={home} size={size} /><span>{home}</span>
      <span className="fixture-score">{score}</span>
      <span>{away}</span><Flag team={away} size={size} />
    </span>
  );
}
