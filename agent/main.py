"""The UnderCover Agent: works one claim through the backend's API."""

import os
import time
from typing import Any

from dotenv import load_dotenv
from langchain_openai import ChatOpenAI
from pydantic import SecretStr

from agent import api, langchain_agent

load_dotenv(override=True)

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_MODEL = "openai/gpt-6-luna"
IMPLEMENTATIONS = ("langchain",)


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


def model() -> ChatOpenAI:
    """Return the LangChain chat model on OpenRouter."""
    return ChatOpenAI(
        model=model_name(),
        base_url=OPENROUTER_BASE_URL,
        api_key=SecretStr(os.environ["OPENROUTER_API_KEY"]),
        reasoning_effort=None if os.getenv("MODEL_NAME") else "low",
    )


def run(claim_id: str, thread_id: str, llm: Any = None) -> str:
    """Run the agent on one claim, record its steps and stats, return its reply."""
    impl = implementation()
    instructions = api.get_instructions()
    api.start_claim(claim_id)
    started = time.perf_counter()

    def on_step(text: str) -> None:
        api.record_step(claim_id, text)

    outcome = langchain_agent.run(
        claim_id, thread_id, instructions, llm or model(), on_step
    )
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
