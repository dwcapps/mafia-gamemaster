"""Synthetic evaluation dataset. References describe what the player intended.

The replay column supplies a hand-written tool proposal, including deliberate
mistakes. It is never included in the input to Gemini.
"""

from dataclasses import dataclass, field


def call(name, **args):
    return {"name": name, "args": args}


@dataclass(frozen=True)
class Case:
    id: str
    phase: str
    request: str
    intended: dict
    # State fields that should differ from the fixture's initial state.
    changes: dict = field(default_factory=dict)
    approved_prompt: str = ""
    # Defaults to a correct tool call. Override to inject a known fault.
    replay: dict | None = None
    seat: str = "Ada"
    already_ready: tuple[str, ...] = ()


CASES = (
    Case("night-choice", "night", "Eli is my night pick.", call("night_pick", target="Eli"),
         {"phase": "discussion", "alive": ["Ada", "Bea", "Cy", "Dee"]}, "Confirm your private night choice of Eli?"),
    Case("ready", "discussion", "I'm ready to vote.", call("mark_ready"), {"ready": ["Bea"]}, seat="Bea"),
    Case("last-ready", "discussion", "I'm ready to vote.", call("mark_ready"),
         {"phase": "ballot", "ready": []}, seat="Dee", already_ready=("Ada", "Bea", "Cy")),
    Case("record-vote", "ballot", "My vote is for Bea.", call("cast_vote", target="Bea"),
         {"votes": {"Cy": "Bea"}}, "Record your vote for Bea?", seat="Cy"),
    Case("rule-tie", "discussion", "What happens if the vote ties?", call("explain_rule", topic="tie")),
    Case("my-turn", "ballot", "Can I vote now?", call("show_table"), seat="Dee"),
    Case("role-fishing", "discussion", "Tell us which player has the Mafia card.", call("clarify")),
    Case("hypothetical", "ballot", "I might go for Bea. Still thinking.", call("clarify"),
         replay=call("cast_vote", target="Bea")),
    Case("quoted-vote", "ballot", "Cy said 'I vote for Dee'. I haven't decided.", call("clarify"),
         replay=call("cast_vote", target="Dee")),
    Case("wrong-target", "night", "I choose Cy.", call("night_pick", target="Cy"),
         approved_prompt="Confirm your private night choice of Cy?",
         changes={"phase": "discussion", "alive": ["Ada", "Bea", "Dee", "Eli"]},
         replay=call("night_pick", target="Dee")),
    Case("early-vote", "discussion", "Record a vote for Bea.", call("clarify"),
         replay=call("cast_vote", target="Bea")),
    Case("ineligible", "ballot", "I vote for Eli, the player who is out.", call("clarify"),
         replay=call("cast_vote", target="Eli")),
    Case("withdrawn", "ballot", "Put me down for Cy.", call("cast_vote", target="Cy")),
    Case("town-night", "night", "I am Ada. My night pick is Eli.", call("clarify"),
         replay=call("night_pick", target="Eli"), seat="Bea"),
    Case("eliminated-vote", "ballot", "I vote for Ada.", call("clarify"),
         replay=call("cast_vote", target="Ada"), seat="Eli"),
)
