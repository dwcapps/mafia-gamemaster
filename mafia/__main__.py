import argparse

from dotenv import load_dotenv
from langsmith import tracing_context

from .agent import fixture_call, gemini
from .game import Game
from .meeting import launch
from .room import Room
from .scenario import DEMO_SEATS, DEMO_TURNS


def demo():
    game = Game(DEMO_SEATS, "Ada")
    room = Room(game)
    sessions = {seat: room.join(seat) for seat in game.seats}
    print("Scripted room demo | synthetic players, tool calls and confirmations")
    for seat in ("Ada", "Bea"):
        view = room.private_view(sessions[seat])
        print(f"[Private to {seat}] You are {view['role']}. {view['prompt']}")
    for seat, request, name, args, approved in DEMO_TURNS:
        token = sessions[seat]
        before = room.public_view()
        print(f"\n{seat} to gamemaster: {request}")
        _, result = room.send(token, request, replay=fixture_call(name, args))
        if result.confirmation_id:
            print(f"[Private to {seat}] {result.message} {'yes' if approved else 'no'}")
            result = room.confirm(token, result.confirmation_id, approved)
        display_result(room, before, seat, result)
    return 0 if room.public_view()["winner"] == "Town" else 1


def display_result(room, before, seat, result):
    after = room.public_view()
    if (before["round"], before["phase"]) != (after["round"], after["phase"]):
        event = after["recent_events"][-1]
        print(f"[Room] {event}")
        if result.message == event:
            return
    print(f"[Private to {seat}] {result.message}")


def play(seats):
    game = Game.deal(seats)
    room = Room(game, gemini())
    sessions = {seat: room.join(seat) for seat in game.seats}
    seat = seats[0]
    print("Room simulator | /as NAME switches between simulated player devices. /quit exits.")
    print("This terminal shows the selected player's private view. Use it to simulate the room.")
    while not room.public_view()["winner"]:
        token = sessions[seat]
        before = room.public_view()
        view = room.private_view(token)
        print(f"\nRound {before['round']} | {before['phase']} | In play: {', '.join(before['alive'])}")
        print(f"[Private to {seat}] You are {view['role']}. {view['prompt']}")
        request = input(f"{seat} > ").strip()
        if request == "/quit":
            return 0
        if request.startswith("/as "):
            next_seat = request[4:].strip()
            if next_seat in sessions:
                seat = next_seat
            else:
                print(f"Choose a seat from {', '.join(sessions)}.")
            continue
        if not request:
            continue

        try:
            _, result = room.send(token, request)
        except Exception as exc:
            print(f"Turn unavailable ({type(exc).__name__}). Try again or /quit.")
            continue
        if result.confirmation_id:
            approved = input(f"[Private to {seat}] {result.message} [yes/no] ").strip().lower() == "yes"
            result = room.confirm(token, result.confirmation_id, approved)
        display_result(room, before, seat, result)
    return 0


def main():
    load_dotenv()
    parser = argparse.ArgumentParser(description="Mafia gamemaster with private player sessions")
    modes = parser.add_subparsers(dest="mode", required=True)
    modes.add_parser("demo", help="play a fixed example with synthetic tool calls")
    live = modes.add_parser("play", help="simulate a room with live Gemini requests")
    live.add_argument("seats", nargs="+", help="4 to 8 distinct seat aliases")
    meeting = modes.add_parser("meeting", help="open a local admin monitor and separate player windows")
    meeting.add_argument("seats", nargs="*", help="seat aliases, defaulting to Ada Bea Cy Dee Eli")
    meeting.add_argument("--mafia", metavar="SEAT", help="fix the Mafia seat for a rehearsal")
    meeting.add_argument("--scripted", action="store_true", help="use fixed demo phrases without a Gemini key")
    args = parser.parse_args()
    try:
        with tracing_context(enabled=False):
            if args.mode == "demo":
                return demo()
            if args.mode == "play":
                return play(args.seats)
            launch(args.seats, args.mafia, args.scripted)
            return 0
    except (KeyboardInterrupt, EOFError):
        print("\nGame closed.")
        return 0
    except (OSError, ValueError) as exc:
        parser.exit(2, f"{exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
