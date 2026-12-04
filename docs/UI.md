# The analyst UI

Data: StatsBomb.

```
cd frontend && npm install && npm run build    # once, and after UI changes (static export to frontend/out)
uv run faa api serve                           # API + UI on http://127.0.0.1:8000
```

`faa api serve` starts the FastAPI backend, which launches the MCP tool server for the agent and serves the built UI on the same origin. One server, no cross-origin requests. For UI development, run `npm run dev` (port 3000) with `NEXT_PUBLIC_API_URL=http://127.0.0.1:8000` in `frontend/.env.local`.

## What it does (PLAN.md §6.7)

| Part | How |
|---|---|
| Match selector | `GET /api/matches`. Picking a match adds it as context to questions ("the user is looking at match_id …"), and enables the report tab |
| Chat panel (streaming) | `WS /api/chat`. Progress streams live: planning, the plan, each tool call and its result, the verifier's verdict. Then the verified answer with a status badge, latency, LLM calls and cost |
| Chart side panel | every chart the agent drew in the session (`GET /api/charts/{name}`) |
| Show evidence | per answer: the progress log, every tool call with its arguments and event count, and a table of the StatsBomb events behind it (`POST /api/evidence`, first 50) |
| Report viewer | the post-match report in a frame (`GET /api/report/{id}`, built without the LLM summary on first view and cached) |
| Attribution | "Data: StatsBomb" and the logo in the footer of every view |

The answer itself isn't token-streamed: the composer returns structured JSON, which the verifier must check before anything is shown. A streamed draft could show a number the verifier later rejects.

## Football visuals, all drawn from the data

No video, photos, player likenesses or FIFA marks (trophy, emblem, mascot) are used: they belong to FIFA, broadcasters, agencies and the players (ADR-030). Every visual is replayed from StatsBomb coordinates, served on demand by `GET /api/moments` (a few events per moment, never bulk data).

| Visual | What it shows |
|---|---|
| **Intro** | The final's winning penalty: Montiel's shot from the 360 frame (shooter and keeper), the keeper diving the wrong way, the team converging on the scorer, confetti in Argentina's colours, and the shootout score computed from the shootout events. The camera then pulls back to the whole pitch and fades into the app. About 4.8 s, once per session, skippable (click, Esc, Enter), and off for `prefers-reduced-motion`. |
| **Moments reel** | Seven moments (Di María's team goal, Mbappé's volley, Martínez's save from Kolo Muani, Al Dawsari, Asano, Richarlison's scissor kick, En-Nesyri): the attacking team's passes and carries in that possession, then everyone's position at the shot (the shot freeze-frame). A still of the finished move until hovered; "Ask about this" selects the match and asks the agent a question about it. |
| **Agent build-up** | The agent's progress as a passing move: kick-off when the question arrives, a pass per tool call, a dashed ball back when a tool fails or the verifier rejects a draft, a shot when the answer is written and a goal (net ripple) when the verifier approves it. While the agent works the move plays on a large card with the stages (Question, Plan, Data, Write, Verify) and the current step; the goal is held for 0.9 s, then the card shrinks to a thumbnail beside the answer. |
| **Flags and kit colours** | Country flags (bundled SVGs, not emoji, which Windows can't draw) in the match picker (searchable, grouped by stage), the scoreboard above the chat, the reel cards, answer key numbers, the intro caption and the report header. Replays draw each team in its kit colour, chosen to avoid clashes with the other team and the pitch, with a colour legend on each card (ADR-031). |

## Endpoints

| Endpoint | Returns |
|---|---|
| `GET /api/health` | status |
| `GET /api/matches`, `GET /api/matches/{id}` | the 64 matches; one match's summary with provenance |
| `GET /api/report/{id}[?refresh=true]` | the report HTML |
| `GET /api/evidence/{event_id}`, `POST /api/evidence {event_ids}` | event rows with only the fields needed to back a claim (no raw event JSON, ADR-003) |
| `GET /api/charts/{name}` | a chart PNG (names validated; no path traversal) |
| `GET /api/moments` | the moment replays: build-up steps, the positions at the key event, and the teams' kit colours |
| `GET /api/teams`, `GET /api/flags/{code}.svg` | the 32 teams' flag URLs, kit and flag colours; a flag SVG (codes checked against the team table) |
| `WS /api/chat` | send `{"question", "match_id", "thread"}`; receive `stage`, `plan`, `tool_call`, `tool_result`, `verifier` events, then `answer`. `thread` is set when the message replies to clarifying questions: the earlier `{question, answer}` turns, so the reply is answered as part of the original question (ADR-036). The input box then says "Reply to the question above…". |

Each question has a hard budget of $0.05 and uses the app model with its fallback chain (ADR-025).

## Verified end to end (2026-12-01)

A headless browser loaded the UI from `faa api serve`, selected the final and asked "Show me France's pass network in the final." Result: a verified answer in 9.6 s for $0.0014 (4 LLM calls), the chart in the side panel, 50 evidence events in the table, and the report frame loaded.

## Tests

`tests/api/test_api.py`: the read endpoints, path-traversal protection, report caching (and rebuilding a stale page with its stored summary), teams and flags, and a full chat over the WebSocket with a scripted LLM (progress events, then a verified answer with evidence). `tests/api/test_followup.py`: a reply to a clarifying question reaches the agent with its thread and bypasses the answer cache.

`tests/test_teams.py`: every WC 2022 team has a flag and colours, flag lookup serves only known codes, and kit colours stay apart for all 992 pairings.
