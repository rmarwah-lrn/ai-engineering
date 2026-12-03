"""The dispatcher: claims chosen in code, N claim agents at once, problems put right."""

import threading
import time

import pytest
from langgraph.types import RetryPolicy

from agent import __main__ as cli
from agent import api, checkpoints, dispatcher, harness, main
from agent.harness import Models
from agent.tests.stubs import RateLimited, scripted, stub, turns


def decide(claim_id):
    api.send(
        f"/claims/{claim_id}/decision",
        {"decision": "decline", "payout": 0, "reasons": "r", "policy_section": "s"},
    )


def leave_waiting(*claim_ids):
    """Decide every other claim, so only these are waiting."""
    for claim in api.fetch("/claims"):
        if claim["claim_id"] not in claim_ids:
            decide(claim["claim_id"])


def claim(claim_id):
    return api.fetch(f"/claims/{claim_id}")


def approvals(implementation="langchain"):
    """A fresh claim agent for each claim, approving it."""
    return Models(claim=lambda c: stub(implementation, 420.0, claim_id=c))


def scripts(*models_in_turn):
    """Each claim's models, one for each time it's worked; the rest approve."""
    queues = {claim_id: iter(models) for claim_id, models in models_in_turn}

    def model(claim_id):
        if claim_id in queues:
            return next(queues[claim_id])
        return stub("langchain", 420.0, claim_id=claim_id)

    return Models(claim=model)


@pytest.fixture(autouse=True)
def quick_retries(monkeypatch):
    """Retry at once in tests, rather than after 20 seconds."""
    monkeypatch.setattr(
        dispatcher,
        "RETRY",
        RetryPolicy(retry_on=main.RETRYABLE, initial_interval=0.01, max_attempts=3),
    )


def dispatch(models, n=3):
    lines = []
    dispatch_id = dispatcher.dispatch(n, models, lines.append)
    return dispatch_id, lines


def test_claims_are_chosen_in_progress_first_then_oldest_submitted(requests_made):
    api.start_claim("CLM-1020")
    queue = api.fetch("/claims")
    oldest_first = sorted(
        (c for c in queue if c["status"] == "waiting"),
        key=lambda c: (c["submitted_on"], c["claim_id"]),
    )
    assert dispatcher.claims_to_work() == ["CLM-1020"] + [
        c["claim_id"] for c in oldest_first
    ]
    assert [c["claim_id"] for c in queue] != dispatcher.claims_to_work()[1:]


def test_a_dispatch_works_every_claim_with_never_more_than_n_at_once(
    requests_made, monkeypatch
):
    active, peak, lock = [0], [0], threading.Lock()
    real = main.run

    def tracked(claim_id, llm=None, dispatch_id=None):
        with lock:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
        time.sleep(0.05)
        try:
            return real(claim_id, llm, dispatch_id)
        finally:
            with lock:
                active[0] -= 1

    monkeypatch.setattr(main, "run", tracked)
    dispatch_id, lines = dispatch(approvals(), n=3)
    assert peak[0] == 3
    assert len(lines) == 25
    assert {c["status"] for c in api.fetch("/claims")} == {"decided"}
    run = api.fetch(f"/dispatches/{dispatch_id}")
    assert run["status"] == "finished"
    assert run["cost"] == pytest.approx(25 * 0.005)


def test_claims_left_in_progress_carry_on_as_the_same_attempt(requests_made):
    leave_waiting("CLM-1001", "CLM-1002")
    script = turns(420.0, "CLM-1002")
    with pytest.raises(KeyboardInterrupt):
        main.run("CLM-1002", scripted("langchain", [script[0], {"stop": True}]))
    assert dispatcher.claims_to_work() == ["CLM-1002", "CLM-1001"]

    dispatch(scripts(("CLM-1002", [scripted("langchain", script[1:])])))
    carried = claim("CLM-1002")
    assert (carried["status"], carried["attempts"]) == ("decided", 0)
    assert carried["decision"]["paid_amount"] == 420.0
    assert claim("CLM-1001")["status"] == "decided"


def test_a_rate_limit_carries_on_from_the_last_step_as_the_same_attempt(
    requests_made,
):
    leave_waiting("CLM-1001")
    script = turns(420.0)
    limited = scripted("langchain", [script[0], {"rate_limit": True}])
    _, lines = dispatch(
        scripts(("CLM-1001", [limited, scripted("langchain", script[1:])]))
    )
    assert lines == ["CLM-1001: approve $420.00."]
    claim_record = claim("CLM-1001")
    assert (claim_record["status"], claim_record["attempts"]) == ("decided", 0)
    texts = [s["text"] for s in api.fetch("/claims/CLM-1001/steps")]
    assert texts.count("Asked for get_claim") == 1
    assert len([t for t in texts if t.startswith("record_decision(")]) == 1
    assert any(t.startswith("Paused: RateLimited") for t in texts)
    assert not checkpoints.has_thread("CLM-1001-attempt-2")


