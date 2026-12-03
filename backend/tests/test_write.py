import sqlite3
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
from fastapi.testclient import TestClient

from backend import agent_service, db
from backend.main import INSTRUCTIONS, app

CLAIM = "/api/claims/CLM-1001"


def decide(client, decision="approve", payout=420.0):
    return client.post(
        f"{CLAIM}/decision",
        json={
            "decision": decision,
            "payout": payout,
            "reasons": "Covered delay.",
            "policy_section": "Section 3, Trip Delay",
        },
    )


def note(text):
    return {
        "kind": "note",
        "text": text,
        "seconds": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "cost": 0,
        "dispatch_id": None,
    }


def status(client):
    return client.get(CLAIM).json()["status"]


def test_start_moves_the_claim_to_in_progress(client):
    assert client.post(f"{CLAIM}/start").json() == {"status": "in_progress"}
    assert status(client) == "in_progress"
    assert client.post(f"{CLAIM}/start").status_code == 409


def test_steps_come_back_in_order(client):
    for text in ("Read the claim", "Read the policy"):
        client.post(f"{CLAIM}/steps", json=note(text))
    steps = client.get(f"{CLAIM}/steps").json()
    assert [s["text"] for s in steps] == ["Read the claim", "Read the policy"]


def test_steps_on_an_unknown_claim_are_404(client):
    assert client.get("/api/claims/CLM-9999/steps").status_code == 404


def test_approval_under_the_limit_is_decided_and_paid(client):
    client.post(f"{CLAIM}/start")
    assert decide(client).json() == {"status": "decided"}
    response = client.post(f"{CLAIM}/payment", json={"amount": 420.0})
    assert response.json() == {"status": "paid", "amount": 420.0}
    decision = client.get(CLAIM).json()["decision"]
    assert decision["paid_amount"] == 420.0
    assert decision["policy_section"] == "Section 3, Trip Delay"
    assert client.get("/api/claims").json()[0]["decision"] == "approve"


def test_approval_over_the_limit_waits_for_sign_off(client):
    assert decide(client, payout=1250.0).json()["status"] == "awaiting_signoff"
    response = client.post(f"{CLAIM}/payment", json={"amount": 1250.0})
    assert response.status_code == 409
    assert "sign-off" in response.json()["detail"]
    assert client.get(CLAIM).json()["decision"]["paid_amount"] is None


def test_sign_off_records_who_and_when_and_leaves_the_payment_to_the_agent(client):
    decide(client, payout=1250.0)
    response = client.post(f"{CLAIM}/sign-off", json={"handler_id": "HND-01"})
    assert response.json() == {"status": "in_progress", "signed_off_by": "HND-01"}
    claim = client.get(CLAIM).json()
    assert claim["status"] == "in_progress"
    assert claim["decision"]["signed_off_by"] == "HND-01"
    assert claim["decision"]["signed_off_at"]
    assert claim["decision"]["paid_amount"] is None
    paid = client.post(f"{CLAIM}/payment", json={"amount": 1250.0})
    assert paid.json() == {"status": "paid", "amount": 1250.0}
    claim = client.get(CLAIM).json()
    assert claim["status"] == "decided"
    assert claim["decision"]["paid_at"]
    paid_twice = client.post(f"{CLAIM}/payment", json={"amount": 1250.0})
    assert paid_twice.json()["decision"]["paid_amount"] == 1250.0


def test_a_sign_off_reaches_the_agent_once_it_is_saved(client, monkeypatch):
    seen = []

    def the_agent(request):
        # The sign-off is already saved when the agent hears of it.
        seen.append((request.url.path, client.get(CLAIM).json()["status"]))
        return httpx.Response(200, json={"status": "resuming"})

    monkeypatch.setattr(
        agent_service,
        "client",
        lambda: httpx.Client(
            base_url="http://agent", transport=httpx.MockTransport(the_agent)
        ),
    )
    decide(client, payout=1250.0)
    client.post(f"{CLAIM}/sign-off", json={"handler_id": "HND-01"})
    assert seen == [("/api/claims/CLM-1001/resume", "in_progress")]


def test_a_signed_off_claim_is_never_released(client):
    decide(client, payout=1250.0)
    client.post(f"{CLAIM}/sign-off", json={"handler_id": "HND-01"})
    assert client.post(f"{CLAIM}/release").status_code == 409
    assert status(client) == "in_progress"


