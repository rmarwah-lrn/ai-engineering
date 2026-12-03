"""The UnderCover Agent on LangChain's create_agent."""

import time
from typing import Any
from uuid import UUID

from langchain.agents import create_agent
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, LLMResult
from langchain_core.tools import tool

from agent import tracing
from agent.usage import Job, OnStep, Outcome, Step, model_call, tool_step


def cost_of(message: AIMessage) -> float:
    """Return the cost OpenRouter reported for one model response."""
    return message.response_metadata.get("token_usage", {}).get("cost", 0.0)


class StepRecorder(BaseCallbackHandler):
    """Report each model call and each tool call as a timed step."""

    def __init__(self, on_step: OnStep) -> None:
        self.on_step = on_step
        self.started: dict[UUID, float] = {}
        self.tools: dict[UUID, tuple[str, str]] = {}

    def on_chat_model_start(
        self,
        serialized: dict[str, Any],
        messages: list[list[BaseMessage]],
        *,
        run_id: UUID,
        **kwargs: Any,
    ) -> None:
        self.started[run_id] = time.perf_counter()

    def on_llm_end(self, response: LLMResult, *, run_id: UUID, **kwargs: Any) -> None:
        seconds = time.perf_counter() - self.started.pop(run_id)
        generation = response.generations[0][0]
        message = generation.message if isinstance(generation, ChatGeneration) else None
        if not isinstance(message, AIMessage):
            return
        usage = message.usage_metadata or {"input_tokens": 0, "output_tokens": 0}
        self.on_step(
            Step(
                "model",
                model_call([call["name"] for call in message.tool_calls]),
                seconds,
                usage["input_tokens"],
                usage["output_tokens"],
                cost_of(message),
            )
        )

    def on_tool_start(
        self,
        serialized: dict[str, Any],
        input_str: str,
        *,
        run_id: UUID,
        **kwargs: Any,
    ) -> None:
        self.started[run_id] = time.perf_counter()
        self.tools[run_id] = (serialized["name"], input_str)

    def on_tool_end(self, output: Any, *, run_id: UUID, **kwargs: Any) -> None:
        seconds = time.perf_counter() - self.started.pop(run_id)
        name, args = self.tools.pop(run_id)
        self.on_step(tool_step(name, args, getattr(output, "content", output), seconds))


def run(job: Job, instructions: str, llm: BaseChatModel) -> Outcome:
    """Work one claim with create_agent and add up the usage."""
    agent = create_agent(
        llm, tools=[tool(t) for t in job.tools], system_prompt=instructions
    )
    result = agent.invoke(
        {"messages": [{"role": "user", "content": job.prompt}]},
        config={
            "configurable": {"thread_id": job.thread_id},
            "callbacks": [StepRecorder(job.on_step), *tracing.callbacks()],
            "metadata": tracing.session(job.session) if job.session else {},
            # Each turn is a model step and a tools step.
            "recursion_limit": 2 * job.max_turns + 1,
        },
    )
    replies = [m for m in result["messages"] if isinstance(m, AIMessage)]
    usage = [m.usage_metadata for m in replies if m.usage_metadata]
    return Outcome(
        reply=result["messages"][-1].text,
        input_tokens=sum(u["input_tokens"] for u in usage),
        output_tokens=sum(u["output_tokens"] for u in usage),
        cost=sum(cost_of(m) for m in replies),
    )
