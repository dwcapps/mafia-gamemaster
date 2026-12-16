"""Transport-independent room for private, seat-scoped conversations."""

from dataclasses import dataclass
from secrets import token_urlsafe
from threading import Lock
from typing import Callable

from .agent import turn
from .game import Game, Move, Result


@dataclass(frozen=True)
class Pending:
    id: str
    stage: tuple[int, str]
    move: Move


class Room:
    """The server owns the game and issues one session token per joined seat."""

    def __init__(self, game: Game, model=None):
        self._game = game
        self._model = model
        self._sessions: dict[str, str] = {}
        self._pending: dict[str, Pending] = {}
        self._lock = Lock()

    @property
    def _stage(self) -> tuple[int, str]:
        return self._game.round, self._game.phase

    def join(self, seat: str) -> str:
        with self._lock:
            if seat not in self._game.seats or seat in self._sessions.values():
                raise ValueError("Choose an unclaimed seat in this room.")
            token = token_urlsafe(24)
            self._sessions[token] = seat
            return token

    def _seat(self, token: str) -> str:
        if token not in self._sessions:
            raise ValueError("This session does not have a seat in the room.")
        if len(self._sessions) != len(self._game.seats):
            raise ValueError("The room is waiting for all seats to join.")
        return self._sessions[token]

    def public_view(self) -> dict:
        with self._lock:
            return self._game.public_view()

    def private_view(self, token: str) -> dict:
        with self._lock:
            return self._private_view(self._seat(token))

    def _private_view(self, seat: str) -> dict:
        return {"seat": seat, "role": "Mafia" if seat == self._game.mafia else "Town",
                "prompt": self._game.prompt(seat)}

    def snapshot(self, token: str | None = None) -> dict:
        """Read public announcements and, for a player, that seat's private view."""
        with self._lock:
            return {
                "table": self._game.public_view(),
                "events": list(self._game.events),
                "progress": self._game.progress,
                "private": self._private_view(self._seat(token)) if token is not None else None,
            }

    def send(self, token: str, request: str, *, replay=None) -> tuple[dict, Result]:
        """Interpret a player message and, if needed, return a private confirmation."""
        with self._lock:
            seat = self._seat(token)
            stage = self._stage
            context = {"seat": seat, "table": self._game.public_view(),
                       "available_move": self._game.available_move(seat), "prompt": self._game.prompt(seat),
                       "progress": self._game.progress}

        def propose(action: str, target: str) -> Result:
            with self._lock:
                if self._stage != stage:
                    return Result("rejected", "The room moved on. Check the current phase.")
                move = self._game.validate(seat, action, target)
                if isinstance(move, Result):
                    return move
                if action == "mark_ready":
                    return self._game.apply(move)
                pending = Pending(token_urlsafe(18), stage, move)
                self._pending[seat] = pending
                return Result("pending", move.prompt(), pending.id)

        def read_game(query: Callable[[Game], Result]) -> Result:
            with self._lock:
                return query(self._game)

        return turn(context, request, propose, read_game, model=self._model, replay=replay)

    def confirm(self, token: str, confirmation_id: str, approved: bool) -> Result:
        with self._lock:
            seat = self._seat(token)
            pending = self._pending.get(seat)
            if pending is None or pending.id != confirmation_id:
                return Result("rejected", "No matching pending choice for your seat.")
            del self._pending[seat]
            if pending.stage != self._stage:
                return Result("rejected", "The room moved on. Check the current phase.")
            if not approved:
                return Result("cancelled", "Choice discarded.")
            move = self._game.validate(seat, pending.move.action, pending.move.target)
            return move if isinstance(move, Result) else self._game.apply(move)
