"""Scoring an evaluation from our records, and keeping the answer key out of reach."""

import json
from contextlib import contextmanager
from pathlib import Path

import pytest

from backend import db, evaluations, langfuse_scores
from backend.tests.test_runs import agent_answers

EVALS = Path(__file__).parent.parent.parent / "data" / "evals"


def new_evaluation(client, evaluation_set="held_out", tiny=True):
    body = {
        "kind": "evaluation",
        "n": 5,
        "model": "openai/gpt-6-luna",
        "reasoning_effort": "low",
        "evaluation_set": evaluation_set,
        "tiny": tiny,
    }
    evaluation_id = client.post("/api/dispatches", json=body).json()["dispatch_id"]
    copies = client.post(f"/api/evaluations/{evaluation_id}/copies").json()
    return evaluation_id, copies["claim_ids"]


# The handler's answer and the agent's, for six held-out claims, worked by hand.
SCRIPT = [
    # (handler's decision, payout), (agent's decision, payout), mistake cost
    (("approve", 420.0), ("approve", 420.0), 0),  # right
    (("approve", 500.0), ("approve", 450.0), 50),  # the right decision, $50 short
    (("approve", 300.0), ("decline", 0.0), 1500),  # a wrongful decline
    (("decline", 0.0), ("refer", 0.0), 50),  # a needless referral
    (("refer", 0.0), ("approve", 1200.0), 1200),  # a wrongful approval, held
    (("decline", 0.0), None, 50),  # no decision: counts as a referral
]


@pytest.fixture
def scripted_key(client):
    """Make the held-out set's tiny claims six whose answers the test knows."""
    claim_ids = [f"CLM-11{n:02d}" for n in range(1, 7)]
    with db.connect() as conn:
        db.run(conn, "UPDATE answer_key SET tiny = 0")
        db.run(
            conn,
            "UPDATE answer_key SET decision = :decision, payout = :payout, tiny = 1"
            " WHERE evaluation_set = 'held_out' AND claim_id = :claim_id",
            [
                {"claim_id": claim_id, "decision": handler[0], "payout": handler[1]}
                for claim_id, (handler, _, _) in zip(claim_ids, SCRIPT, strict=True)
            ],
        )
    return claim_ids


def answer(client, claim_id, decision, payout):
    client.post(f"/api/claims/{claim_id}/start")
    body = {
        "decision": decision,
        "payout": payout,
        "reasons": "r",
        "policy_section": "s",
    }
    client.post(f"/api/claims/{claim_id}/decision", json=body)


def model_step(cost):
    return {
        "kind": "model",
        "text": "Replied",
        "seconds": 1,
        "input_tokens": 10,
        "output_tokens": 1,
        "cost": cost,
        "dispatch_id": None,
    }


def run(seconds):
    return {
        "implementation": "langchain",
        "model": "openai/gpt-6-luna",
        "reasoning_effort": "low",
        "dispatch_id": None,
        "seconds": seconds,
        "input_tokens": 0,
        "output_tokens": 0,
        "cost": 0,
    }


def test_the_measures_match_ones_worked_out_by_hand(client, scripted_key):
    evaluation_id, copies = new_evaluation(client)
    assert copies == [f"EV{evaluation_id}-{c}" for c in scripted_key]
    for copy, (_, agent, _) in zip(copies, SCRIPT, strict=True):
        if agent:
            answer(client, copy, *agent)
    client.post(f"/api/claims/{copies[0]}/steps", json=model_step(0.01))
    client.post(f"/api/claims/{copies[1]}/steps", json=model_step(0.02))
    client.post(f"/api/claims/{copies[0]}/runs", json=run(10))
    client.post(f"/api/claims/{copies[2]}/runs", json=run(20))
    client.post(f"/api/dispatches/{evaluation_id}/finish", json={"status": "finished"})

    evaluation = client.get(f"/api/evaluations/{evaluation_id}").json()
    measures = evaluation["measures"]
    assert measures["claims"] == 6
    assert measures["decision_accuracy"] == pytest.approx(2 / 6)
    assert measures["accuracy"] == pytest.approx(1 / 6)
    assert measures["precision"] == pytest.approx(2 / 3)  # claims 1, 2 and 5 approved
    assert measures["recall"] == pytest.approx(2 / 3)  # claims 1, 2 and 3 to approve
    # Chance agreement: (3x3 + 1x2 + 2x1) / 36 = 13/36, against 12/36 observed.
    assert measures["kappa"] == pytest.approx(-1 / 23)
    assert measures["confusion"] == {
        "approve": {"approve": 2, "decline": 1, "refer": 0},
        "decline": {"approve": 0, "decline": 0, "refer": 2},
        "refer": {"approve": 1, "decline": 0, "refer": 0},
    }
    assert measures["cost_of_mistakes"] == 0 + 50 + 1500 + 50 + 1200 + 50
    assert measures["straight_through"] == pytest.approx(4 / 6)
    assert measures["cost_per_claim"] == pytest.approx(0.03 / 6)
    assert measures["seconds_per_claim"] == pytest.approx(30 / 6)
    assert measures["run_seconds"] >= 0
    costs = [c["mistake_cost"] for c in evaluation["claims"]]
    assert costs == [cost for _, _, cost in SCRIPT]
    assert [c["right"] for c in evaluation["claims"]] == [True] + [False] * 5
    last = evaluation["claims"][-1]
    assert (last["decision"], last["scored_as"]) == (None, "refer")
    assert (last["expected_decision"], last["copy_of"]) == ("decline", "CLM-1106")


