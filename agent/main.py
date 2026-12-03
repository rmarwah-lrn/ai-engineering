"""The UnderCover Agent's runners: the model, the framework and one claim's run."""

import os
import time
from dataclasses import asdict
from typing import Any, Literal

from agents import OpenAIChatCompletionsModel
from dotenv import load_dotenv
from langchain_openai import ChatOpenAI
from openai import AsyncOpenAI
from pydantic import SecretStr

from agent import api, claim_graph, langchain_agent, openai_agent, tracing
from agent.claim_graph import Claims
from agent.usage import Job, Outcome, Step, describe

load_dotenv(override=True)

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_MODEL = "deepseek/deepseek-v4.1-flash"
IMPLEMENTATIONS = ("langchain", "openai")
# The OpenAI client backs off up to 8 seconds between retries, so 10 retries
# outlast OpenRouter's per-minute rate limits.
MAX_RETRIES = 10


def model_name() -> str:
    """Return the model named in MODEL_NAME, or DeepSeek V4.1 Flash by default."""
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


def pay_if_due(job: Job, claim_id: str, claims: Claims) -> None:
    """Pay an approval that needs no sign-off, as the graph's pay step does."""
    if claim_graph.next_step(claims.read(claim_id)) == "pay":
        started = time.perf_counter()
        result = claims.pay(claim_id)
        seconds = time.perf_counter() - started
        job.on_step(Step("tool", describe("pay", claim_id, result), seconds))


def work(job: Job, claim_id: str, impl: str, llm: Any, claims: Claims) -> Outcome:
    """Work one claim: the graph on LangChain, or the Agents SDK then the payment."""
    instructions = api.get_instructions("claim")
    if impl == "openai":
        outcome = execute(job, impl, llm, instructions)
        pay_if_due(job, claim_id, claims)
        return outcome
    graph = claim_graph.build(llm or model(), instructions, job, claims)
    return claim_graph.run(
        graph,
        job,
        claim_graph.start(job, claim_id),
        tracing.callbacks(),
        tracing.claim_session(claim_id, job.thread_id),
    )


API_CLAIMS = Claims(read=api.read_claim, pay=api.pay)


def stopped(error: Exception) -> Step:
    """Describe why a run stopped."""
    return Step("note", f"Stopped: {type(error).__name__}: {str(error)[:300]}")


def run(claim_id: str, llm: Any = None) -> str:
    """Run the claim agent on one claim, record its steps and stats, return its reply.

    Each attempt has its own thread. A run that fails, or ends without a decision,
    counts a failed attempt.
    """
    impl = implementation()
    thread_id = f"{claim_id}-attempt-{api.read_claim(claim_id)['attempts'] + 1}"
    api.start_claim(claim_id)
    started = time.perf_counter()

    def on_step(step: Step) -> None:
        api.record_step(claim_id, asdict(step))

    try:
        job = Job(f"Claim {claim_id}", thread_id, api.TOOLS, on_step)
        outcome = work(job, claim_id, impl, llm, API_CLAIMS)
    except Exception as error:
        on_step(stopped(error))
        api.release_claim(claim_id)
        raise
    on_step(Step("note", f"Finished: {outcome.reply}"))
    api.record_run(
        claim_id,
        {
            "implementation": impl,
            "model": model_name(),
            "seconds": round(time.perf_counter() - started, 2),
            "input_tokens": outcome.input_tokens,
            "output_tokens": outcome.output_tokens,
            "cost": outcome.cost,
        },
    )
    if api.fetch(f"/claims/{claim_id}")["status"] == "in_progress":
        on_step(Step("note", "Stopped: the agent finished without a decision"))
        api.release_claim(claim_id)
    return outcome.reply
