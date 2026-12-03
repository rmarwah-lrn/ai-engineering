"""Stub models for both implementations, scripted from the same turns."""

import json
from typing import Any

from agents.items import ModelResponse
from agents.models.interface import Model
from agents.usage import Usage
from langchain_core.exceptions import ModelRateLimitError
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from openai.types.responses import (
    ResponseFunctionToolCall,
    ResponseOutputMessage,
    ResponseOutputText,
)

USAGE = {"input_tokens": 100, "output_tokens": 10}


def turns(payout: float, claim_id: str = "CLM-1001") -> list[dict[str, Any]]:
    """The turns of a claim agent that approves a claim with the payout."""
    decision = {
        "claim_id": claim_id,
        "decision": "approve",
        "payout": payout,
        "reasons": "A covered delay.",
        "policy_section": "Section 3, Trip Delay",
    }
    return [
        {"calls": [("get_claim", {"claim_id": claim_id})], "cost": 0.001},
        {
            "calls": [
                ("get_policy", {"policy_id": "POL-2001"}),
                ("get_claim_history", {"customer_id": "CUS-3001"}),
                ("read_section", {"document": "policy_wording", "section": "3"}),
            ],
            "cost": 0.001,
        },
        {"calls": [("record_decision", decision)], "cost": 0.001},
        {"text": f"Approved, ${payout:,.2f}.", "cost": 0.002},
    ]


class LangChainStub(GenericFakeChatModel):
    """A LangChain chat model that gives scripted replies."""

    def bind_tools(self, tools, **kwargs):
        return self


class ModelFailure(Exception):
    """What a stub model raises for a turn scripted as an error."""


class RateLimited(ModelRateLimitError):
    """What a stub model raises for a turn scripted as a rate limit."""


def fail_if_scripted(turn: dict[str, Any]) -> None:
    """Raise the error a turn is scripted to raise, if any."""
    if "error" in turn:
        raise ModelFailure(turn["error"])
    if "rate_limit" in turn:
        raise RateLimited("Error code: 429 - too many requests")


def messages(script: list[dict[str, Any]]):
    for turn in script:
        fail_if_scripted(turn)
        if "stop" in turn:  # the agent is stopped, as by Ctrl-C or a restart
            raise KeyboardInterrupt
        yield AIMessage(
            content=turn.get("text", ""),
            tool_calls=[
                {"name": name, "args": args, "id": f"call-{i}"}
                for i, (name, args) in enumerate(turn.get("calls", []))
            ],
            usage_metadata={**USAGE, "total_tokens": 110},
            response_metadata={"token_usage": {"cost": turn["cost"]}},
        )


def langchain_stub(script: list[dict[str, Any]]) -> LangChainStub:
    return LangChainStub(messages=messages(script))


class OpenAIStub(Model):
    """An Agents SDK model that gives scripted responses."""

    def __init__(self, script: list[dict[str, Any]]) -> None:
        self.turns = iter(enumerate(script))

    @staticmethod
    def response(n: int, turn: dict[str, Any]) -> ModelResponse:
        output: list[Any] = [
            ResponseFunctionToolCall(
                type="function_call",
                call_id=f"call-{n}-{i}",
                name=name,
                arguments=json.dumps(args),
            )
            for i, (name, args) in enumerate(turn.get("calls", []))
        ]
        if "text" in turn:
            output.append(
                ResponseOutputMessage(
                    id=f"msg-{n}",
                    type="message",
                    role="assistant",
                    status="completed",
                    content=[
                        ResponseOutputText(
                            type="output_text", text=turn["text"], annotations=[]
                        )
                    ],
                )
            )
        return ModelResponse(
            output=output,
            usage=Usage(
                requests=1, input_tokens=100, output_tokens=10, total_tokens=110
            ),
            response_id=None,
            raw_usage={"cost": turn["cost"]},
        )

    async def get_response(self, *args, **kwargs) -> ModelResponse:
        n, turn = next(self.turns)
        fail_if_scripted(turn)
        return self.response(n, turn)

    def stream_response(self, *args, **kwargs):
        raise NotImplementedError


def scripted(implementation: str, script: list[dict[str, Any]]) -> Any:
    """A stub model for either implementation that follows a script."""
    return (
        langchain_stub(script) if implementation == "langchain" else OpenAIStub(script)
    )


def stub(
    implementation: str, payout: float, fail: bool = False, claim_id: str = "CLM-1001"
) -> Any:
    """A claim agent that approves the claim, or fails after reading it."""
    script = turns(payout, claim_id)
    if fail:
        script = [script[0], {"error": "Error code: 429 - rate limit exceeded"}]
    return scripted(implementation, script)
