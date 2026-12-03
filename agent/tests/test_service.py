"""Starting a dispatch: through the backend to the agent's service, one at a time."""

import threading

import pytest
from fastapi.testclient import TestClient

from agent import api, service
from agent.harness import Models
from agent.tests.conftest import service_client
from agent.tests.stubs import stub
from agent.tests.test_dispatcher import leave_waiting
from backend import agent_service as calls


@pytest.fixture
def agent(requests_made, monkeypatch):
    """The backend reaches the agent's service in-process, on stub models."""
    monkeypatch.setattr(calls, "client", service_client)
    monkeypatch.setattr(
        service,
        "models",
        Models(claim=lambda c: stub("langchain", 420.0, claim_id=c)),
    )
    return requests_made


def wait_for_the_run():
    """The dispatch runs in a thread; wait until it lets go of the lock."""
    with service.running:
        pass


def test_a_dispatch_started_on_the_dashboard_works_the_queue(agent):
    leave_waiting("CLM-1001", "CLM-1002")
    assert api.send("/dispatches/start", {"n": 2}) == {"status": "starting"}
    wait_for_the_run()
    run = api.fetch("/dispatches/latest")
    assert (run["n"], run["status"], run["model"]) == (
        2,
        "finished",
        "openai/gpt-6-luna",
    )
    assert run["summary"]["decisions"] == {"approve": 2, "decline": 0, "refer": 0}
    assert run["cost"] == pytest.approx(2 * 0.005)
    assert run["claim_seconds"] > 0


def test_a_second_start_is_refused_while_one_runs(agent, monkeypatch):
    leave_waiting("CLM-1001")
    release = threading.Event()
    real = service.harness.work

    def slow(claim_id, dispatch_id, models):
        release.wait(5)
        return real(claim_id, dispatch_id, models)

    monkeypatch.setattr(service.dispatcher.harness, "work", slow)
    api.send("/dispatches/start", {"n": 1})
    refused = api.call("POST", "/dispatches/start", {"n": 1})
    assert refused.status_code == 409
    assert refused.json()["detail"] == service.BUSY
    release.set()
    wait_for_the_run()
    assert api.fetch("/dispatches/latest")["status"] == "finished"
    assert len([p for p in agent if p == "/api/dispatches"]) == 1


def test_a_dispatch_that_fails_is_marked_stopped(agent, monkeypatch, caplog):
    def broken():
        raise RuntimeError("the backend went away")

    monkeypatch.setattr(service.dispatcher, "claims_to_work", broken)
    api.send("/dispatches/start", {"n": 1})
    wait_for_the_run()
    assert api.fetch("/dispatches/latest")["status"] == "stopped"
    assert "the backend went away" in caplog.text


def test_runs_left_running_are_stopped_when_the_service_starts(agent):
    left = api.send(
        "/dispatches",
        {
            "kind": "dispatch",
            "n": 3,
            "model": "m",
            "reasoning_effort": "none",
            "evaluation_set": None,
            "tiny": False,
        },
    )["dispatch_id"]
    with TestClient(service.app):
        assert api.fetch(f"/dispatches/{left}")["status"] == "stopped"


def test_the_service_waits_for_the_backend(monkeypatch):
    tries = []

    def unreachable(path):
        tries.append(path)
        if len(tries) < 3:
            raise service.httpx.ConnectError("not up yet")
        return {}

    monkeypatch.setattr(service.api, "send", unreachable)
    monkeypatch.setattr(service.time, "sleep", lambda seconds: None)
    service.stop_running_runs()
    assert tries == ["/dispatches/stop-running"] * 3


def test_an_evaluation_started_on_the_dashboard_is_scored(agent):
    body = {"n": 5, "evaluation_set": "held_out", "tiny": True}
    assert api.send("/evaluations/start", body) == {"status": "starting"}
    wait_for_the_run()
    (evaluation,) = api.fetch("/evaluations")
    assert (evaluation["status"], evaluation["n"]) == ("finished", 5)
    assert evaluation["measures"]["claims"] == 5
