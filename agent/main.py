"""The UnderCover Agent's runners: the model, the framework and one claim's run."""

import os
import time
from dataclasses import asdict
from typing import Any, Literal

import openai
from agents import OpenAIChatCompletionsModel
from dotenv import load_dotenv
from langchain_core.exceptions import ModelRateLimitError, ModelTimeoutError
from langchain_openai import ChatOpenAI
from langgraph.types import Command
from openai import AsyncOpenAI
from pydantic import SecretStr

from agent import api, checkpoints, claim_graph, langchain_agent, openai_agent, tracing
from agent.claim_graph import Claims
from agent.usage import Job, Outcome, Step, describe

load_dotenv(override=True)

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_MODEL = "openai/gpt-6-luna"
IMPLEMENTATIONS = ("langchain", "openai")
# A rate limit or a timeout that outlasts the client's own retries. LangChain's
# errors for LangChain, the OpenAI SDK's for the Agents SDK.
RETRYABLE: tuple[type[Exception], ...] = (
    ModelRateLimitError,
    ModelTimeoutError,
    openai.RateLimitError,
    openai.APITimeoutError,
)
# The OpenAI client backs off up to 8 seconds between retries, so 10 retries
# outlast OpenRouter's per-minute rate limits.
MAX_RETRIES = 10


def model_name() -> str:
    """Return the model named in MODEL_NAME, or GPT-6 Luna by default."""
    return os.getenv("MODEL_NAME") or DEFAULT_MODEL


def implementation() -> str:
    """Return the implementation named in AGENT_IMPL, langchain by default."""
    name = os.getenv("AGENT_IMPL") or "langchain"
    if name not in IMPLEMENTATIONS:
        raise SystemExit(
            f"AGENT_IMPL must be one of: {', '.join(IMPLEMENTATIONS)} (got {name})"
        )
    return name


def reasoning_effort() -> Literal["low"] | None:
    """Return low reasoning effort for the default model, none for others."""
    return None if os.getenv("MODEL_NAME") else "low"


def effort_label() -> str:
    """The reasoning effort as a run records it: low, or none."""
    return reasoning_effort() or "none"


def model() -> ChatOpenAI:
    """Return the LangChain chat model on OpenRouter."""
    return ChatOpenAI(
        model=model_name(),
        base_url=OPENROUTER_BASE_URL,
        api_key=SecretStr(os.environ["OPENROUTER_API_KEY"]),
        reasoning_effort=reasoning_effort(),
        max_retries=MAX_RETRIES,
    )


def openai_model() -> OpenAIChatCompletionsModel:
    """Return the Agents SDK model on OpenRouter."""
    client = AsyncOpenAI(
        base_url=OPENROUTER_BASE_URL,
        api_key=os.environ["OPENROUTER_API_KEY"],
        max_retries=MAX_RETRIES,
    )
    return OpenAIChatCompletionsModel(model=model_name(), openai_client=client)


def execute(job: Job, impl: str, llm: Any, instructions: str) -> Outcome:
    """Run one job with the given implementation."""
    if impl == "openai":
        return openai_agent.run(
            job, instructions, llm or openai_model(), reasoning_effort()
        )
    return langchain_agent.run(job, instructions, llm or model())


def pay_if_due(job: Job, claims: Claims) -> None:
    """Pay an approval that needs no sign-off, as the graph's pay step does."""
    if claim_graph.next_step(claims.read(job.claim_id)) == "pay":
        pay_now(job, claims)


def pay_now(job: Job, claims: Claims) -> None:
    """Pay a claim through the backend and record the step."""
    started = time.perf_counter()
    result = claims.pay(job.claim_id)
    seconds = time.perf_counter() - started
    job.on_step(Step("tool", describe("pay", job.claim_id, result), seconds))


Start = Literal["fresh", "carry_on"]


def resume_point(graph: Any, job: Job, claims: Claims) -> Command | None:
    """Where a saved thread carries on: past a sign-off, or from its last step."""
    config: Any = {"configurable": {"thread_id": job.thread_id}}
    if graph.get_state(config).interrupts:
        decision = claims.read(job.claim_id)["decision"]
        return Command(resume={"handler_id": decision["signed_off_by"]})
    return None


def work(job: Job, impl: str, llm: Any, claims: Claims, start: Start) -> Outcome:
    """Work one claim: the graph on LangChain, saved after every step, or the
    Agents SDK and then the payment."""
    instructions = api.get_instructions("claim")
    if impl == "openai":
        outcome = execute(job, impl, llm, instructions)
        pay_if_due(job, claims)
        return outcome
    saver = checkpoints.saver() if claims.durable else None
    graph = claim_graph.build(llm or model(), instructions, job, claims, saver)
    if start == "fresh":
        if saver:
            saver.delete_thread(job.thread_id)
        graph_input = claim_graph.start(job)
    else:
        graph_input = resume_point(graph, job, claims)
    return claim_graph.run(
        graph,
        job,
        graph_input,
        tracing.callbacks(),
        tracing.claim_session(job.claim_id, job.thread_id, job.dispatch_id),
    )