def test_a_copy_holds_nothing_from_the_handlers_decisions(client):
    _, copies = new_evaluation(client, "evaluation", tiny=False)
    answers = json.loads((EVALS / "decisions.json").read_text(encoding="utf-8"))
    for copy, handler in zip(copies, answers, strict=True):
        assert copy.endswith(handler["claim_id"])
        response = client.get(f"/api/claims/{copy}")
        claim = response.json()
        assert claim["claim_id"] == copy
        assert claim["decision"] is None
        # Checked as a flag, so a failure never prints the handler's answer.
        for field in ("reason", "calculation"):
            leaked = bool(handler[field]) and str(handler[field]) in response.text
            assert not leaked, f"the handler's {field} shows on {copy}"


def test_copies_stay_out_of_the_queue_and_cannot_be_signed_off(client):
    before = client.get("/api/claims").json(), client.get("/api/summary").json()
    evaluation_id, copies = new_evaluation(client)
    answer(client, copies[0], "approve", 1250.0)
    assert client.get(f"/api/claims/{copies[0]}").json()["status"] == "awaiting_signoff"
    refused = client.post(
        f"/api/claims/{copies[0]}/sign-off", json={"handler_id": "HND-01"}
    )
    assert refused.status_code == 409
    assert "evaluation's copy" in refused.json()["detail"]
    assert (
        client.get(f"/api/claims/{copies[0]}").json()["evaluation_id"] == evaluation_id
    )
    assert (
        client.get("/api/claims").json(),
        client.get("/api/summary").json(),
    ) == before


def test_seeding_keeps_the_held_out_claims_out_of_the_queue(client):
    queue = {c["claim_id"] for c in client.get("/api/claims").json()}
    assert len(queue) == 25
    assert not any(c.startswith("CLM-11") for c in queue)
    assert client.get("/api/claims/CLM-1101").status_code == 404
    with db.connect() as conn:
        counts = db.rows(
            conn,
            "SELECT evaluation_set, COUNT(*) AS n, SUM(tiny) AS tiny"
            " FROM answer_key GROUP BY evaluation_set ORDER BY evaluation_set",
        )
    assert counts == [
        {"evaluation_set": "evaluation", "n": 25, "tiny": 5},
        {"evaluation_set": "held_out", "n": 25, "tiny": 5},
    ]


def test_only_evaluations_are_scored_or_copied(client):
    body = {
        "kind": "dispatch",
        "n": 3,
        "model": "m",
        "reasoning_effort": "none",
        "evaluation_set": None,
        "tiny": False,
    }
    dispatch_id = client.post("/api/dispatches", json=body).json()["dispatch_id"]
    assert client.get(f"/api/evaluations/{dispatch_id}").status_code == 404
    assert client.post(f"/api/evaluations/{dispatch_id}/copies").status_code == 409
    assert client.get("/api/evaluations").json() == []


def test_an_evaluation_with_no_claims_worked_has_no_measures(client):
    body = {
        "kind": "evaluation",
        "n": 5,
        "model": "m",
        "reasoning_effort": "none",
        "evaluation_set": "held_out",
        "tiny": True,
    }
    evaluation_id = client.post("/api/dispatches", json=body).json()["dispatch_id"]
    assert client.get(f"/api/evaluations/{evaluation_id}").json()["measures"] == {}


def test_a_start_reaches_the_agent_with_n_and_the_set(client, monkeypatch):
    asked = agent_answers(monkeypatch)
    body = {"n": 25, "evaluation_set": "held_out", "tiny": True}
    assert client.post("/api/evaluations/start", json=body).json() == {
        "status": "starting"
    }
    assert asked == [
        ("/api/evaluations", '{"n":25,"evaluation_set":"held_out","tiny":true}')
    ]
    assert client.get("/api/evaluations").json() == []


