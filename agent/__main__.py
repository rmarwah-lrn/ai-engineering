"""Work named claims one by one: uv run -m agent CLM-1001. The queue is worked by
dispatches, started on the dashboard's queue page."""

import argparse

from agent import harness, tracing
from agent.main import implementation, model_name

NO_CLAIMS = (
    "Name the claims to work, such as: uv run -m agent CLM-1001\n"
    "To work the whole queue, start a dispatch on the dashboard's queue page."
)


def main(args: list[str], models: harness.Models | None = None) -> None:
    """Carry on with claims left in progress, then work the named claims."""
    parser = argparse.ArgumentParser(prog="uv run -m agent")
    parser.add_argument("claim_ids", nargs="*", help="claims to work, such as CLM-1001")
    options = parser.parse_args(args)
    if not options.claim_ids:
        print(NO_CLAIMS)
        return
    models = models or harness.Models()
    print(f"({implementation()}, {model_name()})")
    for line in harness.carry_on_all(models):
        print(line)
    for claim_id in options.claim_ids:
        print(harness.work_one(claim_id, models.claim(claim_id)))


if __name__ == "__main__":
    import sys

    try:
        main(sys.argv[1:])
    finally:
        tracing.flush()
