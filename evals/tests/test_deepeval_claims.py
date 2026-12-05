"""DeepEval scores a finished evaluation from the backend, with no model."""

import pytest
from fastapi.testclient import TestClient

from backend import db
from backend.main import app
from evals import deepeval_claims

# Made-up answers: (handler's decision, payout), (agent's decision, payout).
SCRIPT = [
    (("approve", 420.0), ("approve", 420.0)),  # right
    (("approve", 500.0), ("approve", 450.0)),  # the right decision, $50 short
    (("approve", 300.0), ("decline", 0.0)),  # wrong
    (("decline", 0.0), None),  # no decision: scored as a referral, wrong
]


@pytest.fixture
def client():
    return TestClient(app)


def finished_evaluation(client):
    """A held-out evaluation of four claims, answered as the script says."""
    claim_ids = [f"CLM-11{n:02d}" for n in range(1, 5)]
    with db.connect() as conn:
        db.run(conn, "UPDATE answer_key SET tiny = 0")
        db.run(
            conn,
            "UPDATE answer_key SET decision = :decision, payout = :payout, tiny = 1"
            " WHERE evaluation_set = 'held_out' AND claim_id = :claim_id",
            [
                {"claim_id": c, "decision": handler[0], "payout": handler[1]}
                for c, (handler, _) in zip(claim_ids, SCRIPT, strict=True)
            ],
        )
    body = {
        "kind": "evaluation",
        "n": 4,
        "model": "m",
        "reasoning_effort": "none",
        "evaluation_set": "held_out",
        "tiny": True,
    }
    evaluation_id = client.post("/api/dispatches", json=body).json()["dispatch_id"]
    copies = client.post(f"/api/evaluations/{evaluation_id}/copies").json()
    for copy, (_, agent) in zip(copies["claim_ids"], SCRIPT, strict=True):
        if agent:
            client.post(f"/api/claims/{copy}/start")
            decision = {"decision": agent[0], "payout": agent[1]}
            client.post(
                f"/api/claims/{copy}/decision",
                json={**decision, "reasons": "r", "policy_section": "s"},
            )
    client.post(f"/api/dispatches/{evaluation_id}/finish", json={"status": "finished"})
    return evaluation_id


def test_each_claim_is_a_test_case_with_both_answers(client):
    evaluation_id = finished_evaluation(client)
    evaluation = client.get(f"/api/evaluations/{evaluation_id}").json()
    cases = deepeval_claims.test_cases(evaluation)
    assert [c.name for c in cases] == ["CLM-1101", "CLM-1102", "CLM-1103", "CLM-1104"]
    assert (cases[1].actual_output, cases[1].expected_output) == (
        "approve $450.00",
        "approve $500.00",
    )
    assert cases[3].actual_output == "refer $0.00"


def test_deepeval_grades_each_claim_and_gives_pass_rates(client):
    evaluation_id = finished_evaluation(client)
    evaluation = client.get(f"/api/evaluations/{evaluation_id}").json()
    rates = deepeval_claims.pass_rates(deepeval_claims.test_cases(evaluation))
    assert rates == {"right_decision": 2 / 4, "payout_within_a_dollar": 1 / 4}


def test_scoring_fails_when_a_score_is_below_its_threshold(client, capsys, monkeypatch):
    evaluation_id = finished_evaluation(client)
    assert deepeval_claims.score(client, evaluation_id) == 1
    out = capsys.readouterr().out
    assert "4 claims scored by DeepEval" in out
    assert "FAILED: right_decision 50% is below 58%" in out
    # Precision: 2 of the agent's 2 approvals; recall: 2 of the handler's 3.
    assert "precision                 100%" in out
    assert "recall                     67%" in out

    monkeypatch.setattr(
        deepeval_claims,
        "thresholds",
        lambda: {"right_decision": 0.5, "precision": 0.9},
    )
    assert deepeval_claims.score(client, None) == 0
    assert "PASSED every threshold" in capsys.readouterr().out


def test_a_score_that_cant_be_worked_out_falls_short():
    assert deepeval_claims.shortfalls({"precision": None}, {"precision": 0.7}) == [
        "precision – is below 70%"
    ]


def test_scoring_needs_a_finished_evaluation(client):
    with pytest.raises(SystemExit, match="No finished evaluation"):
        deepeval_claims.score(client, None)