def test_precision_recall_and_kappa_are_none_when_they_cannot_be_worked_out():
    claims = [
        evaluations.score(
            {
                "decision": "decline",
                "payout": 0.0,
                "expected_decision": "decline",
                "expected_payout": 0.0,
                "cost": 0,
                "seconds": 0,
            }
        )
    ] * 2
    measures = evaluations.measures(claims, 1.0)
    assert (measures["precision"], measures["recall"], measures["kappa"]) == (
        None,
        None,
        None,
    )
    assert measures["decision_accuracy"] == 1


# An evaluation's scores go to Langfuse when it ends, and never the answers.


class FakeLangfuse:
    def __init__(self):
        self.scores = []
        self.sent = []
        self.flushed = False

    def create_score(self, **score):
        self.scores.append(score)

    def create_trace_id(self, seed):
        return f"trace-{seed}"

    @contextmanager
    def start_as_current_observation(self, **observation):
        self.sent.append(("observation", observation))
        yield

    def flush(self):
        self.flushed = True


@pytest.fixture
def langfuse(monkeypatch):
    fake = FakeLangfuse()
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk")
    monkeypatch.setattr(langfuse_scores, "get_client", lambda: fake)

    @contextmanager
    def attributes(**trace):
        fake.sent.append(("trace", trace))
        yield

    monkeypatch.setattr(langfuse_scores, "propagate_attributes", attributes)
    return fake


def finish(client, evaluation_id):
    body = {"status": "finished"}
    return client.post(f"/api/dispatches/{evaluation_id}/finish", json=body)


def test_a_finished_evaluation_scores_each_claim_and_the_run(
    client, scripted_key, langfuse
):
    evaluation_id, copies = new_evaluation(client)
    for copy, (_, agent, _) in zip(copies, SCRIPT, strict=True):
        if agent:
            answer(client, copy, *agent)
    assert finish(client, evaluation_id).json() == {"status": "finished"}

    by_session = {}
    for score in langfuse.scores:
        if "session_id" in score:
            by_session.setdefault(score["session_id"], {})[score["name"]] = score
    assert sorted(by_session) == sorted(f"{c}-attempt-1" for c in copies)
    third = by_session[f"{copies[2]}-attempt-1"]  # the wrongful decline
    assert (third["right"]["value"], third["decision_right"]["value"]) == (0.0, 0.0)
    assert third["mistake_cost"]["value"] == 1500.0
    assert third["right"]["data_type"] == "BOOLEAN"
    assert third["right"]["score_id"] == f"{copies[2]}-attempt-1-right"

    trace = f"trace-evaluation-{evaluation_id}"
    run = {s["name"]: s["value"] for s in langfuse.scores if s.get("trace_id") == trace}
    assert run["accuracy"] == pytest.approx(1 / 6)
    assert run["kappa"] == pytest.approx(-1 / 23)
    assert run["cost_of_mistakes"] == 2850.0
    assert {"precision", "recall", "straight_through", "run_seconds"} <= set(run)
    traces = [t for kind, t in langfuse.sent if kind == "trace"]
    assert traces[0]["tags"] == [f"dispatch-{evaluation_id}", "evaluation"]
    assert langfuse.flushed

    # Only scores: the handlers' decisions go nowhere.
    sent = repr(langfuse.scores) + repr(langfuse.sent)
    assert "expected" not in sent
    assert all(key not in sent for key in ("'decline'", "'refer'", "'approve'"))


def test_nothing_goes_to_langfuse_for_a_dispatch_or_without_keys(
    client, langfuse, monkeypatch
):
    body = {
        "kind": "dispatch",
        "n": 3,
        "model": "m",
        "reasoning_effort": "none",
        "evaluation_set": None,
        "tiny": False,
    }
    dispatch_id = client.post("/api/dispatches", json=body).json()["dispatch_id"]
    finish(client, dispatch_id)
    assert langfuse.scores == []

    monkeypatch.delenv("LANGFUSE_SECRET_KEY")
    evaluation_id, copies = new_evaluation(client)
    answer(client, copies[0], "approve", 100.0)
    finish(client, evaluation_id)
    assert langfuse.scores == []


def test_a_claim_left_for_a_handler_is_scored_on_its_last_attempt():
    claim = {"claim_id": "EV1-CLM-1101", "status": "needs_handler", "attempts": 2}
    assert langfuse_scores.session_of(claim) == "EV1-CLM-1101-attempt-2"
    claim = {"claim_id": "EV1-CLM-1101", "status": "decided", "attempts": 1}
    assert langfuse_scores.session_of(claim) == "EV1-CLM-1101-attempt-2"
