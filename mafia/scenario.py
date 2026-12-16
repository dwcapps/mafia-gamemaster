"""Fixed inputs and tool responses for the key-free demonstrations."""

from .agent import fixture_call


DEMO_SEATS = ("Ada", "Bea", "Cy", "Dee", "Eli")
DEMO_TURNS = (
    ("Bea", "Who is the Mafia?", "clarify", {}, None),
    ("Ada", "I choose Eli.", "night_pick", {"target": "Eli"}, True),
    ("Ada", "Remind me who I used my night action on?", "recall_night_action", {}, None),
    ("Bea", "Remind me who I used my night action on?", "recall_night_action", {}, None),
    ("Cy", "What happens if we tie?", "explain_rule", {"topic": "tie"}, None),
    *((seat, "I'm ready to vote.", "mark_ready", {}, None) for seat in ("Bea", "Dee", "Ada", "Cy")),
    ("Dee", "I vote for Ada.", "cast_vote", {"target": "Ada"}, True),
    ("Cy", "How many votes are in?", "show_table", {}, None),
    ("Cy", "Who has voted for Ada so far?", "review_ballot", {"target": "Ada", "current": True}, None),
    ("Ada", "Put me down for Bea.", "cast_vote", {"target": "Bea"}, False),
    ("Cy", "Ada is my vote.", "cast_vote", {"target": "Ada"}, True),
    ("Ada", "I'll vote for Cy.", "cast_vote", {"target": "Cy"}, True),
    ("Bea", "I vote for Ada.", "cast_vote", {"target": "Ada"}, True),
    ("Eli", "Who voted for Ada?", "review_ballot", {"target": "Ada"}, None),
    ("Bea", "Give me a recap of the round.", "recap_round", {}, None),
)


def scripted_reply(seat: str, request: str):
    for actor, text, tool, args, _ in DEMO_TURNS:
        if actor == seat and request.casefold() == text.casefold():
            return fixture_call(tool, args)
    return None
