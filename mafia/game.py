"""Authoritative rules for a one-Mafia, open-discussion tabletop game."""

import random
import re
from collections import Counter
from dataclasses import dataclass, field


RULES = {
    "roles": "One player is Mafia. Everyone else is Town. The gamemaster deals each role privately.",
    "night": "At night the Mafia privately selects one other living player to leave the game.",
    "voting": "The ballot opens when every living player is ready. Each living player votes once for another living player. A sole highest tally leaves. Individual votes become public once the ballot closes.",
    "tie": "A tie for the highest tally ends the day with everyone still in play. Night follows.",
    "winning": "Town wins if the Mafia leaves. Mafia wins when the number of living Mafia reaches the number of living Town.",
}


@dataclass(frozen=True)
class Result:
    status: str
    message: str
    confirmation_id: str | None = None
    public_announcement: bool = False


@dataclass(frozen=True)
class Move:
    action: str
    seat: str
    target: str = ""

    def prompt(self) -> str:
        if self.action == "night_pick":
            return f"Confirm your private night choice of {self.target}?"
        return f"Record your vote for {self.target}?"


@dataclass
class Game:
    seats: tuple[str, ...]
    mafia: str = field(repr=False)
    alive: list[str] = field(init=False)
    phase: str = field(default="night", init=False)
    round: int = field(default=1, init=False)
    ready: set[str] = field(default_factory=set, init=False, repr=False)
    votes: dict[str, str] = field(default_factory=dict, init=False, repr=False)
    _round_events: dict[int, list[str]] = field(default_factory=dict, init=False, repr=False)
    _night_choices: dict[int, str] = field(default_factory=dict, init=False, repr=False)
    _closed_ballots: dict[int, dict[str, str]] = field(default_factory=dict, init=False, repr=False)
    winner: str | None = field(default=None, init=False)

    def __post_init__(self):
        if not 4 <= len(self.seats) <= 8:
            raise ValueError("Seat 4 to 8 players.")
        if any(not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,15}", name) for name in self.seats):
            raise ValueError("Use short seat aliases such as Ada or P1 (up to 16 characters).")
        if len({name.casefold() for name in self.seats}) != len(self.seats):
            raise ValueError("Give every seat a distinct alias.")
        if self.mafia not in self.seats:
            raise ValueError("The Mafia must occupy a seat.")
        self.alive = list(self.seats)

    @classmethod
    def deal(cls, seats: list[str]):
        if not seats:
            raise ValueError("Seat 4 to 8 players.")
        return cls(tuple(seats), random.SystemRandom().choice(seats))

    def available_move(self, seat: str) -> str | None:
        if seat in self.alive:
            if self.phase == "night" and seat == self.mafia:
                return "night_pick"
            if self.phase == "discussion" and seat not in self.ready:
                return "mark_ready"
            if self.phase == "ballot" and seat not in self.votes:
                return "cast_vote"
        return None

    def public_view(self) -> dict:
        return {
            "round": self.round, "phase": self.phase, "alive": self.alive.copy(),
            "winner": self.winner, "recent_events": self.events[-3:],
        }

    @property
    def events(self) -> list[str]:
        return [event for events in self._round_events.values() for event in events]

    @property
    def progress(self) -> dict:
        return {"ready": len(self.ready), "votes": len(self.votes)}

    def night_history(self, seat: str, round_number: int = 0) -> Result:
        if seat != self.mafia:
            return Result("rejected", "Private night choices are available only to the Mafia seat.")
        number = round_number or max(self._night_choices, default=0)
        if number not in self._night_choices:
            message = (f"You have no confirmed action for Night {number}." if round_number
                       else "You have no confirmed night actions yet.")
            return Result("shown", message)
        return Result("shown", f"On Night {number}, you chose {self._night_choices[number]}.")

    def ballot_history(self, round_number: int = 0, voter: str = "", target: str = "", current: bool = False) -> Result:
        number = round_number or (self.round if current else max(self._closed_ballots, default=self.round))
        ballot = self._closed_ballots.get(number)
        if ballot is None:
            message = f"Round {number} has no published votes. Individual votes become public when the ballot closes."
            return Result("shown", message)
        voter_filter = voter.strip().casefold()
        target_filter = target.strip().casefold()
        lines = [
            f"{seat} voted for {ballot[seat]}."
            for seat in self.seats if seat in ballot
            and (not voter_filter or seat.casefold() == voter_filter)
            and (not target_filter or ballot[seat].casefold() == target_filter)
        ]
        message = " ".join(lines) or "No published votes match that request."
        return Result("shown", f"Round {number} ballot. {message}")

    def recap(self, round_number: int = 0) -> Result:
        number = round_number or max(self._round_events, default=self.round)
        events = self._round_events.get(number)
        if not events:
            message = ("The first night has started. There are no public results yet." if number == self.round == 1
                       else f"There are no public results for Round {number} yet.")
            return Result("shown", message)
        message = " ".join(events)
        if number in self._closed_ballots:
            tally = Counter(self._closed_ballots[number].values())
            totals = ", ".join(f"{seat} {count}" for seat, count in tally.most_common())
            message += f" Final tally was {totals}."
        return Result("shown", f"Round {number} recap. {message}")

    def prompt(self, seat: str) -> str:
        move = self.available_move(seat)
        if self.winner:
            return f"{self.winner} wins."
        if seat not in self.alive:
            return "You are out. You can follow the room and ask about the rules."
        if move == "night_pick":
            return "Choose another living player for your private night action."
        if move == "mark_ready":
            return "Discuss with the table. Tell me when you are ready to vote."
        if move == "cast_vote":
            return "Choose another living player for your ballot."
        if self.phase == "night":
            return "Wait for dawn."
        if self.phase == "discussion":
            return "You are marked ready. The ballot opens when all living players are ready."
        return "Your vote is in. The ballot closes after the remaining votes."

    def validate(self, seat: str, action: str, target: str = "") -> Move | Result:
        if action != self.available_move(seat):
            return Result("rejected", "That action is unavailable for your seat.")
        if action == "mark_ready":
            return Move(action, seat)
        target = next((name for name in self.alive if name.casefold() == target.strip().casefold()), "")
        if not target or target == seat:
            return Result("rejected", "Choose another eligible living seat.")
        return Move(action, seat, target)

    def apply(self, move: Move) -> Result:
        """Apply a validated move while the room holds its state lock."""
        played_round = self.round
        if move.action == "mark_ready":
            self.ready.add(move.seat)
            if len(self.ready) < len(self.alive):
                return Result("applied", "You are ready. Waiting for the other players.")
            self.ready.clear()
            self.phase = "ballot"
            event = "Voting is open."
        elif move.action == "night_pick":
            self._night_choices[played_round] = move.target
            self.alive.remove(move.target)
            self.phase = "discussion"
            event = f"At dawn, {move.target} is out."
        else:
            self.votes[move.seat] = move.target
            if len(self.votes) < len(self.alive):
                return Result("applied", "Vote recorded.")
            self._closed_ballots[played_round] = self.votes.copy()
            tally = Counter(self.votes.values())
            leaders = [name for name in tally if tally[name] == max(tally.values())]
            if len(leaders) == 1:
                self.alive.remove(leaders[0])
                event = f"The town voted out {leaders[0]}."
            else:
                event = "The ballot tied. Everyone stays."
            self.votes.clear()
            self.phase = "night"
        if self.mafia not in self.alive:
            self.winner = "Town"
        elif len(self.alive) <= 2:
            self.winner = "Mafia"
        if self.winner:
            self.phase = "finished"
            event += f" {self.winner} wins."
        elif self.phase == "night":
            self.round += 1
            event += f" Night {self.round} has started."
        self._round_events.setdefault(played_round, []).append(event)
        return Result("applied", event, public_announcement=True)
