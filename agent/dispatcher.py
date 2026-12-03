"""The dispatcher: a LangGraph graph with no model, as in labs/week2day4.ipynb.

`list_claims` chooses the claims in code, `fan_out` sends each one to `work_claim`
with a `Send`, and `max_concurrency` keeps at most N claim agents working at once.
Each claim keeps its own thread and saves its own progress, so the dispatcher
saves nothing: the next dispatch finishes what a stopped one left.

Each claim's retries run in a one-node worker graph with the `RetryPolicy` and
the `error_handler`. LangGraph 1.2 calls a node's error handler when the node
runs alone, but lets the error stop the whole graph when it is one of several
`Send`s running at once, and one bad claim must never stop the dispatch.
"""

import operator
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated, Any, TypedDict

from langgraph.errors import NodeError
from langgraph.graph import END, START, StateGraph
from langgraph.types import RetryPolicy, Send

from agent import api, harness, main


class Dispatch(TypedDict):
    """What the dispatcher keeps for one run."""

    dispatch_id: int
    claims: list[str]
    results: Annotated[list[dict[str, Any]], operator.add]


class Work(TypedDict):
    """One claim for a claim agent, with its run, and how it went."""

    claim_id: str
    dispatch_id: int
    result: dict[str, Any]


MAX_AGENTS = 25
# OpenAI's client has already retried a rate limit ten times by now, so the
# dispatcher waits longer between its own tries: 20 seconds, then 40.
RETRY = RetryPolicy(
    retry_on=main.RETRYABLE, initial_interval=20, backoff_factor=2, max_attempts=3
)


def now() -> str:
    """The time now, for the claims' timeline."""
    return datetime.now(UTC).isoformat()


def claims_to_work() -> list[str]:
    """Every queue claim left in progress, then every waiting claim, each oldest
    submitted first, leaving out any the service is resuming after a sign-off."""
    queue = sorted(
        api.fetch("/claims"), key=lambda c: (c["submitted_on"], c["claim_id"])
    )
    resuming = harness.resuming()
    return [
        claim["claim_id"]
        for status in ("in_progress", "waiting")
        for claim in queue
        if claim["status"] == status and claim["claim_id"] not in resuming
    ]


def list_claims(state: Dispatch) -> dict[str, Any]:
    """The claims to work in this run, recorded with the run."""
    claims = claims_to_work()
    api.send(f"/dispatches/{state['dispatch_id']}/claims", {"claim_ids": claims})
    return {"claims": claims}


def fan_out(state: Dispatch) -> list[Send]:
    """Send each claim to a claim agent."""
    return [
        Send("work_claim", {"claim_id": claim_id, "dispatch_id": state["dispatch_id"]})
        for claim_id in state["claims"]
    ]


def left_in_progress(state: Work, error: NodeError) -> dict[str, Any]:
    """When the retries run out, leave the claim in progress for the next dispatch."""
    line = harness.failed(state["claim_id"], error.error)  # type: ignore[arg-type]
    return {"result": {"claim_id": state["claim_id"], "line": line, "finished": now()}}


def worker(models: harness.Models) -> Any:
    """The graph that works one claim, retrying it after a rate limit or timeout."""

    def work_claim(state: Work) -> dict[str, Any]:
        line = harness.work(state["claim_id"], state["dispatch_id"], models)
        return {
            "result": {"claim_id": state["claim_id"], "line": line, "finished": now()}
        }

    builder = StateGraph(Work)
    builder.add_node(
        "work_claim",
        work_claim,
        retry_policy=RETRY,
        # LangGraph's types don't yet list a handler that takes the NodeError.
        error_handler=left_in_progress,  # type: ignore[arg-type]
    )
    builder.add_edge(START, "work_claim")
    builder.add_edge("work_claim", END)
    return builder.compile()


def build(models: harness.Models) -> Any:
    """The dispatcher's graph: list the claims, then fan out to the claim agents."""
    one_claim = worker(models)

    def work_claim(state: Work) -> dict[str, Any]:
        started = now()
        result = one_claim.invoke(state)["result"]
        return {"results": [{**result, "started": started}]}

    builder = StateGraph(Dispatch)
    builder.add_node("list_claims", list_claims)
    builder.add_node("work_claim", work_claim)
    builder.add_edge(START, "list_claims")
    builder.add_conditional_edges("list_claims", fan_out, ["work_claim"])
    builder.add_edge("work_claim", END)
    return builder.compile()


def run(dispatch_id: int, n: int, models: harness.Models) -> list[dict[str, Any]]:
    """Work a dispatch's claims with at most n claim agents at once."""
    result = build(models).invoke({"dispatch_id": dispatch_id}, {"max_concurrency": n})
    return result.get("results", [])


def dispatch(n: int, models: harness.Models, on_line: Callable[[str], None]) -> int:
    """Record a dispatch, work its claims and finish it; return its id."""
    dispatch_id = api.send(
        "/dispatches",
        {
            "kind": "dispatch",
            "n": n,
            "model": main.model_name(),
            "reasoning_effort": main.effort_label(),
            "evaluation_set": None,
            "tiny": False,
        },
    )["dispatch_id"]
    try:
        for result in run(dispatch_id, n, models):
            on_line(result["line"])
    except BaseException:
        api.send(f"/dispatches/{dispatch_id}/finish", {"status": "stopped"})
        raise
    api.send(f"/dispatches/{dispatch_id}/finish", {"status": "finished"})
    return dispatch_id
