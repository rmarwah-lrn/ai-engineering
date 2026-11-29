"""The UnderCover Agent on the OpenAI Agents SDK."""

import time
from typing import Any

from agents import (
    Agent,
    ModelResponse,
    ModelSettings,
    RunContextWrapper,
    RunHooks,
    Runner,
    function_tool,
    set_tracing_disabled,
)
from agents.models.interface import Model
from openai.types.responses import ResponseFunctionToolCall
from openai.types.shared import Reasoning, ReasoningEffort

from agent.usage import Job, OnStep, Outcome, Step, describe, model_call

set_tracing_disabled(True)


def cost_of(response: ModelResponse) -> float:
    """Return the cost OpenRouter reported for one model response."""
    return (response.raw_usage or {}).get("cost", 0.0)


class StepRecorder(RunHooks[Any]):
    """Report each model call and each tool call as a timed step."""

    def __init__(self, on_step: OnStep) -> None:
        self.on_step = on_step
        self.model_started = 0.0
        self.tools_started: dict[str, float] = {}

    async def on_llm_start(self, *args: Any, **kwargs: Any) -> None:
        self.model_started = time.perf_counter()

    async def on_llm_end(
        self,
        context: RunContextWrapper[Any],
        agent: Agent[Any],
        response: ModelResponse,
    ) -> None:
        calls = [
            item.name
            for item in response.output
            if isinstance(item, ResponseFunctionToolCall)
        ]
        self.on_step(
            Step(
                "model",
                model_call(calls),
                time.perf_counter() - self.model_started,
                response.usage.input_tokens,
                response.usage.output_tokens,
                cost_of(response),
            )
        )

    async def on_tool_start(
        self, context: RunContextWrapper[Any], agent: Agent[Any], tool: Any
    ) -> None:
        key = getattr(context, "tool_call_id", tool.name)
        self.tools_started[key] = time.perf_counter()

    async def on_tool_end(
        self,
        context: RunContextWrapper[Any],
        agent: Agent[Any],
        tool: Any,
        result: object,
    ) -> None:
        key = getattr(context, "tool_call_id", tool.name)
        seconds = time.perf_counter() - self.tools_started.pop(key)
        args = getattr(context, "tool_arguments", "")
        self.on_step(Step("tool", describe(tool.name, args, result), seconds))


def run(
    job: Job, instructions: str, model: Model, reasoning_effort: ReasoningEffort
) -> Outcome:
    """Work one claim with an Agents SDK agent and add up the usage."""
    agent = Agent(
        name="UnderCover Agent",
        instructions=instructions,
        tools=[function_tool(t) for t in job.tools],
        model=model,
        model_settings=ModelSettings(
            preserve_raw_usage=True,
            reasoning=Reasoning(effort=reasoning_effort) if reasoning_effort else None,
        ),
    )
    result = Runner.run_sync(
        agent, f"Claim {job.claim_id}", hooks=StepRecorder(job.on_step), max_turns=20
    )
    usage = result.context_wrapper.usage
    return Outcome(
        reply=str(result.final_output),
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        cost=sum(cost_of(r) for r in result.raw_responses),
    )