def test_a_sign_off_stands_when_the_agent_cannot_be_reached(client):
    decide(client, payout=1250.0)
    response = client.post(f"{CLAIM}/sign-off", json={"handler_id": "HND-01"})
    assert response.status_code == 200
    assert client.get(CLAIM).json()["decision"]["signed_off_by"] == "HND-01"


def test_sign_off_needs_a_claim_waiting_for_it(client):
    decide(client)
    response = client.post(f"{CLAIM}/sign-off", json={"handler_id": "HND-01"})
    assert response.status_code == 409


def test_sign_off_needs_a_known_handler(client):
    decide(client, payout=1250.0)
    response = client.post(f"{CLAIM}/sign-off", json={"handler_id": "HND-99"})
    assert response.status_code == 404


@pytest.mark.parametrize("decision", ["decline", "refer"])
def test_only_approved_claims_are_paid(client, decision):
    decide(client, decision=decision, payout=420.0)
    assert client.get(CLAIM).json()["decision"]["payout"] == 0.0
    response = client.post(f"{CLAIM}/payment", json={"amount": 0.0})
    assert response.status_code == 409


def test_payment_must_match_the_payout(client):
    decide(client)
    response = client.post(f"{CLAIM}/payment", json={"amount": 999.0})
    assert response.status_code == 409


def test_unknown_decision_is_rejected(client):
    assert decide(client, decision="maybe").status_code == 422


def test_a_claim_is_decided_once(client):
    decide(client)
    assert decide(client, decision="decline").status_code == 409
    assert decide(client, payout=400.0).status_code == 409


def test_the_same_decision_again_returns_the_claim(client):
    decide(client, payout=1250.0)
    again = decide(client, payout=1250.0)
    assert again.status_code == 200
    assert again.json()["status"] == "awaiting_signoff"
    assert again.json()["decision"]["payout"] == 1250.0
    assert client.get("/api/summary").json()["decisions"]["approve"] == 1


def test_a_second_payment_returns_the_claim_and_pays_nothing_more(client):
    decide(client)
    client.post(f"{CLAIM}/payment", json={"amount": 420.0})
    again = client.post(f"{CLAIM}/payment", json={"amount": 420.0})
    assert again.status_code == 200
    assert again.json()["decision"]["paid_amount"] == 420.0
    assert client.get("/api/summary").json()["money"]["paid"] == 420.0
    wrong = client.post(f"{CLAIM}/payment", json={"amount": 840.0})
    assert wrong.status_code == 409


def test_the_claim_agents_instructions(client):
    instructions = client.get("/api/instructions").json()
    assert instructions["claim"] == (INSTRUCTIONS / "claim.md").read_text(
        encoding="utf-8"
    )
    assert "record_decision" in instructions["claim"]
    assert "read_section" in instructions["claim"]
    assert set(instructions) == {"claim"}


def test_runs_are_recorded(client):
    run = {
        "implementation": "langchain",
        "model": "openai/gpt-6-luna",
        "reasoning_effort": "low",
        "dispatch_id": None,
        "seconds": 12.5,
        "input_tokens": 9000,
        "output_tokens": 400,
        "cost": 0.0123,
    }
    assert client.post(f"{CLAIM}/runs", json=run).json() == {"status": "recorded"}
    (recorded,) = client.get(CLAIM).json()["runs"]
    assert {k: recorded[k] for k in run} == run


def test_concurrent_reads_and_writes(client):
    def read_and_write(i):
        wording = client.get("/api/policy-wording").status_code
        step = client.post(f"{CLAIM}/steps", json=note(f"step {i}")).status_code
        return wording, step

    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(read_and_write, range(40)))
    assert set(results) == {(200, 200)}
    assert len(client.get(f"{CLAIM}/steps").json()) == 40


def test_release_puts_a_failed_claim_back_in_the_queue(client):
    client.post(f"{CLAIM}/start")
    client.post(f"{CLAIM}/steps", json=note("Stopped: rate limited"))
    assert client.post(f"{CLAIM}/release").json() == {
        "status": "waiting",
        "attempts": 1,
    }
    assert status(client) == "waiting"
    assert [s["text"] for s in client.get(f"{CLAIM}/steps").json()] == [
        "Stopped: rate limited"
    ]
    assert client.post(f"{CLAIM}/start").json() == {"status": "in_progress"}


@pytest.mark.parametrize("payout", [None, 420.0, 1250.0])
def test_release_needs_a_claim_in_progress(client, payout):
    if payout is not None:
        decide(client, payout=payout)
    assert client.post(f"{CLAIM}/release").status_code == 409


