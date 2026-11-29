"""The UnderCover Agent on the OpenAI Agents SDK."""

from typing import Any

from agents import (
    Agent,
    ModelSettings,
    RunContextWrapper,
    RunHooks,
    Runner,
    function_tool,
    set_tracing_disabled,
)
from agents.models.interface import Model
from openai.types.shared import Reasoning, ReasoningEffort

from agent import api
from agent.usage import OnStep, Outcome, describe

set_tracing_disabled(True)


class StepRecorder(RunHooks[Any]):
    """Report each tool call, with its result, as a step."""

    def __init__(self, on_step: OnStep) -> None:
        self.on_step = on_step

    async def on_tool_end(
        self,
        context: RunContextWrapper[Any],
        agent: Agent[Any],
        tool: Any,
        result: object,
    ) -> None:
        args = getattr(context, "tool_arguments", "")
        self.on_step(describe(tool.name, args, result))


def run(
    claim_id: str,
    instructions: str,
    model: Model,
    reasoning_effort: ReasoningEffort,
    on_step: OnStep,
) -> Outcome:
    """Work one claim with an Agents SDK agent and add up the usage."""
    agent = Agent(
        name="UnderCover Agent",
        instructions=instructions,
        tools=[function_tool(t) for t in api.TOOLS],
        model=model,
        model_settings=ModelSettings(
            preserve_raw_usage=True,
            reasoning=Reasoning(effort=reasoning_effort) if reasoning_effort else None,
        ),
    )
    result = Runner.run_sync(
        agent, f"Claim {claim_id}", hooks=StepRecorder(on_step), max_turns=20
    )
    usage = result.context_wrapper.usage
    return Outcome(
        reply=str(result.final_output),
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        cost=sum((r.raw_usage or {}).get("cost", 0.0) for r in result.raw_responses),
    )
