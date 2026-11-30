import pytest

from agent import __main__ as cli
from agent import api, harness
from agent.harness import Models
from agent.tests.stubs import scripted, stub


def call(name, **args):
    return {"calls": [(name, args)], "cost": 0.001}


def todos(**statuses):
    items = [
        {"claim_id": claim_id.replace("_", "-"), "text": "A claim", "status": status}
        for claim_id, status in statuses.items()
    ]
    return call("write_todos", todos=items)


def reply(text):
    return {"text": text, "cost": 0.001}


def leave_waiting(*claim_ids):
    """Decide every other claim, so only these are waiting."""
    for claim in api.fetch("/claims"):
        if claim["claim_id"] not in claim_ids:
            api.send(
                f"/claims/{claim['claim_id']}/decision",
                {
                    "decision": "decline",
                    "payout": 0,
                    "reasons": "r",
                    "policy_section": "s",
                },
            )


def claim_agents(implementation, failures=None):
    """A fresh claim agent for each claim, failing the first times listed."""
    failures = dict(failures or {})

    def model(claim_id):
        fail = failures.get(claim_id, 0) > 0
        failures[claim_id] = failures.get(claim_id, 0) - 1
        return stub(implementation, 420.0, fail=fail, claim_id=claim_id)

    return model


def queue_agent(implementation, *scripts):
    models = iter([scripted(implementation, script) for script in scripts])
    return lambda: next(models)


def status(claim_id):
    return api.fetch(f"/claims/{claim_id}")["status"]


def latest():
    return api.fetch("/queue-runs/latest")


def test_one_run_works_every_waiting_claim(implementation, requests_made):
    leave_waiting("CLM-1001", "CLM-1002")
    script = [
        call("list_waiting_claims"),
        todos(CLM_1001="to_do", CLM_1002="to_do"),
        todos(CLM_1001="in_progress", CLM_1002="to_do"),
        call("work_claim", claim_id="CLM-1001"),
        todos(CLM_1001="done", CLM_1002="in_progress"),
        call("work_claim", claim_id="CLM-1002"),
        todos(CLM_1001="done", CLM_1002="done"),
        reply("Two claims approved, $840.00 in all."),
    ]
    models = Models(queue_agent(implementation, script), claim_agents(implementation))
    result = harness.run_queue(25, models)
    assert status("CLM-1001") == status("CLM-1002") == "decided"
    run = latest()
    assert run["status"] == "finished"
    assert run["summary"] == "Two claims approved, $840.00 in all."
    assert [t["status"] for t in run["todos"]] == ["done", "done"]
    assert requests_made.count(f"/api/queue-runs/{run['run_id']}/todos") == 4
    assert run["input_tokens"] == 800
    assert result["claims"] == 2
    # Each claim's own steps stay on the claim.
    steps = api.fetch("/claims/CLM-1002/steps")
    assert steps[0]["text"] == "Asked for get_claim"


def test_a_run_stops_at_its_cap(implementation):
    script = [
        call("work_claim", claim_id="CLM-1001"),
        call("work_claim", claim_id="CLM-1002"),
        call("work_claim", claim_id="CLM-1003"),
        reply("Two claims decided."),
    ]
    models = Models(queue_agent(implementation, script), claim_agents(implementation))
    harness.run_queue(2, models)
    statuses = [c["status"] for c in api.fetch("/claims")]
    assert statuses.count("decided") == 2
    assert statuses.count("waiting") == 23
    assert status("CLM-1003") == "waiting"
    assert api.fetch("/claims/CLM-1003/steps") == []
    assert latest()["cap"] == 2


