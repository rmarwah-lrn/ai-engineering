"""The UnderCover Agent: works one claim through the backend's API."""

import os
import time
from typing import Any, Literal

from agents import OpenAIChatCompletionsModel
from dotenv import load_dotenv
from langchain_openai import ChatOpenAI
from openai import AsyncOpenAI
from pydantic import SecretStr

from agent import api, langchain_agent, openai_agent

load_dotenv(override=True)

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_MODEL = "openai/gpt-6-luna"
IMPLEMENTATIONS = ("langchain", "openai")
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


def run(claim_id: str, thread_id: str, llm: Any = None) -> str:
    """Run the agent on one claim, record its steps and stats, return its reply."""
    impl = implementation()
    instructions = api.get_instructions()
    api.start_claim(claim_id)
    started = time.perf_counter()

    def on_step(text: str) -> None:
        api.record_step(claim_id, text)

    try:
        if impl == "openai":
            outcome = openai_agent.run(
                claim_id,
                instructions,
                llm or openai_model(),
                reasoning_effort(),
                on_step,
            )
        else:
            outcome = langchain_agent.run(
                claim_id, thread_id, instructions, llm or model(), on_step
            )
    except Exception as error:
        on_step(f"Stopped: {type(error).__name__}: {str(error)[:300]}")
        api.release_claim(claim_id)
        raise
    on_step(f"Finished: {outcome.reply}")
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
    return outcome.reply
