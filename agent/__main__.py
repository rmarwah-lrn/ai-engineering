"""Work the queue: uv run -m agent, or one claim: uv run -m agent CLM-1001"""

import sys
import uuid

from agent import api
from agent.main import implementation, model_name, run


def work(claim_id: str) -> tuple[float, float]:
    """Work one claim, print its decision, time and cost, and return the last two."""
    run(claim_id, f"{claim_id}-{uuid.uuid4().hex[:8]}")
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
    if not claim_ids:
        print("No waiting claims.")
        return
    results = [work(claim_id) for claim_id in claim_ids]
    print(
        f"{len(results)} claims  {sum(s for s, _ in results):.1f}s  "
        f"${sum(c for _, c in results):.4f}  ({implementation()}, {model_name()})"
    )


if __name__ == "__main__":
    main(sys.argv[1:] or api.waiting_claims())
