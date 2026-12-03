"""The harness: a queue agent that organizes the run, and a fresh claim agent per claim.

Our code, not the model, enforces the cap, puts failed claims right and checks that
no waiting claim within the cap is missed before the run finishes.
"""

import contextvars
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel

from agent import api, main
from agent.usage import Job, Outcome, Step

QUEUE_TURNS = 300
EXTRA_CHECKS = 3
LINE = 150


class TodoItem(BaseModel):
    claim_id: str
    text: str
    status: Literal["to_do", "in_progress", "done", "left_for_handler"]


@dataclass
class Models:
    """Where each agent's model comes from; None means the default model."""

    queue: Callable[[], Any] = lambda: None
    claim: Callable[[str], Any] = lambda claim_id: None


@dataclass
class QueueRun:
    """One run of the queue: its cap, the claims it has started and its models."""

    run_id: int
    cap: int
    models: Models
    started: set[str] = field(default_factory=set)
    outcome: Outcome = field(default_factory=lambda: Outcome(reply=""))

    def list_waiting_claims(self) -> str:
        """List the waiting claims, and how many more claims this run may start."""
        waiting = [
            {
                key: c[key]
                for key in ("claim_id", "claim_type", "summary", "amount_claimed")
            }
            for c in api.fetch("/claims")
            if c["status"] == "waiting"
        ]
        return json.dumps({"claims": waiting, "cap_left": self.cap - len(self.started)})

    def write_todos(self, todos: list[TodoItem]) -> str:
        """Replace the to-do list with the whole, current list."""
        items = [todo.model_dump() for todo in todos]
        api.send(f"/queue-runs/{self.run_id}/todos", {"todos": items})
        return "The to-do list is updated."

    def work_claim(self, claim_id: str) -> str:
        """Hand one claim to a fresh claim agent, which works it from a clean start."""
        response = api.call("GET", f"/claims/{claim_id}")
        if response.is_error:
            return f"{claim_id} was not found."
        status = response.json()["status"]
        if status != "waiting":
            return f"{claim_id} is {status}, not waiting, so it was not worked."
        if claim_id not in self.started and len(self.started) >= self.cap:
            return (
                f"The cap of {self.cap} claims is reached, so {claim_id} stays waiting."
            )
        self.started.add(claim_id)
        line = work_one(claim_id, self.models.claim(claim_id))
        print(line)
        return line

    def missed(self) -> list[str]:
        """The waiting claims this run should still work: retries, then new ones."""
        waiting = [
            c["claim_id"] for c in api.fetch("/claims") if c["status"] == "waiting"
        ]
        retries = [c for c in waiting if c in self.started]
        new = [c for c in waiting if c not in self.started]
        return retries + new[: self.cap - len(self.started)]

    def run_agent(self, prompt: str, check: int) -> None:
        """Run the queue agent once and add up its usage."""
        tools = [self.list_waiting_claims, self.write_todos, self.work_claim]
        job = Job(
            prompt,
            f"queue-{self.run_id}-{check}",
            tools,
            ignore,
            QUEUE_TURNS,
            f"queue run {self.run_id}",
        )
        outcome = main.execute(
            job,
            main.implementation(),
            self.models.queue(),
            api.get_instructions("queue"),
        )
        self.outcome = Outcome(
            reply=outcome.reply,
            input_tokens=self.outcome.input_tokens + outcome.input_tokens,
            output_tokens=self.outcome.output_tokens + outcome.output_tokens,
            cost=self.outcome.cost + outcome.cost,
        )


def ignore(step: Step) -> None:
    """The queue agent's own steps aren't recorded; each claim's steps are."""


def work_one(claim_id: str, llm: Any = None) -> str:
    """Work one claim with a fresh claim agent and describe the result in a line."""
    return contextvars.Context().run(attempt, main.run, claim_id, llm)


def carry_on(claim_id: str, llm: Any = None) -> str:
    """Carry on with a claim a stopped run or a sign-off left in progress."""
    return contextvars.Context().run(attempt, main.carry_on, claim_id, llm)


def carry_on_all(models: "Models") -> list[str]:
    """Carry on with every claim left in progress, before a run starts."""
    return [
        carry_on(c["claim_id"], models.claim(c["claim_id"]))
        for c in api.fetch("/claims")
        if c["status"] == "in_progress"
    ]


def attempt(work: Callable[[str, Any], str], claim_id: str, llm: Any) -> str:
    """Work a claim and describe the result in a line. Each claim runs in a fresh
    context, so its trace is its own and not part of the queue agent's."""
    try:
        reply = work(claim_id, llm)
    except Exception as error:  # a failed claim must never stop the run
        status = api.fetch(f"/claims/{claim_id}")["status"]
        after = {
            "waiting": "It is back in the queue to try again.",
            "needs_handler": "It failed twice and is left for a handler.",
        }.get(status, f"It is {status}.")
        return (
            f"{claim_id}: failed ({type(error).__name__}: {str(error)[:LINE]}). {after}"
        )
    if reply == main.RELEASED:
        return f"{claim_id}: released, a run stopped while working on it."
    if reply == main.NOT_IN_PROGRESS:
        return f"{claim_id}: {reply.lower()}"
    claim = api.fetch(f"/claims/{claim_id}")
    decision = claim["decision"]
    if decision is None:
        return f"{claim_id}: finished without a decision. It is {claim['status']}."
    signoff = (
        " It waits for a handler's sign-off."
        if claim["status"] == "awaiting_signoff"
        else ""
    )
    return f"{claim_id}: {decision['decision']} ${decision['payout']:,.2f}.{signoff}"


def finish_stopped_run() -> None:
    """Finish a queue run that was stopped before it could finish itself."""
    latest = api.fetch("/queue-runs/latest")
    if latest and latest["status"] == "running":
        end = {
            "status": "failed",
            "summary": "Stopped before it finished; finished by the next run.",
        }
        totals = {k: latest[k] for k in ("input_tokens", "output_tokens", "cost")}
        api.send(f"/queue-runs/{latest['run_id']}/finish", {**end, **totals})


def run_queue(cap: int, models: Models) -> dict[str, Any]:
    """Run the queue agent over the waiting claims, capped, and finish the run."""
    finish_stopped_run()
    run_id = api.send(
        "/queue-runs",
        {
            "implementation": main.implementation(),
            "model": main.model_name(),
            "cap": cap,
        },
    )["run_id"]
    run = QueueRun(run_id, cap, models)
    prompt = "Please work the queue."
    try:
        for check in range(EXTRA_CHECKS + 1):
            run.run_agent(prompt, check)
            missed = run.missed()
            if not missed:
                break
            prompt = (
                f"You said you had finished, but {', '.join(missed)} still waiting "
                "within your cap. Work them, keep the to-do list up to date, then give "
                "your summary for the handlers."
            )
    except Exception as error:
        end = {"status": "failed", "summary": main.stopped(error).text}
        api.send(f"/queue-runs/{run_id}/finish", {**end, **usage(run.outcome)})
        raise
    end = {"status": "finished", "summary": run.outcome.reply}
    api.send(f"/queue-runs/{run_id}/finish", {**end, **usage(run.outcome)})
    return {"run_id": run_id, "claims": len(run.started), **end, **usage(run.outcome)}


def usage(outcome: Outcome) -> dict[str, Any]:
    """The tokens and cost of an outcome, for the backend."""
    return {
        "input_tokens": outcome.input_tokens,
        "output_tokens": outcome.output_tokens,
        "cost": outcome.cost,
    }