def test_a_claim_still_rate_limited_stays_in_progress_and_the_rest_go_on(
    requests_made,
):
    leave_waiting("CLM-1001", "CLM-1002")
    limited = [scripted("langchain", [{"rate_limit": True}]) for _ in range(3)]
    dispatch_id, lines = dispatch(scripts(("CLM-1001", limited)))
    assert (
        "CLM-1001: failed (RateLimited: Error code: 429 - too many requests)."
        " It stays in progress to carry on." in lines
    )
    assert "CLM-1002: approve $420.00." in lines
    assert (claim("CLM-1001")["status"], claim("CLM-1001")["attempts"]) == (
        "in_progress",
        0,
    )
    assert api.fetch(f"/dispatches/{dispatch_id}")["status"] == "finished"
    # The next dispatch carries it on, still as the first attempt.
    assert dispatcher.claims_to_work() == ["CLM-1001"]


def test_a_failed_claim_is_tried_once_more_in_the_same_dispatch(requests_made):
    leave_waiting("CLM-1001")
    failing = stub("langchain", 0, fail=True)
    _, lines = dispatch(scripts(("CLM-1001", [failing, stub("langchain", 420.0)])))
    assert lines == ["CLM-1001: approve $420.00."]
    assert (claim("CLM-1001")["status"], claim("CLM-1001")["attempts"]) == (
        "decided",
        1,
    )


def test_a_claim_that_fails_twice_is_left_for_a_handler(requests_made):
    leave_waiting("CLM-1001", "CLM-1002")
    failing = [stub("langchain", 0, fail=True) for _ in range(2)]
    _, lines = dispatch(scripts(("CLM-1001", failing)))
    assert (
        "CLM-1001: failed (ModelFailure: Error code: 429 - rate limit exceeded)."
        " It failed twice and is left for a handler." in lines
    )
    assert claim("CLM-1001")["status"] == "needs_handler"
    assert claim("CLM-1002")["status"] == "decided"


def test_a_dispatch_leaves_a_claim_the_service_is_resuming(requests_made):
    leave_waiting("CLM-1001")
    api.start_claim("CLM-1001")
    with harness.resuming_claim("CLM-1001"):
        assert dispatcher.claims_to_work() == []
        line = harness.work("CLM-1001", 1, approvals())
    assert line == "CLM-1001: skipped, the agent is paying it after its sign-off."
    assert dispatcher.claims_to_work() == ["CLM-1001"]


def test_an_empty_queue_finishes_at_once(requests_made):
    leave_waiting()
    dispatch_id, lines = dispatch(approvals())
    assert lines == []
    assert api.fetch(f"/dispatches/{dispatch_id}")["status"] == "finished"


def test_the_openai_implementation_is_dispatched_too(implementation):
    leave_waiting("CLM-1001")
    _, lines = dispatch(approvals(implementation))
    assert lines == ["CLM-1001: approve $420.00."]


def test_each_claim_run_gets_a_saver_of_its_own(monkeypatch):
    pool = object()
    monkeypatch.setenv("DATABASE_URL", "postgresql://example/db")
    monkeypatch.setattr(checkpoints, "pool_for", lambda where: pool)
    first, second = checkpoints.saver(), checkpoints.saver()
    assert first is not second
    assert first.conn is second.conn is pool  # type: ignore[attr-defined]


def test_a_claim_agent_that_stops_without_deciding_puts_the_claim_back(
    implementation,
):
    script = [
        {"calls": [("get_claim", {"claim_id": "CLM-1001"})], "cost": 0.001},
        {"text": "I could not decide.", "cost": 0.001},
    ]
    line = harness.work_one("CLM-1001", scripted(implementation, script))
    assert line == "CLM-1001: finished without a decision. It is waiting."
    assert (claim("CLM-1001")["status"], claim("CLM-1001")["attempts"]) == (
        "waiting",
        1,
    )


def test_the_command_line_needs_a_claim_id(requests_made, capsys):
    cli.main([])
    assert "start a dispatch on the dashboard" in capsys.readouterr().out
    assert {c["status"] for c in api.fetch("/claims")} == {"waiting"}


def test_rate_limits_are_retried_and_other_errors_are_not():
    assert issubclass(RateLimited, main.RETRYABLE)
    assert not issubclass(ValueError, main.RETRYABLE)


def test_a_claim_agent_that_ends_without_a_decision_is_tried_once_more(
    requests_made,
):
    leave_waiting("CLM-1001")
    undecided = scripted(
        "langchain",
        [
            {"calls": [("get_claim", {"claim_id": "CLM-1001"})], "cost": 0.001},
            {"text": "Declined, but I never recorded it.", "cost": 0.001},
        ],
    )
    _, lines = dispatch(scripts(("CLM-1001", [undecided, stub("langchain", 420.0)])))
    assert lines == ["CLM-1001: approve $420.00."]
    assert (claim("CLM-1001")["status"], claim("CLM-1001")["attempts"]) == (
        "decided",
        1,
    )
