"""Evaluations: claim agents on copies of a labelled set, leaving the queue alone."""

import pytest

from agent import api, checkpoints, dispatcher, main
from agent.harness import Models
from agent.tests.stubs import scripted, stub


def approving(payout):
    """A claim agent for each copy, approving it with this payout."""
    return Models(claim=lambda c: stub("langchain", payout, claim_id=c))


def evaluate(models, evaluation_set="evaluation", tiny=True, n=5):
    lines = []
    evaluation_id = dispatcher.evaluate(n, evaluation_set, tiny, models, lines.append)
    return evaluation_id, lines


def test_an_evaluation_leaves_the_queue_as_it_was(requests_made):
    main.run("CLM-1001", stub("langchain", 420.0))  # the queue has some history
    before = api.fetch("/claims"), api.fetch("/summary")
    evaluation_id, lines = evaluate(approving(420.0))
    assert len(lines) == 5
    assert (api.fetch("/claims"), api.fetch("/summary")) == before
    assert dispatcher.claims_to_work() == [
        c["claim_id"]
        for c in sorted(
            (c for c in before[0] if c["status"] == "waiting"),
            key=lambda c: (c["submitted_on"], c["claim_id"]),
        )
    ]
    evaluation = api.fetch(f"/evaluations/{evaluation_id}")
    assert evaluation["status"] == "finished"
    assert all(
        c["claim_id"].startswith(f"EV{evaluation_id}-") for c in evaluation["claims"]
    )
    assert {c["status"] for c in evaluation["claims"]} == {"decided"}


def test_held_approvals_count_as_finished_with_their_progress_cleared(requests_made):
    evaluation_id, _ = evaluate(approving(1250.0), "held_out")
    evaluation = api.fetch(f"/evaluations/{evaluation_id}")
    assert evaluation["status"] == "finished"
    assert {c["status"] for c in evaluation["claims"]} == {"awaiting_signoff"}
    assert {c["decision"] for c in evaluation["claims"]} == {"approve"}
    for claim in evaluation["claims"]:
        assert not checkpoints.has_thread(f"{claim['claim_id']}-attempt-1")
        assert claim["paid_amount"] is None
    assert evaluation["measures"]["claims"] == 5
    # Nobody can sign them off.
    copy = evaluation["claims"][0]["claim_id"]
    refused = api.call("POST", f"/claims/{copy}/sign-off", {"handler_id": "HND-01"})
    assert refused.status_code == 409


def test_an_evaluation_records_its_set_model_and_each_claims_work(requests_made):
    evaluation_id, _ = evaluate(approving(420.0), "held_out", tiny=False, n=4)
    evaluation = api.fetch(f"/evaluations/{evaluation_id}")
    assert (
        evaluation["evaluation_set"],
        evaluation["tiny"],
        evaluation["n"],
        evaluation["model"],
        evaluation["reasoning_effort"],
    ) == ("held_out", False, 4, "openai/gpt-6-luna", "low")
    assert len(evaluation["claims"]) == 25
    for claim in evaluation["claims"]:
        assert (claim["decision"], claim["payout"]) == ("approve", 420.0)
        assert claim["reasons"] == "A covered delay."
        assert claim["cost"] == pytest.approx(0.005)
        assert claim["seconds"] > 0
        assert claim["copy_of"].startswith("CLM-11")
    measures = evaluation["measures"]
    assert measures["cost_per_claim"] == pytest.approx(0.005)
    assert measures["run_seconds"] >= 0
    listed = api.fetch("/evaluations")
    assert [e["dispatch_id"] for e in listed] == [evaluation_id]
    assert "claims" not in listed[0]


def test_a_dispatch_never_carries_on_an_evaluations_copies(requests_made):
    script = [
        {"calls": [("get_claim", {"claim_id": "x"})], "cost": 0.0},
        {"stop": True},
    ]

    with pytest.raises(KeyboardInterrupt):
        evaluate(Models(claim=lambda c: scripted("langchain", script)), n=1)
    stopped = api.fetch("/evaluations")[0]
    assert stopped["status"] == "stopped"
    assert all(not c.startswith("EV") for c in dispatcher.claims_to_work())