def test_a_failed_claim_does_not_stop_the_run_and_is_tried_again(implementation):
    leave_waiting("CLM-1001", "CLM-1002")
    script = [
        call("work_claim", claim_id="CLM-1001"),
        call("work_claim", claim_id="CLM-1002"),
        call("work_claim", claim_id="CLM-1001"),
        reply("Both decided; CLM-1001 needed a second try."),
    ]
    agents = claim_agents(implementation, failures={"CLM-1001": 1})
    harness.run_queue(25, Models(queue_agent(implementation, script), agents))
    assert status("CLM-1002") == "decided"
    claim = api.fetch("/claims/CLM-1001")
    assert (claim["status"], claim["attempts"]) == ("decided", 1)
    notes = [
        s["text"] for s in api.fetch("/claims/CLM-1001/steps") if s["kind"] == "note"
    ]
    assert notes[0].startswith("Stopped: ModelFailure")
    assert notes[-1].startswith("Finished:")


def test_a_claim_that_fails_twice_is_left_for_a_handler(implementation):
    leave_waiting("CLM-1001")
    script = [
        call("work_claim", claim_id="CLM-1001"),
        call("work_claim", claim_id="CLM-1001"),
        todos(CLM_1001="left_for_handler"),
        reply("CLM-1001 failed twice and is left for a handler."),
    ]
    agents = claim_agents(implementation, failures={"CLM-1001": 2})
    harness.run_queue(25, Models(queue_agent(implementation, script), agents))
    claim = api.fetch("/claims/CLM-1001")
    assert (claim["status"], claim["attempts"]) == ("needs_handler", 2)
    run = latest()
    assert run["status"] == "finished"
    assert run["todos"][0]["status"] == "left_for_handler"


def test_the_final_check_finds_a_missed_claim(implementation):
    leave_waiting("CLM-1001", "CLM-1002")
    first = [call("work_claim", claim_id="CLM-1001"), reply("Done.")]
    second = [call("work_claim", claim_id="CLM-1002"), reply("Both claims decided.")]
    models = Models(
        queue_agent(implementation, first, second), claim_agents(implementation)
    )
    harness.run_queue(2, models)
    assert status("CLM-1002") == "decided"
    run = latest()
    assert run["summary"] == "Both claims decided."
    assert run["input_tokens"] == 400


def test_a_failed_queue_agent_ends_the_run_as_failed(implementation):
    script = [{"error": "Error code: 503 - provider down"}]
    models = Models(queue_agent(implementation, script), claim_agents(implementation))
    with pytest.raises(Exception, match="503"):
        harness.run_queue(5, models)
    run = latest()
    assert run["status"] == "failed"
    assert run["summary"].startswith("Stopped: ModelFailure: Error code: 503")


def test_refuses_claims_that_are_not_waiting_or_unknown(implementation):
    leave_waiting("CLM-1002")
    run = harness.QueueRun(1, 5, Models())
    assert (
        run.work_claim("CLM-1001")
        == "CLM-1001 is decided, not waiting, so it was not worked."
    )
    assert run.work_claim("CLM-9999") == "CLM-9999 was not found."


def test_command_line_runs_the_queue_capped(implementation, capsys):
    script = [call("work_claim", claim_id="CLM-1001"), reply("One claim approved.")]
    models = Models(queue_agent(implementation, script), claim_agents(implementation))
    cli.main(["--limit", "1"], models)
    out = capsys.readouterr().out
    assert "CLM-1001: approve $420.00." in out
    assert "One claim approved." in out
    assert "1 claims started" in out
    assert [c["status"] for c in api.fetch("/claims")].count("waiting") == 24


def test_a_claim_agent_that_stops_without_deciding_puts_the_claim_back(
    implementation,
):
    script = [call("get_claim", claim_id="CLM-1001"), reply("I could not decide.")]
    line = harness.work_one("CLM-1001", scripted(implementation, script))
    assert line == "CLM-1001: finished without a decision. It is waiting."
    claim = api.fetch("/claims/CLM-1001")
    assert (claim["status"], claim["attempts"]) == ("waiting", 1)
    last = api.fetch("/claims/CLM-1001/steps")[-1]["text"]
    assert last == "Stopped: the agent finished without a decision"
