"""Compare the implementations head to head, as dry runs.

uv run -m agent.compare works every claim in the queue with each implementation;
uv run -m agent.compare CLM-1001 CLM-1002 works some. The agent reads claims as
usual, but its decisions and payments are only captured, so the queue is untouched.
"""

import functools
import json
import sys
import time
import uuid
from collections.abc import Callable
from dataclasses import asdict
from typing import Any, Literal

from agent import api
from agent.claim_graph import Claims
from agent.main import IMPLEMENTATIONS, model_name, stopped, work
from agent.usage import Job, Step

DryTools = tuple[list[Callable[..., str]], dict[str, Any]]


def dry_tools() -> DryTools:
    """Return the agent's tools for a dry run, and what they capture."""
    captured: dict[str, Any] = {}

    @functools.wraps(api.get_claim)
    def get_claim(claim_id: str) -> str:
        # Show the claim as it was before anyone worked it, so an earlier
        # decision can't sway the comparison.
        claim = json.loads(api.get_claim(claim_id))
        if "claim_id" in claim:
            claim |= {"status": "in_progress", "decision": None, "runs": []}
        return json.dumps(claim)

    @functools.wraps(api.record_decision)
    def record_decision(
        claim_id: str,
        decision: Literal["approve", "decline", "refer"],
        payout: float,
        reasons: str,
        policy_section: str,
    ) -> str:
        captured.update(
            claim_id=claim_id,
            decision=decision,
            payout=payout if decision == "approve" else 0.0,
            reasons=reasons,
            policy_section=policy_section,
        )
        return json.dumps({"status": "decided"})

    dry: dict[str, Callable[..., str]] = {
        t.__name__: t for t in (get_claim, record_decision)
    }
    return [dry.get(t.__name__, t) for t in api.TOOLS], captured


def dry_claims(captured: dict[str, Any]) -> Claims:
    """The backend as the graph sees it in a dry run: the captured decision."""

    def read(claim_id: str) -> dict[str, Any]:
        if "decision" not in captured:
            return {"status": "in_progress", "decision": None}
        decision = {**captured, "paid_amount": captured.get("paid")}
        return {"status": "decided", "decision": decision}

    def pay(claim_id: str) -> str:
        captured["paid"] = captured["payout"]
        return json.dumps({"status": "paid", "amount": captured["paid"]})

    return Claims(read, pay, durable=False)


def compare_claim(claim_id: str, impl: str, batch: str, llm: Any = None) -> dict:
    """Dry-run one implementation on one claim and record the comparison."""
    tools, captured = dry_tools()
    steps: list[Step] = []
    thread_id = f"compare-{batch}-{claim_id}-{impl}"
    job = Job(f"Claim {claim_id}", thread_id, tools, steps.append, claim_id=claim_id)
    started = time.perf_counter()
    tokens = {"input_tokens": 0, "output_tokens": 0, "cost": 0.0}
    try:
        claims = dry_claims(captured)
        outcome = work(job, impl, llm, claims, "fresh")
        tokens = {
            "input_tokens": outcome.input_tokens,
            "output_tokens": outcome.output_tokens,
            "cost": outcome.cost,
        }
        steps.append(Step("note", f"Finished: {outcome.reply}"))
    except Exception as error:  # one failed run must not stop the comparison
        steps.append(stopped(error))
    comparison = {
        "batch": batch,
        "claim_id": claim_id,
        "implementation": impl,
        "model": model_name(),
        "decision": captured.get("decision", "none"),
        "payout": captured.get("payout", 0.0),
        "reasons": captured.get("reasons", steps[-1].text),
        "policy_section": captured.get("policy_section", ""),
        "seconds": round(time.perf_counter() - started, 2),
        **tokens,
        "steps": [asdict(step) for step in steps],
    }
    api.send("/comparisons", comparison)
    return comparison


def main(claim_ids: list[str], llms: dict[str, Any] | None = None) -> None:
    """Dry-run each implementation on each claim, then print the totals."""
    batch = uuid.uuid4().hex[:8]
    totals = {impl: [0, 0.0, 0.0] for impl in IMPLEMENTATIONS}
    agree = 0
    for claim_id in claim_ids:
        results = {
            impl: compare_claim(claim_id, impl, batch, (llms or {}).get(impl))
            for impl in IMPLEMENTATIONS
        }
        line = [claim_id]
        for impl, r in results.items():
            line.append(f"{impl} {r['decision']:<8} ${r['payout']:>9,.2f}")
            totals[impl][0] += 1
            totals[impl][1] += r["seconds"]
            totals[impl][2] += r["cost"]
        verdicts = {(r["decision"], r["payout"]) for r in results.values()}
        same = len(verdicts) == 1
        agree += same
        print("  ".join([*line, "agree" if same else "DIFFER"]))
    for impl, (runs, seconds, cost) in totals.items():
        print(f"{impl}: {runs} claims  {seconds:.1f}s  ${cost:.4f}")
    print(f"Agree on {agree} of {len(claim_ids)} claims ({model_name()})")


if __name__ == "__main__":
    main(sys.argv[1:] or [c["claim_id"] for c in api.fetch("/claims")])
