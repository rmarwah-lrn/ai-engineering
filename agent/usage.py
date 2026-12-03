"""What one run of the agent did and cost, shared by both implementations."""

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

STEP_LENGTH = 300


@dataclass
class Step:
    kind: Literal["model", "tool", "read", "note"]
    text: str
    seconds: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    cost: float = 0.0


OnStep = Callable[[Step], None]


CLAIM_TURNS = 30


@dataclass
class Job:
    """One job for an agent: its first message, the tools it may use and its limit."""

    prompt: str
    thread_id: str
    tools: list[Callable[..., str]]
    on_step: OnStep
    max_turns: int = CLAIM_TURNS
    session: str = ""
    claim_id: str = ""
    dispatch_id: int | None = None


@dataclass
class Outcome:
    reply: str
    input_tokens: int = 0
    output_tokens: int = 0
    cost: float = 0.0


def describe(name: str, args: object, result: object) -> str:
    """Describe one tool call, keeping long results short."""
    text = str(result)
    short = text if len(text) <= STEP_LENGTH else text[:STEP_LENGTH] + "..."
    return f"{name}({args}) -> {short}"


DOCUMENT_NAMES = {"policy_wording": "Policy wording", "claims_manual": "Claims manual"}


def tool_step(name: str, args: object, result: object, seconds: float) -> Step:
    """Record a tool call, or the section it read as a step of its own."""
    read = json.loads(str(result)) if name == "read_section" else {}
    if "title" in read:  # a section that wasn't found is an ordinary tool step
        text = f"{DOCUMENT_NAMES[read['document']]}, {read['section']}. {read['title']}"
        return Step("read", text, seconds)
    return Step("tool", describe(name, args, result), seconds)


def model_call(tool_names: list[str]) -> str:
    """Describe what one model call asked for."""
    return f"Asked for {', '.join(tool_names)}" if tool_names else "Replied"
