"""The UnderCover Agent on LangChain's create_agent."""

from typing import Any
from uuid import UUID

from langchain.agents import create_agent
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.tools import tool

from agent import api
from agent.usage import OnStep, Outcome, describe


class StepRecorder(BaseCallbackHandler):
    """Report each tool call, with its result, as a step."""

    def __init__(self, on_step: OnStep) -> None:
        self.on_step = on_step
        self.calls: dict[UUID, tuple[str, str]] = {}

    def on_tool_start(
        self,
        serialized: dict[str, Any],
        input_str: str,
        *,
        run_id: UUID,
        **kwargs: Any,
    ) -> None:
        self.calls[run_id] = (serialized["name"], input_str)

    def on_tool_end(self, output: Any, *, run_id: UUID, **kwargs: Any) -> None:
        name, args = self.calls.pop(run_id)
        self.on_step(describe(name, args, getattr(output, "content", output)))


def run(
    claim_id: str,
    thread_id: str,
    instructions: str,
    llm: BaseChatModel,
    on_step: OnStep,
) -> Outcome:
    """Work one claim with create_agent and add up the usage."""
    agent = create_agent(
        llm, tools=[tool(t) for t in api.TOOLS], system_prompt=instructions
    )
    result = agent.invoke(
        {"messages": [{"role": "user", "content": f"Claim {claim_id}"}]},
        config={
            "configurable": {"thread_id": thread_id},
            "callbacks": [StepRecorder(on_step)],
        },
    )
    replies = [m for m in result["messages"] if isinstance(m, AIMessage)]
    usage = [m.usage_metadata for m in replies if m.usage_metadata]
    return Outcome(
        reply=result["messages"][-1].text,
        input_tokens=sum(u["input_tokens"] for u in usage),
        output_tokens=sum(u["output_tokens"] for u in usage),
        cost=sum(
            m.response_metadata.get("token_usage", {}).get("cost", 0.0) for m in replies
        ),
    )
