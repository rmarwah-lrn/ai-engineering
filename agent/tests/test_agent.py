import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

from agent import __main__ as cli
from agent import api, main


class StubModel(GenericFakeChatModel):
    """A chat model that gives scripted replies in place of a real model."""

    def bind_tools(self, tools, **kwargs):
        return self


def reply(content="", tool_calls=(), cost=0.001):
    return AIMessage(
        content=content,
        tool_calls=[
            {"name": name, "args": args, "id": f"call-{i}"}
            for i, (name, args) in enumerate(tool_calls)
        ],
        usage_metadata={"input_tokens": 100, "output_tokens": 10, "total_tokens": 110},
        response_metadata={"token_usage": {"cost": cost}},
    )


def script(payout):
    decision = {
        "claim_id": "CLM-1001",
        "decision": "approve",
        "payout": payout,
        "reasons": "A covered delay.",
        "policy_section": "Section 3, Trip Delay",
    }
    return StubModel(
        messages=iter(
            [
                reply(tool_calls=[("get_claim", {"claim_id": "CLM-1001"})]),
                reply(
                    tool_calls=[
                        ("get_policy", {"policy_id": "POL-2001"}),
                        ("get_claim_history", {"customer_id": "CUS-3001"}),
                        ("get_policy_wording", {}),
                    ]
                ),
                reply(tool_calls=[("record_decision", decision)]),
                reply(
                    tool_calls=[
                        ("pay_claim", {"claim_id": "CLM-1001", "amount": payout})
                    ]
                ),
                reply(content=f"Approved, ${payout:,.2f}.", cost=0.002),
            ]
        )
    )


def test_works_a_claim_from_waiting_to_decided(requests_made):
    assert main.run("CLM-1001", "t-1", script(420.0)) == "Approved, $420.00."
    claim = api.fetch("/claims/CLM-1001")
    assert claim["status"] == "decided"
    assert claim["decision"]["paid_amount"] == 420.0
    steps = [s["text"] for s in api.fetch("/claims/CLM-1001/steps")]
    assert steps[0].startswith("get_claim(")
    assert any(s.startswith("pay_claim(") for s in steps)
    assert steps[-1] == "Finished: Approved, $420.00."


def test_cannot_pay_over_the_limit_without_sign_off(requests_made):
    main.run("CLM-1001", "t-1", script(1250.0))
    claim = api.fetch("/claims/CLM-1001")
    assert claim["status"] == "awaiting_signoff"
    assert claim["decision"]["paid_amount"] is None
    steps = [s["text"] for s in api.fetch("/claims/CLM-1001/steps")]
    assert any("sign-off" in s for s in steps if s.startswith("pay_claim("))


def test_tools_only_call_the_api(requests_made):
    main.run("CLM-1001", "t-1", script(420.0))
    assert requests_made
    assert all(path.startswith("/api/") for path in requests_made)


def test_records_the_run(requests_made):
    main.run("CLM-1001", "t-1", script(420.0))
    (run,) = api.fetch("/claims/CLM-1001")["runs"]
    assert run["implementation"] == "langchain"
    assert run["model"] == "openai/gpt-6-luna"
    assert run["input_tokens"] == 500
    assert run["output_tokens"] == 50
    assert run["cost"] == pytest.approx(0.006)


def test_command_line_works_the_queue(requests_made, monkeypatch, capsys):
    monkeypatch.setattr(main, "model", lambda: script(420.0))
    monkeypatch.setattr(api, "waiting_claims", lambda: ["CLM-1001"])
    cli.main(api.waiting_claims())
    out = capsys.readouterr().out
    assert "CLM-1001  approve  $    420.00" in out
    assert "1 claims" in out
    assert "(langchain, openai/gpt-6-luna)" in out


def test_command_line_with_nothing_waiting(capsys):
    cli.main([])
    assert capsys.readouterr().out == "No waiting claims.\n"


def test_waiting_claims_in_queue_order(requests_made):
    api.send("/claims/CLM-1001/start")
    assert api.waiting_claims()[:2] == ["CLM-1002", "CLM-1003"]


def test_model_name(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.delenv("MODEL_NAME", raising=False)
    assert main.model().model_name == "openai/gpt-6-luna"
    monkeypatch.setenv("MODEL_NAME", "openrouter/free")
    assert main.model().model_name == "openrouter/free"


def test_unknown_implementation_stops(monkeypatch):
    monkeypatch.setenv("AGENT_IMPL", "crewai")
    with pytest.raises(SystemExit, match="langchain"):
        main.implementation()
