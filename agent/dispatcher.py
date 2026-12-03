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
from typing import Annotated, Any, Literal, TypedDict

from langgraph.errors import NodeError
from langgraph.graph import END, START, StateGraph
from langgraph.types import RetryPolicy, Send

from agent import api, checkpoints, harness, main

Kind = Literal["dispatch", "evaluation"]


class Dispatch(TypedDict):
    """What the dispatcher keeps for one run: a dispatch or an evaluation."""

    dispatch_id: int
    kind: Kind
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


def copies(evaluation_id: int) -> list[str]:
    """An evaluation's own copies of its set's claims, made by the backend."""
    return api.send(f"/evaluations/{evaluation_id}/copies")["claim_ids"]


def list_claims(state: Dispatch) -> dict[str, Any]:
    """The claims to work in this run, recorded with the run."""
    if state["kind"] == "evaluation":
        claims = copies(state["dispatch_id"])
    else:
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


def run(
    dispatch_id: int, kind: Kind, n: int, models: harness.Models
) -> list[dict[str, Any]]:
    """Work a run's claims with at most n claim agents at once."""
    result = build(models).invoke(
        {"dispatch_id": dispatch_id, "kind": kind}, {"max_concurrency": n}
    )
    return result.get("results", [])


def record(kind: Kind, n: int, evaluation_set: str | None, tiny: bool) -> int:
    """Record the start of a dispatch or an evaluation; return its id."""
    new = {
        "kind": kind,
        "n": n,
        "model": main.model_name(),
        "reasoning_effort": main.effort_label(),
        "evaluation_set": evaluation_set,
        "tiny": tiny,
    }
    return api.send("/dispatches", new)["dispatch_id"]


def work_and_finish(
    dispatch_id: int,
    kind: Kind,
    n: int,
    models: harness.Models,
    on_line: Callable[[str], None],
) -> None:
    """Work a run's claims, then record that it finished, or stopped partway."""
    try:
        for result in run(dispatch_id, kind, n, models):
            on_line(result["line"])
        if kind == "evaluation":
            clear_held(dispatch_id)
    except BaseException:
        api.send(f"/dispatches/{dispatch_id}/finish", {"status": "stopped"})
        raise
    api.send(f"/dispatches/{dispatch_id}/finish", {"status": "finished"})


def dispatch(n: int, models: harness.Models, on_line: Callable[[str], None]) -> int:
    """Work the queue with n claim agents at once; return the dispatch's id."""
    dispatch_id = record("dispatch", n, None, False)
    work_and_finish(dispatch_id, "dispatch", n, models, on_line)
    return dispatch_id


def evaluate(
    n: int,
    evaluation_set: str,
    tiny: bool,
    models: harness.Models,
    on_line: Callable[[str], None],
) -> int:
    """Work copies of a labelled set, whole or its tiny claims, with n claim
    agents at once; return the evaluation's id. The backend scores it."""
    evaluation_id = record("evaluation", n, evaluation_set, tiny)
    work_and_finish(evaluation_id, "evaluation", n, models, on_line)
    return evaluation_id


def clear_held(evaluation_id: int) -> None:
    """Nobody signs off an evaluation's copy: an approval held for sign-off counts
    as finished, and its saved progress is cleared."""
    for claim in api.fetch(f"/dispatches/{evaluation_id}")["claims"]:
        if claim["status"] == "awaiting_signoff":
            checkpoints.saver().delete_thread(main.thread_of(claim))
