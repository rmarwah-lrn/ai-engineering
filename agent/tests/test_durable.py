import pytest

from agent import __main__ as cli
from agent import api, checkpoints, harness, main
from agent.harness import Models
from agent.tests.stubs import ModelFailure, scripted, stub, turns
from backend import db


def steps(claim_id="CLM-1001"):
    return [s["text"] for s in api.fetch(f"/claims/{claim_id}/steps")]


def saved_messages(thread_id):
    config = {"configurable": {"thread_id": thread_id}}
    saved = checkpoints.saver().get_tuple(config)  # type: ignore[arg-type]
    assert saved is not None
    return saved.checkpoint["channel_values"]["messages"]


def test_a_claim_stopped_partway_carries_on_from_its_last_step(
    requests_made, monkeypatch, capsys
):
    script = turns(420.0)
    with pytest.raises(KeyboardInterrupt):
        main.run("CLM-1001", scripted("langchain", [script[0], {"stop": True}]))
    claim = api.fetch("/claims/CLM-1001")
    assert (claim["status"], claim["attempts"]) == ("in_progress", 0)

    monkeypatch.setattr(api, "waiting_claims", lambda: [])
    cli.main([], Models(claim=lambda c: scripted("langchain", script[1:])))
    assert "CLM-1001: approve $420.00." in capsys.readouterr().out
    claim = api.fetch("/claims/CLM-1001")
    assert (claim["status"], claim["attempts"]) == ("decided", 0)
    assert claim["decision"]["paid_amount"] == 420.0
    assert steps().count("Asked for get_claim") == 1
    assert len([s for s in steps() if s.startswith("record_decision(")]) == 1
    messages = saved_messages("CLM-1001-attempt-1")
    assert [m.type for m in messages[:3]] == ["human", "ai", "tool"]
    assert messages[2].name == "get_claim"
    assert not checkpoints.has_thread("CLM-1001-attempt-2")


def test_a_claim_that_fails_with_an_error_starts_afresh(requests_made):
    with pytest.raises(ModelFailure):
        main.run("CLM-1001", stub("langchain", 420.0, fail=True))
    claim = api.fetch("/claims/CLM-1001")
    assert (claim["status"], claim["attempts"]) == ("waiting", 1)
    main.run("CLM-1001", stub("langchain", 420.0))
    claim = api.fetch("/claims/CLM-1001")
    assert (claim["status"], claim["attempts"]) == ("decided", 1)
    assert steps().count("Asked for get_claim") == 2
    assert len(saved_messages("CLM-1001-attempt-2")) == 10


def test_a_fresh_start_clears_an_old_thread_of_the_same_name(requests_made):
    main.run("CLM-1001", stub("langchain", 420.0))
    db.seed()  # a reseeded queue names its threads afresh
    main.run("CLM-1001", stub("langchain", 420.0))
    assert len(saved_messages("CLM-1001-attempt-1")) == 10


def test_a_stopped_queue_run_is_finished_by_the_next_run(implementation):
    stopped = api.send(
        "/queue-runs", {"implementation": implementation, "model": "m", "cap": 5}
    )["run_id"]
    for claim in api.fetch("/claims"):
        api.send(
            f"/claims/{claim['claim_id']}/decision",
            {"decision": "refer", "payout": 0, "reasons": "r", "policy_section": "s"},
        )
    queue = scripted(implementation, [{"text": "Nothing to do.", "cost": 0.0}])
    result = harness.run_queue(5, Models(queue=lambda: queue))
    assert result["run_id"] != stopped
    assert result["status"] == "finished"
    finished = harness.api.fetch("/queue-runs/latest")
    assert finished["run_id"] == result["run_id"]


def test_the_openai_implementation_releases_a_stopped_claim(implementation, capsys):
    api.start_claim("CLM-1003")
    assert harness.carry_on_all(Models()) == [
        "CLM-1003: released, a run stopped while working on it."
    ]
    claim = api.fetch("/claims/CLM-1003")
    assert (claim["status"], claim["attempts"]) == ("waiting", 1)
