import pytest

from agent import api, claim_graph, main
from agent.tests.stubs import scripted


def decide(decision, payout=0.0):
    return {
        "calls": [
            (
                "record_decision",
                {
                    "claim_id": "CLM-1001",
                    "decision": decision,
                    "payout": payout,
                    "reasons": "Reasons.",
                    "policy_section": "Section 3, Trip Delay",
                },
            )
        ],
        "cost": 0.001,
    }


def reply(text="Done."):
    return {"text": text, "cost": 0.001}


def steps():
    return [s["text"] for s in api.fetch("/claims/CLM-1001/steps")]


@pytest.mark.parametrize("decision", ["decline", "refer"])
def test_a_decline_or_referral_ends_without_a_payment(implementation, decision):
    main.run("CLM-1001", scripted(implementation, [decide(decision), reply()]))
    claim = api.fetch("/claims/CLM-1001")
    assert claim["status"] == "decided"
    assert claim["decision"]["paid_amount"] is None
    assert not any(s.startswith("pay(") for s in steps())


def test_the_31st_model_call_stops_the_run(requests_made):
    script = [{"calls": [("list_sections", {"document": "claims_manual"})], "cost": 0}]
    with pytest.raises(claim_graph.TooManyModelCalls):
        main.run("CLM-1001", scripted("langchain", script * 31))
    claim = api.fetch("/claims/CLM-1001")
    assert (claim["status"], claim["attempts"]) == ("waiting", 1)
    assert steps().count("Asked for list_sections") == 30
    assert steps()[-1].startswith("Stopped: TooManyModelCalls")


def test_a_refusal_reaches_the_model_and_the_run_carries_on(implementation):
    script = [decide("approve", 420.0), decide("decline"), reply("Approved.")]
    assert main.run("CLM-1001", scripted(implementation, script)) == "Approved."
    refused = [s for s in steps() if s.startswith("record_decision(")][1]
    assert "already has a decision" in refused
    assert api.fetch("/claims/CLM-1001")["decision"]["paid_amount"] == 420.0


def test_the_claim_agent_cannot_pay():
    assert "pay_claim" not in [t.__name__ for t in api.TOOLS]


def test_an_unknown_tool_is_reported_to_the_model(requests_made):
    script = [{"calls": [("pay_claim", {"claim_id": "CLM-1001"})], "cost": 0}, reply()]
    main.run("CLM-1001", scripted("langchain", script))
    assert (
        "pay_claim({'claim_id': 'CLM-1001'}) -> There is no tool called pay_claim."
        in steps()
    )


def test_calculates_the_payout_before_an_approval(implementation):
    hotel = {
        "description": "Hotel",
        "amount": 410,
        "quantity": 1,
        "kind": "hotel",
        "nights": 1,
        "hours": 0,
    }
    args = {
        "claim_id": "CLM-1001",
        "benefit": "trip_delay",
        "lines": [hotel],
        "paid_by_others": 0,
    }
    script = [
        {"calls": [("calculate_payout", args)], "cost": 0.001},
        decide("approve", 350.0),
        reply(),
    ]
    main.run("CLM-1001", scripted(implementation, script))
    texts = steps()
    (calculated,) = [s for s in texts if s.startswith("calculate_payout(")]
    assert '"payout":350.0' in calculated
    assert texts.index(calculated) < next(
        i for i, s in enumerate(texts) if s.startswith("record_decision(")
    )
    assert api.fetch("/claims/CLM-1001")["decision"]["paid_amount"] == 350.0
