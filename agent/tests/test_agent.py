import pytest

from agent import __main__ as cli
from agent import api, main
from agent.harness import Models
from agent.tests.stubs import stub


def test_works_a_claim_from_waiting_to_decided(implementation):
    reply = main.run("CLM-1001", stub(implementation, 420.0))
    assert reply == "Approved, $420.00."
    claim = api.fetch("/claims/CLM-1001")
    assert claim["status"] == "decided"
    assert claim["decision"]["paid_amount"] == 420.0
    steps = [s["text"] for s in api.fetch("/claims/CLM-1001/steps")]
    assert steps[0] == "Asked for get_claim"
    assert steps[1].startswith("get_claim(")
    assert steps[-3] == "Replied"
    assert steps[-2].startswith("pay(CLM-1001) -> ")
    assert steps[-1] == "Finished: Approved, $420.00."


def test_cannot_pay_over_the_limit_without_sign_off(implementation):
    main.run("CLM-1001", stub(implementation, 1250.0))
    claim = api.fetch("/claims/CLM-1001")
    assert claim["status"] == "awaiting_signoff"
    assert claim["decision"]["paid_amount"] is None
    steps = [s["text"] for s in api.fetch("/claims/CLM-1001/steps")]
    assert not any(s.startswith("pay(") for s in steps)


def test_tools_only_call_the_api(implementation, requests_made):
    main.run("CLM-1001", stub(implementation, 420.0))
    assert requests_made
    assert all(path.startswith("/api/") for path in requests_made)


def test_records_the_run(implementation):
    main.run("CLM-1001", stub(implementation, 420.0))
    (run,) = api.fetch("/claims/CLM-1001")["runs"]
    assert run["implementation"] == implementation
    assert run["model"] == main.DEFAULT_MODEL
    assert run["input_tokens"] == 400
    assert run["output_tokens"] == 40
    assert run["cost"] == pytest.approx(0.005)


def test_command_line_works_a_named_claim(implementation, capsys):
    cli.main(["CLM-1001"], Models(claim=lambda c: stub(implementation, 420.0)))
    out = capsys.readouterr().out.splitlines()
    assert out == [
        f"({implementation}, {main.DEFAULT_MODEL})",
        "CLM-1001: approve $420.00.",
    ]


def test_command_line_with_nothing_waiting(requests_made, monkeypatch, capsys):
    monkeypatch.setattr(api, "waiting_claims", lambda: [])
    cli.main([])
    assert capsys.readouterr().out.splitlines()[-1] == "No waiting claims."


def test_waiting_claims_in_queue_order(requests_made):
    api.send("/claims/CLM-1001/start")
    assert api.waiting_claims()[:2] == ["CLM-1002", "CLM-1003"]


def test_models(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.delenv("MODEL_NAME", raising=False)
    assert main.model().model_name == main.DEFAULT_MODEL
    assert main.openai_model().model == main.DEFAULT_MODEL
    assert main.reasoning_effort() == "low"
    monkeypatch.setenv("MODEL_NAME", "openrouter/free")
    assert main.model().model_name == "openrouter/free"
    assert main.openai_model().model == "openrouter/free"
    assert main.reasoning_effort() is None


def test_unknown_implementation_stops(monkeypatch):
    monkeypatch.setenv("AGENT_IMPL", "crewai")
    with pytest.raises(SystemExit, match="langchain, openai"):
        main.implementation()


def test_a_failed_run_puts_the_claim_back_in_the_queue(implementation):
    with pytest.raises(Exception, match="429"):
        main.run("CLM-1001", stub(implementation, 420.0, fail=True))
    claim = api.fetch("/claims/CLM-1001")
    assert claim["status"] == "waiting"
    (failed,) = claim["runs"]  # a failed attempt's time and cost count too
    model_steps = [
        s for s in api.fetch("/claims/CLM-1001/steps") if s["kind"] == "model"
    ]
    assert failed["cost"] == pytest.approx(sum(s["cost"] for s in model_steps))
    assert failed["input_tokens"] == sum(s["input_tokens"] for s in model_steps)
    steps = [s["text"] for s in api.fetch("/claims/CLM-1001/steps")]
    assert steps[0] == "Asked for get_claim"
    assert steps[1].startswith("get_claim(")
    assert steps[-1] == "Stopped: ModelFailure: Error code: 429 - rate limit exceeded"


def test_command_line_carries_on_after_a_failure(implementation, capsys):
    models = iter([stub(implementation, 420.0, fail=True), stub(implementation, 420.0)])
    cli.main(["CLM-1001", "CLM-1001"], Models(claim=lambda c: next(models)))
    out = capsys.readouterr().out.splitlines()
    assert out[1].startswith("CLM-1001: failed (ModelFailure: Error code: 429")
    assert out[1].endswith("It is back in the queue to try again.")
    assert out[2] == "CLM-1001: approve $420.00."


def test_models_retry_when_rate_limited(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    assert main.model().max_retries == 10
    assert main.openai_model()._client.max_retries == 10


def test_records_a_timeline_of_model_and_tool_steps(implementation):
    main.run("CLM-1001", stub(implementation, 420.0))
    steps = api.fetch("/claims/CLM-1001/steps")
    kinds = [s["kind"] for s in steps]
    # Tools asked for together can finish in any order, so count them.
    assert kinds[0] == "model"
    assert kinds[-1] == "note"
    assert {k: kinds.count(k) for k in set(kinds)} == {
        "model": 4,
        "tool": 5,
        "read": 1,
        "note": 1,
    }
    model_steps = [s for s in steps if s["kind"] == "model"]
    assert [s["text"] for s in model_steps][:2] == [
        "Asked for get_claim",
        "Asked for get_policy, get_claim_history, read_section",
    ]
    assert all(
        s["input_tokens"] == 100 and s["output_tokens"] == 10 for s in model_steps
    )
    assert [s["cost"] for s in model_steps] == pytest.approx(
        [0.001, 0.001, 0.001, 0.002]
    )
    assert all(s["seconds"] >= 0 for s in steps)
    tool_steps = [s for s in steps if s["kind"] == "tool"]
    assert all(s["input_tokens"] == 0 and s["cost"] == 0 for s in tool_steps)


def test_reads_sections_instead_of_the_whole_wording(implementation, requests_made):
    main.run("CLM-1001", stub(implementation, 420.0))
    reads = [s for s in api.fetch("/claims/CLM-1001/steps") if s["kind"] == "read"]
    assert [s["text"] for s in reads] == ["Policy wording, 3. Trip Delay"]
    assert "/api/documents/policy_wording/sections/3" in requests_made
    assert "/api/policy-wording" not in requests_made


def test_a_claim_left_in_progress_is_released_when_the_next_run_starts(
    requests_made, monkeypatch, capsys
):
    api.start_claim("CLM-1002")  # a run that was killed partway
    monkeypatch.setattr(api, "waiting_claims", lambda: [])
    cli.main([])
    assert "CLM-1002: released" in capsys.readouterr().out
    claim = api.fetch("/claims/CLM-1002")
    assert (claim["status"], claim["attempts"]) == ("waiting", 1)
    steps = api.fetch("/claims/CLM-1002/steps")
    assert steps[-1]["text"].startswith("Released: a run stopped")


def test_a_failed_run_counts_an_attempt(implementation, monkeypatch):
    with pytest.raises(Exception, match="429"):
        main.run("CLM-1001", stub(implementation, 420.0, fail=True))
    claim = api.fetch("/claims/CLM-1001")
    assert (claim["status"], claim["attempts"]) == ("waiting", 1)
