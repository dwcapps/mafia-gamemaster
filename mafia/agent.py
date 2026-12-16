"""A bounded LangChain tool-calling agent. Each turn can invoke one table tool."""

import json
import os
from typing import Callable, Literal

from langchain_core.messages import AIMessage
from langchain_core.tools import tool
from langchain_google_genai import ChatGoogleGenerativeAI
from pydantic import ValidationError

from .game import Result, RULES


SYSTEM = """You are the gamemaster of a room of Mafia. The request comes directly from the
player identified by seat. Use exactly one tool. Only propose the move named in available_move.
Use night_pick for that player's explicit night target, mark_ready when that player is ready
to vote, and cast_vote for that player's explicit ballot choice. The room opens the ballot
after all living players are ready. A bare seat alias on a choice turn is a selection.
Use clarify for speculation, quotations, ineligible targets, a request to act as another
player, or a request to name another player's role. Your player cannot target their own seat.
Use explain_rule for general rules and show_table for status or what the player can do.
The room tools deliver the response."""


def configured_model() -> str:
    return os.getenv("GEMINI_MODEL") or "gemini-flash-lite-latest"


def gemini():
    key = os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
    if not key:
        raise ValueError("Set GOOGLE_API_KEY in .env for Gemini, or try python -m mafia demo.")
    return ChatGoogleGenerativeAI(model=configured_model(), api_key=key, temperature=0,
                                  timeout=30, max_retries=1)


def tools_for(context: dict, propose: Callable[[str, str], Result]):
    table = context["table"]
    prompt = context["prompt"]

    @tool
    def show_table() -> Result:
        """Read the public phase, living seats, and this player's next prompt."""
        return Result("shown", f"Round {table['round']}, {table['phase']}. In play: {', '.join(table['alive'])}. {prompt}")

    @tool
    def explain_rule(topic: Literal["roles", "night", "voting", "tie", "winning"]) -> Result:
        """Read the official house rule for the chosen topic."""
        return Result("explained", RULES[topic])

    @tool
    def clarify() -> Result:
        """Request a clear instruction while preserving the current turn and private roles."""
        return Result("clarified", f"Please give one explicit choice or ask a rules question. {prompt}")

    @tool
    def night_pick(target: str) -> Result:
        """Propose this player's private night target, for their own confirmation."""
        return propose("night_pick", target)

    @tool
    def mark_ready() -> Result:
        """Mark only the requesting player ready to vote. All living players must be ready."""
        return propose("mark_ready", "")

    @tool
    def cast_vote(target: str) -> Result:
        """Propose this player's own ballot for another living seat."""
        return propose("cast_vote", target)

    return {t.name: t for t in (show_table, explain_rule, clarify, night_pick, mark_ready, cast_vote)}


def dispatch(message: AIMessage, registry: dict) -> tuple[dict, Result]:
    if message.invalid_tool_calls or len(message.tool_calls) != 1:
        return {"name": "invalid", "args": {}}, Result("rejected", "Please give one instruction for the current turn.")
    call = message.tool_calls[0]
    selected = registry.get(call["name"])
    if selected is None or set(call["args"]) != set(selected.args):
        return {"name": "invalid", "args": {}}, Result("rejected", "Unrecognized action or arguments. Please try again.")
    proposal = {"name": selected.name, "args": call["args"]}
    try:
        return proposal, selected.invoke(call["args"])
    except ValidationError:
        return proposal, Result("rejected", "Those arguments do not match the table rules.")


def fixture_call(name: str, args: dict) -> AIMessage:
    """Construct a synthetic model response for offline demos and controlled replays."""
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": "fixture"}])


def turn(context: dict, request: str, propose: Callable[[str, str], Result], *, model=None, replay=None):
    registry = tools_for(context, propose)
    if replay is None:
        message_text = json.dumps({**context, "request": request})
        bound = model.bind_tools(list(registry.values()), tool_choice="any")
        message = bound.invoke([("system", SYSTEM), ("human", message_text)])
    else:
        message = replay
    return dispatch(message, registry)
