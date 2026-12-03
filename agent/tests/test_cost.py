"""The model, and the cost and time of every claim, recorded with its run."""

import itertools

import pytest
from fastapi.testclient import TestClient

from agent import api, main, service, tracing
from agent.harness import Models
from agent.tests.stubs import stub
from backend import main as backend


def new_dispatch(n=3):
    """Record the start of a dispatch, as the agent's service does."""
    run = {
        "kind": "dispatch",
        "n": n,
        "model": main.model_name(),
        "reasoning_effort": main.effort_label(),
        "evaluation_set": None,
        "tiny": False,
    }
    return api.send("/dispatches", run)["dispatch_id"]


def test_the_default_model_is_gpt_6_luna_at_low_effort(requests_made):
    assert main.model_name() == "openai/gpt-6-luna"
    assert main.effort_label() == "low"
    main.run("CLM-1001", stub("langchain", 420.0))
    (run,) = api.fetch("/claims/CLM-1001")["runs"]
    assert (run["model"], run["reasoning_effort"]) == ("openai/gpt-6-luna", "low")


def test_another_model_runs_with_no_reasoning_effort(requests_made, monkeypatch):
    monkeypatch.setenv("MODEL_NAME", "openrouter/free")
    main.run("CLM-1001", stub("langchain", 420.0))
    (run,) = api.fetch("/claims/CLM-1001")["runs"]
    assert (run["model"], run["reasoning_effort"]) == ("openrouter/free", "none")


def test_cost_and_tokens_are_recorded_with_their_run(implementation):
    dispatch_id = new_dispatch()
    main.run("CLM-1001", stub(implementation, 420.0), dispatch_id)
    with pytest.raises(Exception, match="429"):
        main.run("CLM-1002", stub(implementation, 0, True, "CLM-1002"), dispatch_id)
    main.run("CLM-1003", stub(implementation, 420.0, claim_id="CLM-1003"))

    for claim_id in ("CLM-1001", "CLM-1002"):
        assert {s["dispatch_id"] for s in api.fetch(f"/claims/{claim_id}/steps")} == {
            dispatch_id
        }
        (run,) = api.fetch(f"/claims/{claim_id}")["runs"]
        assert run["dispatch_id"] == dispatch_id
    (outside,) = api.fetch("/claims/CLM-1003")["runs"]
    assert outside["dispatch_id"] is None

    # Four model calls on the approval, one before the failure: the failed
    # attempt's cost is the dispatch's too, and the claim outside it isn't.
    totals = api.fetch(f"/dispatches/{dispatch_id}")
    assert totals["cost"] == pytest.approx(0.005 + 0.001)
    assert totals["input_tokens"] == 5 * 100
    assert totals["output_tokens"] == 5 * 10
    assert totals["status"] == "running"


@pytest.fixture
def clock(monkeypatch):
    """A clock that moves a second each time it's read, and an hour on request."""
    ticks = itertools.count()
    offset = [0.0]
    monkeypatch.setattr(main.time, "perf_counter", lambda: next(ticks) + offset[0])
    return offset


def test_time_leaves_out_the_wait_for_a_sign_off(requests_made, clock, monkeypatch):
    monkeypatch.setattr(backend, "agent", lambda: TestClient(service.app))
    monkeypatch.setattr(service, "models", Models(claim=lambda c: stub("langchain", 0)))
    dispatch_id = new_dispatch()
    main.run("CLM-1001", stub("langchain", 1250.0), dispatch_id)
    assert api.fetch("/claims/CLM-1001")["status"] == "awaiting_signoff"

    clock[0] += 3600  # the handler takes an hour to sign it off
    api.send("/claims/CLM-1001/sign-off", {"handler_id": "HND-01"})

    claim = api.fetch("/claims/CLM-1001")
    assert claim["status"] == "decided"
    before, after = claim["runs"]
    assert before["seconds"] < 60
    assert after["seconds"] < 60
    # The resume after the sign-off has no run of its own to join, so it counts
    # with no run; the dispatch keeps the agent's work before the pause.
    assert api.fetch(f"/dispatches/{dispatch_id}")["claim_seconds"] < 60


def test_each_claims_trace_is_tagged_with_its_run(requests_made, monkeypatch):
    sessions = []
    real = main.claim_graph.run

    def spy(graph, job, graph_input, callbacks, metadata):
        sessions.append(metadata)
        return real(graph, job, graph_input, callbacks, metadata)

    monkeypatch.setattr(main.claim_graph, "run", spy)
    main.run("CLM-1001", stub("langchain", 420.0), 7)
    main.run("CLM-1002", stub("langchain", 420.0, claim_id="CLM-1002"))
    assert sessions == [
        {
            "langfuse_session_id": "CLM-1001-attempt-1",
            "langfuse_tags": ["CLM-1001", "dispatch-7"],
        },
        {
            "langfuse_session_id": "CLM-1002-attempt-1",
            "langfuse_tags": ["CLM-1002"],
        },
    ]
    assert tracing.run_tag(7) == "dispatch-7"


def test_an_unknown_run_is_not_found(requests_made):
    assert api.call("GET", "/dispatches/99").status_code == 404
