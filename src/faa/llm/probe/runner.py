"""Run the probe cases against one model and summarise the result."""

from __future__ import annotations

from dataclasses import dataclass, field

from faa.llm.metered import MeteredClient
from faa.llm.probe.cases import CASES, ProbeCase
from faa.llm.types import BudgetExceededError, LLMProviderError, LLMResponse

# Errors that mean the model can't be used at all, so the remaining cases are skipped.
_FATAL_STATUS = {401, 403, 404}


@dataclass
class CaseResult:
    case: ProbeCase
    passed: bool
    notes: list[str]
    response: LLMResponse | None = None
    error: str | None = None


@dataclass
class ProbeSummary:
    spec: str
    results: list[CaseResult] = field(default_factory=list)
    cost_usd: float = 0.0
    aborted: str | None = None

    def _count(self, soft: bool) -> tuple[int, int]:
        rs = [r for r in self.results if r.case.soft == soft]
        return sum(r.passed for r in rs), len(rs)

    @property
    def hard(self) -> tuple[int, int]:
        """(passed, total) for the correctness cases."""
        return self._count(soft=False)

    @property
    def soft(self) -> tuple[int, int]:
        return self._count(soft=True)

    @property
    def responses(self) -> list[LLMResponse]:
        return [r.response for r in self.results if r.response is not None]

    @property
    def mean_latency_s(self) -> float | None:
        lat = [r.latency_s for r in self.responses if r.latency_s is not None]
        return sum(lat) / len(lat) if lat else None


def run_probe(client: MeteredClient, cases: list[ProbeCase] | None = None) -> ProbeSummary:
    """Run cases in order. Stops early if the model isn't served or the budget runs out."""
    summary = ProbeSummary(f"{client.provider}:{client.model}")
    spent_before = client.meter.spent_usd
    for case in cases or CASES:
        try:
            r = client.complete(
                case.messages,
                system=case.system,
                tools=case.tools,
                json_schema=case.json_schema,
                max_tokens=case.max_tokens,
                log={"case": case.name},
            )
        except BudgetExceededError as e:
            summary.aborted = str(e)
            break
        except LLMProviderError as e:
            summary.results.append(CaseResult(case, False, [], error=str(e)))
            if case.name == "smoke" or e.status_code in _FATAL_STATUS:
                summary.aborted = f"provider error on {case.name}: {e}"
                break
            continue
        grade = case.grade(r)
        notes = grade.notes + (["TRUNCATED at max_tokens"] if r.truncated else [])
        passed = grade.passed and not r.truncated
        summary.results.append(CaseResult(case, passed, notes, response=r))
        if client.recorder:
            client.recorder.write(
                {
                    "event": "probe_grade",
                    "spec": summary.spec,
                    "case": case.name,
                    "passed": passed,
                    "soft": case.soft,
                    "notes": notes,
                }
            )
    summary.cost_usd = client.meter.spent_usd - spent_before
    return summary