def test_steps_keep_their_kind_time_tokens_and_cost(client):
    step = {
        "kind": "model",
        "text": "Asked for get_claim",
        "seconds": 1.25,
        "input_tokens": 900,
        "output_tokens": 40,
        "cost": 0.0002,
        "dispatch_id": None,
    }
    client.post(f"{CLAIM}/steps", json=step)
    (recorded,) = client.get(f"{CLAIM}/steps").json()
    assert {k: recorded[k] for k in step} == step


def test_unknown_step_kind_is_rejected(client):
    assert (
        client.post(f"{CLAIM}/steps", json={**note("x"), "kind": "dream"}).status_code
        == 422
    )


def test_startup_upgrades_an_older_database(tmp_path, monkeypatch):
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "old.db"))
    with sqlite3.connect(db.path()) as conn:
        conn.executescript(db.SCHEMA)
        conn.execute("INSERT INTO claims VALUES ('CLM-1001', 0, 'decided', '{}')")
        conn.execute("INSERT INTO steps (claim_id, text) VALUES ('CLM-1001', 'old')")
    with TestClient(app) as client:
        (step,) = client.get(f"{CLAIM}/steps").json()
    assert step["text"] == "old"
    assert step["kind"] == "note"
    assert step["seconds"] == 0


def test_summary_of_a_fresh_queue(client):
    summary = client.get("/api/summary").json()
    assert summary == {
        "statuses": {
            "waiting": 25,
            "in_progress": 0,
            "awaiting_signoff": 0,
            "decided": 0,
            "needs_handler": 0,
        },
        "decisions": {"approve": 0, "decline": 0, "refer": 0},
        "money": {"approved": 0, "paid": 0, "awaiting_signoff": 0},
        "runs": [],
    }


def test_summary_after_decisions_payments_and_runs(client):
    decide(client)
    client.post(f"{CLAIM}/payment", json={"amount": 420.0})
    client.post(
        "/api/claims/CLM-1002/decision",
        json={
            "decision": "approve",
            "payout": 1250.0,
            "reasons": "r",
            "policy_section": "s",
        },
    )
    client.post(
        "/api/claims/CLM-1003/decision",
        json={
            "decision": "decline",
            "payout": 0,
            "reasons": "r",
            "policy_section": "s",
        },
    )
    run = {
        "model": "m",
        "reasoning_effort": "none",
        "dispatch_id": None,
        "input_tokens": 100,
        "output_tokens": 10,
        "cost": 0.001,
    }
    client.post(
        f"{CLAIM}/runs", json={**run, "implementation": "langchain", "seconds": 4}
    )
    client.post(
        "/api/claims/CLM-1002/runs",
        json={**run, "implementation": "langchain", "seconds": 6},
    )
    client.post(
        "/api/claims/CLM-1003/runs",
        json={**run, "implementation": "openai", "seconds": 3},
    )
    summary = client.get("/api/summary").json()
    assert summary["statuses"] == {
        "waiting": 22,
        "in_progress": 0,
        "awaiting_signoff": 1,
        "decided": 2,
        "needs_handler": 0,
    }
    assert summary["decisions"] == {"approve": 2, "decline": 1, "refer": 0}
    assert summary["money"] == {
        "approved": 1670.0,
        "paid": 420.0,
        "awaiting_signoff": 1250.0,
    }
    langchain, openai = summary["runs"]
    assert langchain == {
        "implementation": "langchain",
        "runs": 2,
        "seconds": 10.0,
        "average_seconds": 5.0,
        "input_tokens": 200,
        "output_tokens": 20,
        "cost": pytest.approx(0.002),
    }
    assert openai["implementation"] == "openai"
    assert openai["runs"] == 1


def comparison(batch, implementation, decision="approve", payout=420.0):
    return {
        "batch": batch,
        "claim_id": "CLM-1001",
        "implementation": implementation,
        "model": "m",
        "decision": decision,
        "payout": payout,
        "reasons": "r",
        "policy_section": "s",
        "seconds": 5.0,
        "input_tokens": 100,
        "output_tokens": 10,
        "cost": 0.001,
        "steps": [note("Finished")],
    }


