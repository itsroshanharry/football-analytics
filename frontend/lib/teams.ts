"use client";

// The 32 teams' flags and kit colours, from GET /api/teams (src/faa/teams.py). Fetched
// once and shared; components render nothing extra until it arrives.

import { useEffect, useState } from "react";
import { API_URL } from "@/lib/api";

export type Team = { flag: string; flag_url: string; kit: string[]; flag_colors: string[] };
export type Teams = Record<string, Team>;

let pending: Promise<Teams> | null = null;
let loaded: Teams = {};

function load(): Promise<Teams> {
  pending ??= fetch(`${API_URL}/api/teams`)
    .then((r) => (r.ok ? r.json() : { teams: {} }))
    .then((d) => (loaded = d.teams as Teams))
    .catch(() => (loaded = {}));
  return pending;
}

export function useTeams(): Teams {
  const [teams, setTeams] = useState<Teams>(loaded);
  useEffect(() => {
    let live = true;
    load().then((t) => { if (live) setTeams(t); });
    return () => { live = false; };
  }, []);
  return teams;
}

export const flagUrl = (t: Team) => `${API_URL}${t.flag_url}`;

/** Split text around team names (longest first, so "South Korea" beats "Korea"). */
export function splitTeams(text: string, teams: Teams): (string | { team: string })[] {
  const names = Object.keys(teams).sort((a, b) => b.length - a.length);
  if (!names.length) return [text];
  const esc = names.map((n) => n.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  const re = new RegExp(`\\b(${esc.join("|")})\\b`, "g");
  const out: (string | { team: string })[] = [];
  let last = 0;
  for (const m of text.matchAll(re)) {
    if (m.index! > last) out.push(text.slice(last, m.index));
    out.push({ team: m[0] });
    last = m.index! + m[0].length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}
