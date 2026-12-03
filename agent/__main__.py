"""Work the queue: uv run -m agent, capped: uv run -m agent --limit 5,
or named claims: uv run -m agent CLM-1001"""

import argparse

from agent import api, harness, tracing
from agent.main import implementation, model_name


def main(args: list[str], models: harness.Models | None = None) -> None:
    """Work named claims one by one, or run the queue agent over the waiting claims."""
    parser = argparse.ArgumentParser(prog="uv run -m agent")
    parser.add_argument("claim_ids", nargs="*", help="claims to work, such as CLM-1001")
    parser.add_argument("--limit", type=int, help="the most claims a run may start")
    options = parser.parse_args(args)
    models = models or harness.Models()
    for claim_id in api.recover_stuck_claims():
        print(f"{claim_id}: released, a run stopped while working on it")
    print(f"({implementation()}, {model_name()})")
    if options.claim_ids:
        for claim_id in options.claim_ids:
            print(harness.work_one(claim_id, models.claim(claim_id)))
        return
    waiting = api.waiting_claims()
    if not waiting:
        print("No waiting claims.")
        return
    result = harness.run_queue(options.limit or len(waiting), models)
    print(f"\n{result['summary']}\n")
    print(
        f"{result['claims']} claims started  queue agent "
        f"{result['input_tokens']:,} / {result['output_tokens']:,} tokens  "
        f"${result['cost']:.4f}"
    )


if __name__ == "__main__":
    import sys

    try:
        main(sys.argv[1:])
    finally:
        tracing.flush()
