"""Starting a dispatch through the agent's service, and what a dispatch did."""

import httpx
import pytest

from backend import agent_service


def agent_answers(monkeypatch, status=200, detail=None):
    """Stand in for the agent's service; keep what it was asked."""
    asked = []

    def answer(request):
        asked.append((request.url.path, request.read().decode()))
        if status != 200:
            return httpx.Response(status, json={"detail": detail})
        return httpx.Response(200, json={"status": "starting"})

    monkeypatch.setattr(
        agent_service,
        "client",
        lambda: httpx.Client(
            base_url="http://agent", transport=httpx.MockTransport(answer)
        ),
    )
    return asked


def test_a_start_reaches_the_agents_service_with_n(client, monkeypatch):
    asked = agent_answers(monkeypatch)
    response = client.post("/api/dispatches/start", json={"n": 7})
    assert response.json() == {"status": "starting"}
    assert asked == [("/api/dispatches", '{"n":7}')]
    # The backend writes nothing before the call: the service creates the run.
    assert client.get("/api/dispatches/latest").json() is None


def test_a_second_start_is_refused(client, monkeypatch):
    agent_answers(monkeypatch, 409, "A dispatch or evaluation is already running.")
    response = client.post("/api/dispatches/start", json={"n": 3})
    assert response.status_code == 409
    assert response.json()["detail"] == "A dispatch or evaluation is already running."


def test_a_start_says_when_the_agents_service_is_not_running(client):
    response = client.post("/api/dispatches/start", json={"n": 3})
    assert response.status_code == 503
    assert "isn't running" in response.json()["detail"]
    assert client.get("/api/dispatches/latest").json() is None


@pytest.mark.parametrize("n", [0, 26])
def test_n_is_from_1_to_25(client, monkeypatch, n):
    asked = agent_answers(monkeypatch)
    assert client.post("/api/dispatches/start", json={"n": n}).status_code == 422
    assert asked == []


def new_run(client):
    body = {
        "kind": "dispatch",
        "n": 3,
        "model": "openai/gpt-6-luna",
        "reasoning_effort": "low",
        "evaluation_set": None,
        "tiny": False,
    }
    return client.post("/api/dispatches", json=body).json()["dispatch_id"]


def decide(client, claim_id, decision, payout):
    body = {
        "decision": decision,
        "payout": payout,
        "reasons": "r",
        "policy_section": "s",
    }
    client.post(f"/api/claims/{claim_id}/start")
    client.post(f"/api/claims/{claim_id}/decision", json=body)


def test_the_summary_is_built_from_the_records(client):
    dispatch_id = new_run(client)
    claims = ["CLM-1001", "CLM-1002", "CLM-1003", "CLM-1004", "CLM-1005", "CLM-1006"]
    client.post(f"/api/dispatches/{dispatch_id}/claims", json={"claim_ids": claims})
    decide(client, "CLM-1001", "approve", 420.0)
    client.post("/api/claims/CLM-1001/payment", json={"amount": 420.0})
    decide(client, "CLM-1002", "decline", 0)
    decide(client, "CLM-1003", "refer", 0)
    decide(client, "CLM-1004", "approve", 1250.0)
    for _ in range(2):  # failed twice: left for a handler
        client.post("/api/claims/CLM-1005/start")
        client.post("/api/claims/CLM-1005/release")
    client.post("/api/claims/CLM-1006/start")  # still in progress
    assert client.get(f"/api/dispatches/{dispatch_id}").json()["summary"] is None

    client.post(f"/api/dispatches/{dispatch_id}/finish", json={"status": "finished"})
    run = client.get("/api/dispatches/latest").json()
    assert run["dispatch_id"] == dispatch_id
    assert [c["claim_id"] for c in run["claims"]] == claims
    assert [c["status"] for c in run["claims"]] == [
        "decided",
        "decided",
        "decided",
        "awaiting_signoff",
        "needs_handler",
        "in_progress",
    ]
    assert run["summary"] == {
        "decisions": {"approve": 2, "decline": 1, "refer": 1},
        "awaiting_signoff": [{"claim_id": "CLM-1004", "payout": 1250.0}],
        "needs_handler": ["CLM-1005"],
        "in_progress": ["CLM-1006"],
    }
    assert run["seconds"] >= 0


def test_runs_left_running_are_marked_stopped(client):
    first, second = new_run(client), new_run(client)
    client.post(f"/api/dispatches/{first}/finish", json={"status": "finished"})
    assert client.post("/api/dispatches/stop-running").json() == {"stopped": 1}
    assert client.get(f"/api/dispatches/{first}").json()["status"] == "finished"
    assert client.get(f"/api/dispatches/{second}").json()["status"] == "stopped"
