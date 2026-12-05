"""Score a finished evaluation with DeepEval, without running the claim agent again.

Each claim becomes a DeepEval test case: the agent's answer as its output and the
handler's as the expected output, both read from the backend, which alone holds
the answer key. Two metrics of our own grade each claim, then the pass rates and
the evaluation's precision and recall are checked against `evals/thresholds.json`,
failing with exit code 1 when any falls short, as a CI gate would.

With `npm run dev` running: `npm run eval:deepeval` scores the latest finished
evaluation, and `npm run eval:deepeval -- 3` scores evaluation 3.
"""

import json
import sys
from pathlib import Path
from typing import Any

import httpx
from deepeval import evaluate
from deepeval.evaluate.configs import AsyncConfig, CacheConfig, DisplayConfig
from deepeval.metrics import BaseMetric
from deepeval.test_case import LLMTestCase

BACKEND_URL = "http://localhost:8000"
THRESHOLDS = Path(__file__).parent / "thresholds.json"
PAYOUT_TOLERANCE = 1


def answer(decision: str | None, payout: float | None) -> str:
    """An answer as text, such as 'approve $420.00'; no decision counts as refer."""
    return f"{decision or 'refer'} ${payout or 0:,.2f}"


class ClaimMetric(BaseMetric):
    """A metric that passes or fails one claim, with no model."""

    name = ""
    async_mode = False

    def __init__(self) -> None:
        self.threshold = 1.0

    def passes(self, claim: dict[str, Any]) -> bool:
        raise NotImplementedError

    def measure(self, test_case: LLMTestCase, *args: Any, **kwargs: Any) -> float:
        self.success = self.passes(test_case.metadata or {})
        self.score = 1.0 if self.success else 0.0
        self.reason = "passed" if self.success else f"{self.name} failed"
        return self.score

    async def a_measure(
        self, test_case: LLMTestCase, *args: Any, **kwargs: Any
    ) -> float:
        return self.measure(test_case)

    def is_successful(self) -> bool:
        return bool(self.success)

    @property
    def __name__(self) -> str:  # type: ignore[override]
        return self.name


class RightDecision(ClaimMetric):
    """The agent's decision matches the handler's."""

    name = "right_decision"

    def passes(self, claim: dict[str, Any]) -> bool:
        return claim["scored_as"] == claim["expected_decision"]


class PayoutWithinADollar(ClaimMetric):
    """The right decision, with the payout within a dollar of the handler's."""

    name = "payout_within_a_dollar"

    def passes(self, claim: dict[str, Any]) -> bool:
        payout = claim["payout"] or 0
        return RightDecision().passes(claim) and (
            abs(payout - claim["expected_payout"]) <= PAYOUT_TOLERANCE
        )


METRICS: list[type[ClaimMetric]] = [RightDecision, PayoutWithinADollar]


def test_cases(evaluation: dict[str, Any]) -> list[LLMTestCase]:
    """One DeepEval test case for each claim of a finished evaluation."""
    return [
        LLMTestCase(
            name=claim["copy_of"],
            input=f"Decide claim {claim['copy_of']}",
            actual_output=answer(claim["decision"], claim["payout"]),
            expected_output=answer(
                claim["expected_decision"], claim["expected_payout"]
            ),
            metadata=claim,
        )
        for claim in evaluation["claims"]
    ]


def pass_rates(cases: list[LLMTestCase]) -> dict[str, float]:
    """Run the metrics on every test case with DeepEval; each metric's pass rate."""
    result = evaluate(
        cases,
        [metric() for metric in METRICS],
        async_config=AsyncConfig(run_async=False),
        display_config=DisplayConfig(
            print_results=False, show_indicator=False, inspect_after_run=False
        ),
        cache_config=CacheConfig(write_cache=False),
    )
    passed = {metric.name: 0 for metric in METRICS}
    for test in result.test_results:
        for metric in test.metrics_data or []:
            passed[metric.name] += bool(metric.success)
    return {name: count / len(cases) for name, count in passed.items()}


def shortfalls(
    scores: dict[str, float | None], thresholds: dict[str, float]
) -> list[str]:
    """Each score below its threshold; a score that can't be worked out falls short."""
    return [
        f"{name} {'–' if scores.get(name) is None else f'{scores[name]:.0%}'}"
        f" is below {floor:.0%}"
        for name, floor in thresholds.items()
        if scores.get(name) is None or scores[name] < floor  # type: ignore[operator]
    ]


def finished_evaluation(
    client: httpx.Client, evaluation_id: int | None
) -> dict[str, Any]:
    """The evaluation asked for, or the latest finished one."""
    if evaluation_id is None:
        finished = [
            e
            for e in client.get("/api/evaluations").json()
            if e["status"] == "finished"
        ]
        if not finished:
            raise SystemExit("No finished evaluation yet: run one from the Scoreboard.")
        evaluation_id = finished[0]["dispatch_id"]
    return client.get(f"/api/evaluations/{evaluation_id}").raise_for_status().json()


def thresholds() -> dict[str, float]:
    """The floors a CI gate would hold each score to."""
    return json.loads(THRESHOLDS.read_text(encoding="utf-8"))


def score(client: httpx.Client, evaluation_id: int | None) -> int:
    """Score an evaluation and report; 1 when a threshold isn't met."""
    evaluation = finished_evaluation(client, evaluation_id)
    cases = test_cases(evaluation)
    scores: dict[str, float | None] = {
        **pass_rates(cases),
        "precision": evaluation["measures"]["precision"],
        "recall": evaluation["measures"]["recall"],
    }
    floors = thresholds()
    claims = f"{len(cases)} claims scored by DeepEval"
    print(f"Evaluation {evaluation['dispatch_id']}: {claims}")
    for name, value in scores.items():
        shown = "–" if value is None else f"{value:.0%}"
        floor = f"threshold {floors[name]:.0%}" if name in floors else ""
        print(f"  {name:<24}{shown:>6}   {floor}")
    failed = shortfalls(scores, floors)
    print("FAILED: " + "; ".join(failed) if failed else "PASSED every threshold")
    return 1 if failed else 0


def main(evaluation_id: int | None) -> int:
    """Score an evaluation on the running backend."""
    with httpx.Client(base_url=BACKEND_URL, timeout=30) as client:
        return score(client, evaluation_id)


if __name__ == "__main__":
    sys.exit(main(int(sys.argv[1]) if len(sys.argv) > 1 else None))
