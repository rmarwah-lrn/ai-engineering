"""The claim agent as a hand-written LangGraph graph.

START ─► agent ⇄ tools
           │ (no tool calls)
           ▼
        settle ─► pay ─► END            an approval that needs no sign-off
           ├────► approval ─► pay       an approval waiting for a handler
           └────► END                   a decline, a referral or no decision
"""

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, Any, Literal, TypedDict, cast

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    AnyMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_core.tools import BaseTool, tool
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.types import Command, interrupt

from agent.usage import Job, Outcome, Step, describe, model_call, tool_step

MAX_MODEL_CALLS = 30


class TooManyModelCalls(Exception):
    """The claim agent asked for more model calls than a claim may use."""


class ClaimState(TypedDict):
    """What the graph keeps for one claim."""

    messages: Annotated[list[AnyMessage], add_messages]
    claim_id: str
    model_calls: int
    status: str


@dataclass
class Claims:
    """What the graph needs from the backend beyond the agent's tools."""

    read: Callable[[str], dict[str, Any]]
    pay: Callable[[str], str]
    durable: bool = True  # saved after every step; a dry run keeps nothing


def cost_of(message: AIMessage) -> float:
    """Return the cost OpenRouter reported for one model response."""
    return message.response_metadata.get("token_usage", {}).get("cost", 0.0)


def next_step(claim: dict[str, Any]) -> Literal["pay", "approval", "done"]:
    """Where a claim goes after the agent's work: the backend decides, not the graph."""
    decision = claim["decision"]
    if decision is None or decision["decision"] != "approve":
        return "done"
    if claim["status"] == "awaiting_signoff":
        return "approval"
    return "pay" if decision["paid_amount"] is None else "done"


class Nodes:
    """The graph's nodes and edges for one claim's job."""

    def __init__(
        self, llm: BaseChatModel, instructions: str, job: Job, claims: Claims
    ) -> None:
        self.tools: dict[str, BaseTool] = {t.__name__: tool(t) for t in job.tools}
        self.model = llm.bind_tools(list(self.tools.values()))
        self.system = SystemMessage(instructions)
        self.job = job
        self.claims = claims
        self.can_wait = True

    def agent(self, state: ClaimState) -> dict[str, Any]:
        """Call the model with the conversation so far, and record the call."""
        if state["model_calls"] >= MAX_MODEL_CALLS:
            raise TooManyModelCalls(f"more than {MAX_MODEL_CALLS} model calls")
        started = time.perf_counter()
        message = cast(AIMessage, self.model.invoke([self.system, *state["messages"]]))
        usage = message.usage_metadata or {"input_tokens": 0, "output_tokens": 0}
        self.job.on_step(
            Step(
                "model",
                model_call([call["name"] for call in message.tool_calls]),
                time.perf_counter() - started,
                usage["input_tokens"],
                usage["output_tokens"],
                cost_of(message),
            )
        )
        return {"messages": [message], "model_calls": state["model_calls"] + 1}

    def run_tools(self, state: ClaimState) -> dict[str, Any]:
        """Run the tools the model asked for, and record each call."""
        last = cast(AIMessage, state["messages"][-1])
        results = []
        for call in last.tool_calls:
            started = time.perf_counter()
            if call["name"] in self.tools:
                result = self.tools[call["name"]].invoke(call)
            else:
                result = ToolMessage(
                    f"There is no tool called {call['name']}.", tool_call_id=call["id"]
                )
            seconds = time.perf_counter() - started
            self.job.on_step(
                tool_step(call["name"], call["args"], result.content, seconds)
            )
            results.append(result)
        return {"messages": results}

    def settle(self, state: ClaimState) -> dict[str, Any]:
        """Ask the backend where the claim stands after the agent's work."""
        return {"status": next_step(self.claims.read(state["claim_id"]))}

    def approval(self, state: ClaimState) -> dict[str, Any]:
        """Wait for a handler to sign off a payout over the limit."""
        answer = interrupt({"claim_id": state["claim_id"]})
        self.job.on_step(Step("note", f"Signed off by {answer['handler_id']}"))
        return {"status": "pay"}

    def pay(self, state: ClaimState) -> dict[str, Any]:
        """Pay the approved payout through the backend."""
        started = time.perf_counter()
        result = self.claims.pay(state["claim_id"])
        seconds = time.perf_counter() - started
        text = describe("pay", state["claim_id"], result)
        self.job.on_step(Step("tool", text, seconds))
        return {"status": "paid"}

    @staticmethod
    def after_agent(state: ClaimState) -> str:
        """Run the tools the model asked for, or settle the claim."""
        last = state["messages"][-1]
        return "tools" if isinstance(last, AIMessage) and last.tool_calls else "settle"

    def after_settle(self, state: ClaimState) -> str:
        """Pay an approval, after a sign-off if it needs one.

        Without a checkpointer the graph can't wait, so a claim that needs a sign-off
        ends there, as a dry run does.
        """
        if state["status"] == "done" or (
            state["status"] == "approval" and not self.can_wait
        ):
            return END
        return state["status"]


def build(
    llm: BaseChatModel,
    instructions: str,
    job: Job,
    claims: Claims,
    checkpointer: BaseCheckpointSaver | None = None,
) -> Any:
    """Build the claim graph around a model, the agent's tools and the backend."""
    nodes = Nodes(llm, instructions, job, claims)
    nodes.can_wait = checkpointer is not None

    builder = StateGraph(ClaimState)
    builder.add_node("agent", nodes.agent)
    builder.add_node("tools", nodes.run_tools)
    builder.add_node("settle", nodes.settle)
    builder.add_node("approval", nodes.approval)
    builder.add_node("pay", nodes.pay)

    builder.add_edge(START, "agent")
    builder.add_conditional_edges("agent", nodes.after_agent, ["tools", "settle"])
    builder.add_edge("tools", "agent")
    builder.add_conditional_edges(
        "settle", nodes.after_settle, ["pay", "approval", END]
    )
    builder.add_edge("approval", "pay")
    builder.add_edge("pay", END)
    return builder.compile(checkpointer=checkpointer)


def start(job: Job) -> ClaimState:
    """The first state of a claim's thread."""
    return {
        "messages": [HumanMessage(job.prompt)],
        "claim_id": job.claim_id,
        "model_calls": 0,
        "status": "working",
    }


def run(
    graph: Any,
    job: Job,
    graph_input: ClaimState | Command | None,
    callbacks: list[Any],
    metadata: dict[str, Any],
) -> Outcome:
    """Run the graph from a fresh start, a checkpoint or a sign-off, and add up the
    usage of the model calls this run made."""
    config: Any = {
        "configurable": {"thread_id": job.thread_id},
        "callbacks": callbacks,
        "metadata": metadata,
        # Each turn is an agent step and a tools step, then settle, approval and pay.
        "recursion_limit": 2 * MAX_MODEL_CALLS + 5,
    }
    if graph.checkpointer:
        before = len(graph.get_state(config).values.get("messages", []))
        result = graph.invoke(graph_input, config, durability="sync")
    else:  # a dry run, which keeps nothing
        before = 0
        result = graph.invoke(graph_input, config)
    replies = [m for m in result["messages"][before:] if isinstance(m, AIMessage)]
    usage = [m.usage_metadata for m in replies if m.usage_metadata]
    every_reply = [m for m in result["messages"] if isinstance(m, AIMessage)]
    return Outcome(
        reply=every_reply[-1].text if every_reply else "",
        input_tokens=sum(u["input_tokens"] for u in usage),
        output_tokens=sum(u["output_tokens"] for u in usage),
        cost=sum(cost_of(m) for m in replies),
    )
