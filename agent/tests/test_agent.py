import pytest

from agent import __main__ as cli
from agent import api, main
from agent.tests.stubs import stub


@pytest.fixture(params=["langchain", "openai"])
def implementation(request, requests_made, monkeypatch):
    monkeypatch.setenv("AGENT_IMPL", request.param)
    return request.param


def test_works_a_claim_from_waiting_to_decided(implementation):
    reply = main.run("CLM-1001", "t-1", stub(implementation, 420.0))
    assert reply == "Approved, $420.00."
    claim = api.fetch("/claims/CLM-1001")
    assert claim["status"] == "decided"
    assert claim["decision"]["paid_amount"] == 420.0
    steps = [s["text"] for s in api.fetch("/claims/CLM-1001/steps")]
    assert steps[0].startswith("get_claim(")
    assert any(s.startswith("pay_claim(") for s in steps)
    assert steps[-1] == "Finished: Approved, $420.00."


def test_cannot_pay_over_the_limit_without_sign_off(implementation):
    main.run("CLM-1001", "t-1", stub(implementation, 1250.0))
    claim = api.fetch("/claims/CLM-1001")
    assert claim["status"] == "awaiting_signoff"
    assert claim["decision"]["paid_amount"] is None
    steps = [s["text"] for s in api.fetch("/claims/CLM-1001/steps")]
    assert any("sign-off" in s for s in steps if s.startswith("pay_claim("))


def test_tools_only_call_the_api(implementation, requests_made):
    main.run("CLM-1001", "t-1", stub(implementation, 420.0))
    assert requests_made
    assert all(path.startswith("/api/") for path in requests_made)


def test_records_the_run(implementation):
    main.run("CLM-1001", "t-1", stub(implementation, 420.0))
    (run,) = api.fetch("/claims/CLM-1001")["runs"]
    assert run["implementation"] == implementation
    assert run["model"] == "openai/gpt-6-luna"
    assert run["input_tokens"] == 500
    assert run["output_tokens"] == 50
    assert run["cost"] == pytest.approx(0.006)


def test_command_line_works_the_queue(implementation, monkeypatch, capsys):
    model = stub(implementation, 420.0)
    monkeypatch.setattr(main, "model", lambda: model)
    monkeypatch.setattr(main, "openai_model", lambda: model)
    monkeypatch.setattr(api, "waiting_claims", lambda: ["CLM-1001"])
    cli.main(api.waiting_claims())
    out = capsys.readouterr().out
    assert "CLM-1001  approve  $    420.00" in out
    assert "1 claims" in out
    assert f"({implementation}, openai/gpt-6-luna)" in out


def test_command_line_with_nothing_waiting(capsys):
    cli.main([])
    assert capsys.readouterr().out == "No waiting claims.\n"


def test_waiting_claims_in_queue_order(requests_made):
    api.send("/claims/CLM-1001/start")
    assert api.waiting_claims()[:2] == ["CLM-1002", "CLM-1003"]


def test_models(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.delenv("MODEL_NAME", raising=False)
    assert main.model().model_name == "openai/gpt-6-luna"
    assert main.openai_model().model == "openai/gpt-6-luna"
    assert main.reasoning_effort() == "low"
    monkeypatch.setenv("MODEL_NAME", "openrouter/free")
    assert main.model().model_name == "openrouter/free"
    assert main.openai_model().model == "openrouter/free"
    assert main.reasoning_effort() is None


def test_unknown_implementation_stops(monkeypatch):
    monkeypatch.setenv("AGENT_IMPL", "crewai")
    with pytest.raises(SystemExit, match="langchain, openai"):
        main.implementation()