API_CLAIMS = Claims(read=api.read_claim, pay=api.pay)


def stopped(error: Exception) -> Step:
    """Describe why a run stopped."""
    return Step("note", f"Stopped: {type(error).__name__}: {str(error)[:300]}")


def paused(error: Exception) -> Step:
    """Describe a rate limit or timeout that leaves the claim to carry on."""
    return Step(
        "note",
        f"Paused: {type(error).__name__}: {str(error)[:300]}."
        " It carries on from its last step.",
    )


def thread_of(claim: dict[str, Any]) -> str:
    """Each attempt at a claim has its own thread, kept across a restart."""
    return f"{claim['claim_id']}-attempt-{claim['attempts'] + 1}"


class Recorder:
    """Record each step on the claim with its dispatch, and add up the model
    calls' tokens and cost, so a run that fails partway still has its cost."""

    def __init__(self, claim_id: str, dispatch_id: int | None) -> None:
        self.claim_id = claim_id
        self.dispatch_id = dispatch_id
        self.input_tokens = 0
        self.output_tokens = 0
        self.cost = 0.0

    def __call__(self, step: Step) -> None:
        if step.kind == "model":
            self.input_tokens += step.input_tokens
            self.output_tokens += step.output_tokens
            self.cost += step.cost
        api.record_step(
            self.claim_id, {**asdict(step), "dispatch_id": self.dispatch_id}
        )

    def record_run(self, impl: str, seconds: float) -> None:
        """Record one invocation of the claim agent: its time, tokens and cost."""
        api.record_run(
            self.claim_id,
            {
                "implementation": impl,
                "model": model_name(),
                "reasoning_effort": effort_label(),
                "dispatch_id": self.dispatch_id,
                "seconds": round(seconds, 2),
                "input_tokens": self.input_tokens,
                "output_tokens": self.output_tokens,
                "cost": self.cost,
            },
        )


def run(claim_id: str, llm: Any = None, dispatch_id: int | None = None) -> str:
    """Start a fresh attempt at a waiting claim; return the agent's reply."""
    thread_id = thread_of(api.read_claim(claim_id))
    api.start_claim(claim_id)
    return attempt(Recorder(claim_id, dispatch_id), thread_id, llm, "fresh")


def carry_on(claim_id: str, llm: Any = None, dispatch_id: int | None = None) -> str:
    """Carry on with a claim left in progress by a stopped run or a sign-off.

    A saved thread carries on from its last step, without counting an attempt. A
    signed-off claim with no saved thread is paid. Any other claim is released,
    counting an attempt, and starts afresh later.
    """
    claim = api.read_claim(claim_id)
    if claim["status"] != "in_progress":
        return NOT_IN_PROGRESS
    thread_id = thread_of(claim)
    recorder = Recorder(claim_id, dispatch_id)
    if implementation() == "langchain" and checkpoints.has_thread(thread_id):
        return attempt(recorder, thread_id, llm, "carry_on")
    job = Job("", thread_id, [], recorder, claim_id=claim_id, dispatch_id=dispatch_id)
    if claim["decision"] and claim["decision"]["signed_off_by"]:
        pay_now(job, API_CLAIMS)
        return "Paid after the sign-off."
    job.on_step(Step("note", "Released: a run stopped while working on this claim"))
    api.release_claim(claim_id)
    return RELEASED


RELEASED = "Released: a run stopped while working on it."
NOT_IN_PROGRESS = "Not in progress, so there is nothing to carry on."


def attempt(recorder: Recorder, thread_id: str, llm: Any, start: Start) -> str:
    """Run the claim agent on one claim, record its steps, time, tokens and cost,
    and return its reply. The run is recorded whether or not it fails.

    A run that fails, or ends without a decision, counts a failed attempt. A rate
    limit or a timeout, or a stop such as Ctrl-C, leaves the claim in progress to
    carry on from its last saved step, as the same attempt.
    """
    impl = implementation()
    claim_id = recorder.claim_id
    started = time.perf_counter()
    job = Job(
        f"Claim {claim_id}",
        thread_id,
        api.TOOLS,
        recorder,
        claim_id=claim_id,
        dispatch_id=recorder.dispatch_id,
    )
    try:
        outcome = work(job, impl, llm, API_CLAIMS, start)
    except RETRYABLE as error:
        recorder(paused(error))
        recorder.record_run(impl, time.perf_counter() - started)
        raise
    except Exception as error:
        recorder(stopped(error))
        recorder.record_run(impl, time.perf_counter() - started)
        api.release_claim(claim_id)
        raise
    recorder(Step("note", f"Finished: {outcome.reply}"))
    recorder.record_run(impl, time.perf_counter() - started)
    if api.read_claim(claim_id)["status"] == "in_progress":
        recorder(Step("note", "Stopped: the agent finished without a decision"))
        api.release_claim(claim_id)
    return outcome.reply