def test_comparisons_list_only_the_latest_batch(client):
    client.post("/api/comparisons", json=comparison("a", "langchain"))
    client.post("/api/comparisons", json=comparison("b", "openai", "decline", 0))
    client.post("/api/comparisons", json=comparison("b", "langchain"))
    rows = client.get("/api/comparisons").json()
    assert [(r["batch"], r["implementation"]) for r in rows] == [
        ("b", "langchain"),
        ("b", "openai"),
    ]
    assert rows[0]["steps"][0]["text"] == "Finished"
    assert status(client) == "waiting"


def test_no_comparisons_yet(client):
    assert client.get("/api/comparisons").json() == []


def test_a_comparison_needs_a_known_claim(client):
    body = {**comparison("a", "openai"), "claim_id": "CLM-9999"}
    assert client.post("/api/comparisons", json=body).status_code == 404


def test_a_second_failure_leaves_the_claim_for_a_handler(client):
    client.post(f"{CLAIM}/start")
    client.post(f"{CLAIM}/release")
    client.post(f"{CLAIM}/start")
    release = client.post(f"{CLAIM}/release").json()
    assert release == {"status": "needs_handler", "attempts": 2}
    claim = client.get(CLAIM).json()
    assert (claim["status"], claim["attempts"]) == ("needs_handler", 2)
    assert client.post(f"{CLAIM}/start").status_code == 409
    assert client.get("/api/summary").json()["statuses"]["needs_handler"] == 1


def test_a_released_claim_is_never_decided_or_paid_twice(client):
    client.post(f"{CLAIM}/start")
    decide(client, payout=420.0)
    client.post(f"{CLAIM}/payment", json={"amount": 420.0})
    assert client.post(f"{CLAIM}/release").status_code == 409
    assert decide(client).json()["status"] == "decided"
    assert decide(client, decision="decline").status_code == 409
    paid = client.post(f"{CLAIM}/payment", json={"amount": 420.0}).json()
    assert paid["decision"]["paid_amount"] == 420.0
    assert client.get("/api/summary").json()["money"]["paid"] == 420.0


def test_startup_adds_attempts_to_an_older_database(tmp_path, monkeypatch):
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "old.db"))
    with sqlite3.connect(db.path()) as conn:
        conn.executescript(db.SCHEMA)
        conn.execute("INSERT INTO claims VALUES ('CLM-1001', 0, 'waiting', '{}')")
    with TestClient(app) as client:
        assert client.post(f"{CLAIM}/start").status_code == 200
        assert client.post(f"{CLAIM}/release").json()["attempts"] == 1


def new_run(client, n=3, **changes):
    body = {
        "kind": "dispatch",
        "n": n,
        "model": "openai/gpt-6-luna",
        "reasoning_effort": "low",
        "evaluation_set": None,
        "tiny": False,
        **changes,
    }
    return client.post("/api/dispatches", json=body)


def test_a_dispatch_keeps_its_claims_and_how_it_ended(client):
    dispatch_id = new_run(client).json()["dispatch_id"]
    claims = {"claim_ids": ["CLM-1002", "CLM-1001"]}
    path = f"/api/dispatches/{dispatch_id}"
    assert client.post(f"{path}/claims", json=claims).status_code == 200
    run = client.get(path).json()
    assert (run["kind"], run["n"], run["status"]) == ("dispatch", 3, "running")
    assert run["finished_at"] is None
    assert client.post(f"{path}/finish", json={"status": "stopped"}).json() == {
        "status": "stopped"
    }
    run = client.get(path).json()
    assert (run["status"], bool(run["finished_at"])) == ("stopped", True)


def test_bad_runs_are_refused(client):
    assert new_run(client, n=0).status_code == 422
    assert new_run(client, n=26).status_code == 422
    assert new_run(client, kind="queue").status_code == 422
    claims = {"claim_ids": ["CLM-1001"]}
    assert client.post("/api/dispatches/99/claims", json=claims).status_code == 404
    finish = {"status": "finished"}
    assert client.post("/api/dispatches/99/finish", json=finish).status_code == 404


def test_seeding_drops_the_queue_agents_old_tables(tmp_path, monkeypatch):
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "old.db"))
    with sqlite3.connect(db.path()) as conn:
        conn.executescript(db.SCHEMA)
        conn.execute("CREATE TABLE queue_runs (run_id INTEGER PRIMARY KEY)")
        conn.execute("CREATE TABLE todos (run_id INTEGER REFERENCES queue_runs)")
    db.seed()
    with sqlite3.connect(db.path()) as conn:
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master")}
    assert not tables & {"todos", "queue_runs"}
