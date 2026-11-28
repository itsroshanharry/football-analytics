"""Inputs for the probe: small versions of the project's tools, prompts and tool data.

Swap these for the real tool definitions once the Phase 3 MCP server exists.
"""

from __future__ import annotations

import json
from typing import Any

from faa.llm.types import ToolSpec

MATCH_ID = 3857258  # Spain vs Germany, WC 2022 group stage (fixture value)

LIST_MATCHES = ToolSpec(
    name="list_matches",
    description="List FIFA World Cup 2022 matches, optionally filtered by team names. "
    "Returns match IDs, teams, date and score.",
    input_schema={
        "type": "object",
        "properties": {
            "team": {"type": "string", "description": "Team name, e.g. 'Spain'"},
            "opponent": {"type": "string", "description": "Opponent team name"},
        },
        "required": ["team"],
        "additionalProperties": False,
    },
)

COMPUTE_METRIC = ToolSpec(
    name="compute_metric",
    description="Compute a metric for one team in one match from StatsBomb event data. "
    "Returns the value, metadata and the event IDs used.",
    input_schema={
        "type": "object",
        "properties": {
            "name": {
                "type": "string",
                "enum": ["shots", "shots_on_target", "xg", "passes", "ppda", "possession"],
            },
            "match_id": {"type": "integer"},
            "team": {"type": "string"},
            "period": {"type": "integer", "enum": [1, 2, 3, 4]},
            "minute_from": {"type": "integer", "minimum": 0},
            "minute_to": {"type": "integer", "minimum": 0},
        },
        "required": ["name", "match_id", "team"],
        "additionalProperties": False,
    },
)

TOOLS = {t.name: t for t in (LIST_MATCHES, COMPUTE_METRIC)}

AGENT_SYSTEM = (
    "You are a football analyst assistant for FIFA World Cup 2022, backed by StatsBomb "
    "event data. Rules: never do arithmetic yourself and never state a number that did "
    "not come from a tool result. Use the tools to look things up. Be concise."
)

ROUTER_CATEGORIES = [
    "lookup",
    "metric",
    "comparative",
    "multi_step",
    "chart",
    "out_of_scope",
    "false_premise",
    "ambiguous",
]

ROUTER_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "category": {"type": "string", "enum": ROUTER_CATEGORIES},
        "reason": {"type": "string"},
    },
    "required": ["category", "reason"],
    "additionalProperties": False,
}

ROUTER_SYSTEM = (
    "Classify the user's question for a football analytics agent that only has "
    "StatsBomb EVENT data (passes, shots, pressures, carries, 360 freeze frames at "
    "events) for FIFA World Cup 2022. It has no tracking data (no player speeds, "
    "distances run or off-ball positions), no video and no other competitions. "
    f"Categories: {', '.join(ROUTER_CATEGORIES)}. Reply with JSON only."
)

QUESTION = "How many shots did Spain have against Germany at the 2022 World Cup?"

# Tool outputs for the grounded-answer case. They are internally consistent
# (7 shots, 7 event IDs), and the score is included so a model may cite it.
LIST_RESULT = json.dumps(
    {
        "matches": [
            {
                "match_id": MATCH_ID,
                "home_team": "Spain",
                "away_team": "Germany",
                "match_date": "2022-11-27",
                "stage": "Group Stage",
                "home_score": 1,
                "away_score": 1,
            }
        ],
        "provenance": {"tool": "list_matches", "row_count": 1},
    }
)
SHOTS_RESULT = json.dumps(
    {
        "metric": "shots",
        "match_id": MATCH_ID,
        "team": "Spain",
        "value": 7,
        "provenance": {
            "tool": "compute_metric",
            "event_ids": [
                "1f6e2c9a-4b1d-4a37-9f5e-1b2a3c4d5e6f",
                "7a8b9c0d-1e2f-4a3b-8c4d-5e6f7a8b9c0d",
                "2c3d4e5f-6a7b-4c8d-9e0f-a1b2c3d4e5f6",
                "9e8d7c6b-5a4f-4e3d-8c2b-1a0f9e8d7c6b",
                "4f5e6d7c-8b9a-4f0e-9d1c-2b3a4f5e6d7c",
                "b1c2d3e4-f5a6-4b7c-8d9e-0f1a2b3c4d5e",
                "c9d8e7f6-a5b4-4c3d-9e2f-1a0b9c8d7e6f",
            ],
        },
    }
)
