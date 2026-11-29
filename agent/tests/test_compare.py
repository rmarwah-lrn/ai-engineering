import json

from agent import api, compare
from agent.tests.stubs import stub
from backend import db


def snapshot() -> dict:
    """Everything a dry run must leave alone."""
    queries = {
        "claims": "SELECT * FROM claims",
        "decisions": "SELECT * FROM decisions",
        "steps": "SELECT * FROM steps",
        "runs": "SELECT * FROM runs",
    }
    with db.connect() as conn:
        return {
            table: [dict(r) for r in conn.execute(sql)]
            for table, sql in queries.items()
        }


def stubs(langchain_payout: float, openai_payout: float) -> dict:
    return {
        "langchain": stub("langchain", langchain_payout),
        "openai": stub("openai", openai_payout),
    }


def test_a_comparison_leaves_the_queue_untouched(requests_made):
    before = snapshot()
    compare.main(["CLM-1001"], stubs(420.0, 420.0))
    assert snapshot() == before
    assert "/api/claims/CLM-1001/decision" not in requests_made
    assert "/api/claims/CLM-1001/payment" not in requests_made


def test_records_both_implementations(requests_made, capsys):
    compare.main(["CLM-1001"], stubs(420.0, 400.0))
    langchain, openai = api.fetch("/comparisons")
    assert langchain["implementation"] == "langchain"
    assert openai["implementation"] == "openai"
    assert (langchain["decision"], langchain["payout"]) == ("approve", 420.0)
    assert (openai["decision"], openai["payout"]) == ("approve", 400.0)
    assert langchain["policy_section"] == "Section 3, Trip Delay"
    assert langchain["input_tokens"] == 500
    assert langchain["cost"] > 0
    kinds = [s["kind"] for s in langchain["steps"]]
    assert kinds[0] == "model"
    assert kinds[-1] == "note"
    assert "DIFFER" in capsys.readouterr().out


def test_lists_only_the_latest_batch(requests_made, capsys):
    compare.main(["CLM-1001"], stubs(420.0, 420.0))
    compare.main(["CLM-1001"], stubs(300.0, 300.0))
    comparisons = api.fetch("/comparisons")
    assert [c["payout"] for c in comparisons] == [300.0, 300.0]
    assert "Agree on 1 of 1 claims" in capsys.readouterr().out


def test_the_agent_never_sees_an_earlier_decision(requests_made):
    api.send(
        "/claims/CLM-1001/decision",
        {
            "decision": "decline",
            "payout": 0,
            "reasons": "r",
            "policy_section": "s",
        },
    )
    tools, _ = compare.dry_tools()
    claim = json.loads(tools[0]("CLM-1001"))
    assert claim["decision"] is None
    assert claim["runs"] == []
    assert claim["status"] == "in_progress"


def test_a_failed_run_is_recorded_without_a_decision(requests_made):
    llms = {
        "langchain": stub("langchain", 420.0, fail=True),
        "openai": stub("openai", 420.0),
    }
    compare.main(["CLM-1001"], llms)
    langchain, openai = api.fetch("/comparisons")
    assert langchain["decision"] == "none"
    assert langchain["reasons"].startswith("Stopped: ModelFailure")
    assert openai["decision"] == "approve"
