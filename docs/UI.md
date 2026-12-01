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

## Endpoints

| Endpoint | Returns |
|---|---|
| `GET /api/health` | status |
| `GET /api/matches`, `GET /api/matches/{id}` | the 64 matches; one match's summary with provenance |
| `GET /api/report/{id}[?refresh=true]` | the report HTML |
| `GET /api/evidence/{event_id}`, `POST /api/evidence {event_ids}` | event rows with only the fields needed to back a claim (no raw event JSON, ADR-003) |
| `GET /api/charts/{name}` | a chart PNG (names validated; no path traversal) |
| `WS /api/chat` | send `{"question", "match_id"}`; receive `stage`, `plan`, `tool_call`, `tool_result`, `verifier` events, then `answer` |

Each question has a hard budget of $0.05 and uses the app model with its fallback chain (ADR-025).

## Verified end to end (2026-12-01)

A headless browser loaded the UI from `faa api serve`, selected the final and asked "Show me France's pass network in the final." Result: a verified answer in 9.6 s for $0.0014 (4 LLM calls), the chart in the side panel, 50 evidence events in the table, and the report frame loaded.

## Tests

`tests/api/test_api.py`: the read endpoints, path-traversal protection, report caching, and a full chat over the WebSocket with a scripted LLM (progress events, then a verified answer with evidence).
