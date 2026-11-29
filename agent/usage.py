"""What one run of the agent cost, shared by both implementations."""

from collections.abc import Callable
from dataclasses import dataclass

OnStep = Callable[[str], None]
STEP_LENGTH = 300


@dataclass
class Outcome:
    reply: str
    input_tokens: int = 0
    output_tokens: int = 0
    cost: float = 0.0


def describe(name: str, args: object, result: object) -> str:
    """Describe one tool call as a step, keeping long results short."""
    text = str(result)
    short = text if len(text) <= STEP_LENGTH else text[:STEP_LENGTH] + "..."
    return f"{name}({args}) -> {short}"
