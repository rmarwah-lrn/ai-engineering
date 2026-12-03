import pytest
from fastapi.testclient import TestClient

from agent import __main__ as cli
from agent import api, checkpoints, main, service
from agent.harness import Models
from agent.tests.stubs import stub
from backend import main as backend


@pytest.fixture
def agent_service(requests_made, monkeypatch):
    """The backend calls the agent's service in-process, which can't call a model."""
    monkeypatch.setattr(backend, "agent", lambda: TestClient(service.app))
    monkeypatch.setattr(service, "models", Models(claim=lambda c: stub("langchain", 0)))
    return requests_made


def steps():
    return [s["text"] for s in api.fetch("/claims/CLM-1001/steps")]


def held_claim():
    """An approval over the limit, paused at the approval node."""
    main.run("CLM-1001", stub("langchain", 1250.0))
    return api.fetch("/claims/CLM-1001")


def sign_off(handler_id="HND-01"):
    return api.send("/claims/CLM-1001/sign-off", {"handler_id": handler_id})


def test_an_approval_over_the_limit_pauses_before_the_payment(requests_made):
    claim = held_claim()
    assert claim["status"] == "awaiting_signoff"
    assert claim["decision"]["paid_amount"] is None
    config = {"configurable": {"thread_id": "CLM-1001-attempt-1"}}
    saved = checkpoints.saver().get_tuple(config)  # type: ignore[arg-type]
    assert saved is not None
    assert saved.pending_writes  # the interrupt, waiting at the approval node
    assert not any(s.startswith("pay(") for s in steps())


def test_a_sign_off_resumes_the_claim_and_pays_it_once(agent_service):
    held_claim()
    sign_off()
    claim = api.fetch("/claims/CLM-1001")
    assert claim["status"] == "decided"
    assert claim["attempts"] == 0
    decision = claim["decision"]
    assert (decision["paid_amount"], decision["signed_off_by"]) == (1250.0, "HND-01")
    assert decision["signed_off_at"]
    assert decision["paid_at"]
    assert len([s for s in steps() if s.startswith("pay(")]) == 1
    assert "Signed off by HND-01" in steps()
    # The resume runs on the same thread and makes no model call.
    assert steps().count("Asked for get_claim") == 1


def test_a_sign_off_while_the_agent_is_away_is_paid_by_its_next_run(
    requests_made, monkeypatch, capsys
):
    held_claim()
    sign_off()  # the agent's service can't be reached
    claim = api.fetch("/claims/CLM-1001")
    assert (claim["status"], claim["decision"]["paid_amount"]) == ("in_progress", None)
    monkeypatch.setattr(api, "waiting_claims", lambda: [])
    cli.main([], Models(claim=lambda c: stub("langchain", 0)))
    assert "CLM-1001: approve $1,250.00." in capsys.readouterr().out
    claim = api.fetch("/claims/CLM-1001")
    assert (claim["status"], claim["decision"]["paid_amount"]) == ("decided", 1250.0)


def test_a_payment_over_the_limit_needs_a_sign_off_whatever_the_agent_does(
    requests_made,
):
    held_claim()
    refused = api.call("POST", "/claims/CLM-1001/payment", {"amount": 1250.0})
    assert refused.status_code == 409
    assert "sign-off" in refused.json()["detail"]
    assert api.fetch("/claims/CLM-1001")["decision"]["paid_amount"] is None


def test_each_implementation_pays_after_a_sign_off(implementation, monkeypatch):
    monkeypatch.setattr(service, "models", Models(claim=lambda c: stub("langchain", 0)))
    main.run("CLM-1001", stub(implementation, 1250.0))
    sign_off()
    assert api.fetch("/claims/CLM-1001")["status"] == "in_progress"
    service.resume("CLM-1001")
    claim = api.fetch("/claims/CLM-1001")
    assert (claim["status"], claim["decision"]["paid_amount"]) == ("decided", 1250.0)


def test_the_service_leaves_a_claim_that_is_not_in_progress(requests_made):
    service.resume("CLM-1002")
    assert api.fetch("/claims/CLM-1002")["status"] == "waiting"
    with TestClient(service.app) as client:
        assert client.get("/api/health").json() == {"status": "ok"}


def test_a_failure_after_a_sign_off_leaves_the_claim_to_carry_on(requests_made):
    held_claim()
    sign_off()
    service.resume("CLM-1001")  # no model key: the run fails before paying
    claim = api.fetch("/claims/CLM-1001")
    assert (claim["status"], claim["attempts"]) == ("in_progress", 0)
    assert claim["decision"]["paid_amount"] is None
