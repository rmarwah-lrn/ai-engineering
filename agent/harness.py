"""The harness around the claim agent: how a claim is started, carried on and put
right, and the line that says how it went.

`work` is the one place the dispatcher touches the claim agent, so that later it
can point at the agent in the cloud.
"""

import contextvars
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

from agent import api, main

LINE = 150
# A claim that fails goes back to the queue, and the same dispatch tries it once
# more. A claim that fails twice is left for a handler.
TRIES = 2


@dataclass
class Models:
    """Where the claim agent's model comes from; None means the default model."""

    claim: Callable[[str], Any] = lambda claim_id: None


_resuming: set[str] = set()
_lock = threading.Lock()


def resuming() -> set[str]:
    """The claims the agent's service is picking back up after a sign-off."""
    with _lock:
        return set(_resuming)


@contextmanager
def resuming_claim(claim_id: str) -> Iterator[None]:
    """Mark a claim as being resumed, so a dispatch leaves it alone meanwhile."""
    with _lock:
        _resuming.add(claim_id)
    try:
        yield
    finally:
        with _lock:
            _resuming.discard(claim_id)


def work(claim_id: str, dispatch_id: int, models: Models) -> str:
    """Work one claim of a dispatch and describe the result in a line.

    A claim in progress carries on from its last saved step, and a waiting claim
    starts a fresh attempt. A rate limit or a timeout goes through, leaving the
    claim in progress, so the dispatcher's retry carries it on as the same
    attempt. A claim that fails with any other error, and goes back to the queue,
    is tried once more. Each claim runs in a fresh context, so its trace is its own.
    """
    return contextvars.Context().run(work_claim, claim_id, dispatch_id, models)


def work_claim(claim_id: str, dispatch_id: int, models: Models) -> str:
    """Work one claim of a dispatch, in its own context."""
    if claim_id in resuming():
        return f"{claim_id}: skipped, the agent is paying it after its sign-off."
    line = ""
    for _ in range(TRIES):
        status = api.read_claim(claim_id)["status"]
        if status == "in_progress":
            runner = main.carry_on
        elif status == "waiting":
            runner = main.run
        else:
            return line or f"{claim_id}: {status}, so there was nothing to do."
        try:
            reply = runner(claim_id, models.claim(claim_id), dispatch_id)
        except main.RETRYABLE:
            raise
        except Exception as error:  # a failed claim must never stop the dispatch
            line = failed(claim_id, error)
            continue
        line = result(claim_id, reply)
        # A claim released by a stopped run, or put back because the agent
        # finished without a decision, is waiting: it starts afresh.
        if api.read_claim(claim_id)["status"] != "waiting":
            return line
    return line


def work_one(claim_id: str, llm: Any = None) -> str:
    """Work one named claim from the command line and describe the result."""
    return contextvars.Context().run(attempt, main.run, claim_id, llm)


def carry_on(claim_id: str, llm: Any = None) -> str:
    """Carry on with a claim a stopped run or a sign-off left in progress."""
    with resuming_claim(claim_id):
        return contextvars.Context().run(attempt, main.carry_on, claim_id, llm)


def carry_on_all(models: Models) -> list[str]:
    """Carry on with every claim left in progress, before the command line's run."""
    return [
        carry_on(c["claim_id"], models.claim(c["claim_id"]))
        for c in api.fetch("/claims")
        if c["status"] == "in_progress"
    ]


def attempt(runner: Callable[[str, Any], str], claim_id: str, llm: Any) -> str:
    """Work a claim and describe the result in a line, whether or not it failed."""
    try:
        reply = runner(claim_id, llm)
    except Exception as error:
        return failed(claim_id, error)
    return result(claim_id, reply)


def failed(claim_id: str, error: Exception) -> str:
    """Describe a claim that failed, and where it is now."""
    status = api.read_claim(claim_id)["status"]
    after = {
        "waiting": "It is back in the queue to try again.",
        "needs_handler": "It failed twice and is left for a handler.",
        "in_progress": "It stays in progress to carry on.",
    }.get(status, f"It is {status}.")
    return f"{claim_id}: failed ({type(error).__name__}: {str(error)[:LINE]}). {after}"


def result(claim_id: str, reply: str) -> str:
    """Describe where a claim stands after the claim agent's run."""
    if reply == main.RELEASED:
        return f"{claim_id}: released, a run stopped while working on it."
    if reply == main.NOT_IN_PROGRESS:
        return f"{claim_id}: {reply.lower()}"
    claim = api.read_claim(claim_id)
    decision = claim["decision"]
    if decision is None:
        return f"{claim_id}: finished without a decision. It is {claim['status']}."
    signoff = (
        " It waits for a handler's sign-off."
        if claim["status"] == "awaiting_signoff"
        else ""
    )
    return f"{claim_id}: {decision['decision']} ${decision['payout']:,.2f}.{signoff}"
