"""Cheap capability and cost probe for a candidate model (docs/LLM_PROVIDERS.md).

Run before using any new model for real work: a handful of short, project-shaped
requests that record real token use, hidden reasoning, latency, truncation and cost.
"""

from faa.llm.probe.cases import CASES, Grade, ProbeCase
from faa.llm.probe.runner import CaseResult, ProbeSummary, run_probe

__all__ = ["CASES", "CaseResult", "Grade", "ProbeCase", "ProbeSummary", "run_probe"]
