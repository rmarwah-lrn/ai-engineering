"""Work the queue: uv run -m agent, or one claim: uv run -m agent CLM-1001"""

import sys
import uuid

from agent import api
from agent.main import implementation, model_name, run


def work(claim_id: str) -> tuple[float, float] | None:
    """Work one claim and print the result; return its time and cost, or None."""
    try:
        run(claim_id, f"{claim_id}-{uuid.uuid4().hex[:8]}")
    except Exception as error:  # one failed claim must not stop the queue
        print(f"{claim_id}  failed   {type(error).__name__}: {str(error)[:120]}")
        return None
    claim = api.fetch(f"/claims/{claim_id}")
    decision = claim["decision"] or {"decision": "none", "payout": 0.0}
    stats = claim["runs"][-1]
    print(
        f"{claim_id}  {decision['decision']:<8} ${decision['payout']:>10,.2f}"
        f"  {stats['seconds']:6.1f}s  ${stats['cost']:.4f}"
    )
    return stats["seconds"], stats["cost"]


def main(claim_ids: list[str]) -> None:
    """Work each claim in turn, then print the totals."""
    for claim_id in api.recover_stuck_claims():
        print(f"{claim_id}  released: a run stopped while working on it")
    if not claim_ids:
        print("No waiting claims.")
        return
    results = [work(claim_id) for claim_id in claim_ids]
    done = [r for r in results if r is not None]
    failed = len(results) - len(done)
    print(
        f"{len(done)} claims  {sum(s for s, _ in done):.1f}s  "
        f"${sum(c for _, c in done):.4f}  ({implementation()}, {model_name()})"
        + (f"  {failed} failed and back in the queue" if failed else "")
    )


if __name__ == "__main__":
    main(sys.argv[1:] or api.waiting_claims())
