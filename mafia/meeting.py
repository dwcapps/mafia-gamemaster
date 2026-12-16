"""Connect the room to separate terminals over a loopback-only HTTP listener."""

import json
import os
import subprocess
import sys
from dataclasses import asdict
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from queue import Empty, SimpleQueue
from secrets import token_urlsafe
from threading import Event, Lock, Thread
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

from langsmith import tracing_context

from .agent import gemini
from .game import Game, Result
from .room import Room
from .scenario import DEMO_SEATS, scripted_reply


LOOPBACK = "127.0.0.1"
SCREEN_TOKEN = "MAFIA_SCREEN_TOKEN"


class MeetingServer(ThreadingHTTPServer):
    request_queue_size = 16

    def __init__(self, game: Game, model=None, *, scripted=False):
        self.room = Room(game, model)
        self.players = {self.room.join(seat): seat for seat in game.seats}
        self.monitor_token = token_urlsafe(24)
        self.scripted = scripted
        self._arrived: set[str] = set()
        self._arrival_lock = Lock()
        super().__init__((LOOPBACK, 0), MeetingHandler)

    def view(self, token: str) -> dict:
        with self._arrival_lock:
            if token in self.players:
                self._arrived.add(token)
            waiting = [seat for key, seat in self.players.items() if key not in self._arrived]
        if waiting:
            return {"waiting": waiting, "scripted": self.scripted}
        snapshot = self.room.snapshot(None if token == self.monitor_token else token)
        snapshot["events"].insert(0, "Night 1 has started.")
        return {**snapshot, "waiting": [], "scripted": self.scripted}

    def player_message(self, token: str, text: str) -> Result:
        replay = scripted_reply(self.players[token], text) if self.scripted else None
        if self.scripted and replay is None:
            return Result("rejected", "Scripted demo. Use the cue for this seat in the meeting guide.")
        with tracing_context(enabled=False):
            _, result = self.room.send(token, text, replay=replay)
        return result


class MeetingHandler(BaseHTTPRequestHandler):
    server: MeetingServer

    def log_message(self, *_):
        pass

    def _reply(self, payload: dict, status: HTTPStatus = HTTPStatus.OK):
        body = json.dumps(payload).encode("utf-8")
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _authenticate(self) -> str | None:
        token = self.headers.get("Authorization", "").removeprefix("Bearer ")
        if token == self.server.monitor_token or token in self.server.players:
            return token
        self._reply({"error": "This terminal has no session."}, HTTPStatus.UNAUTHORIZED)
        return None

    def do_GET(self):
        token = self._authenticate()
        if token is None:
            return
        if self.path != "/view":
            self._reply({"error": "Unknown room request."}, HTTPStatus.NOT_FOUND)
            return
        self._reply(self.server.view(token))

    def do_POST(self):
        token = self._authenticate()
        if token is None:
            return
        if token == self.server.monitor_token:
            self._reply({"error": "The admin monitor is read-only."}, HTTPStatus.FORBIDDEN)
            return
        if self.path != "/turn":
            self._reply({"error": "Unknown room request."}, HTTPStatus.NOT_FOUND)
            return
        if self.server.view(token)["waiting"]:
            self._reply({"error": "Wait for the remaining seats to connect."}, HTTPStatus.CONFLICT)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            data = json.loads(self.rfile.read(length)) if 0 < length <= 8192 else None
            if not isinstance(data, dict):
                raise ValueError
            text = data.get("text")
            confirmation_id = data.get("confirmation_id")
            approved = data.get("approved")
            if isinstance(text, str) and 0 < len(text.strip()) <= 1000:
                result = self.server.player_message(token, text.strip())
            elif isinstance(confirmation_id, str) and isinstance(approved, bool):
                result = self.server.room.confirm(token, confirmation_id, approved)
            else:
                raise ValueError
        except (ValueError, UnicodeError):
            self._reply({"error": "Send a message of up to 1,000 characters or answer the confirmation."},
                        HTTPStatus.BAD_REQUEST)
            return
        except Exception as exc:
            self._reply({"error": f"Turn unavailable ({type(exc).__name__}). You can try again."},
                        HTTPStatus.SERVICE_UNAVAILABLE)
            return
        self._reply(asdict(result))


def request(port: int, token: str, payload: dict | None = None) -> dict:
    path = "/view" if payload is None else "/turn"
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    with build_opener(ProxyHandler({})).open(Request(f"http://{LOOPBACK}:{port}{path}", data, headers),
                                            timeout=75 if payload is not None else 4) as response:
        return json.load(response)


def player_input(port: int, token: str, replies: SimpleQueue, done: Event):
    pending = None
    while not done.is_set():
        try:
            text = input().strip()
        except (EOFError, KeyboardInterrupt):
            done.set()
            return
        if text == "/quit":
            done.set()
            return
        if not text:
            continue
        if pending and text.casefold() not in ("yes", "no"):
            replies.put("Reply yes or no to your pending choice.")
            continue
        payload = ({"confirmation_id": pending, "approved": text.casefold() == "yes"} if pending
                   else {"text": text})
        try:
            reply = request(port, token, payload)
        except HTTPError as exc:
            replies.put(json.load(exc)["error"])
            continue
        except (URLError, OSError):
            replies.put("Could not send to the room. Check the server window.")
            continue
        pending = reply["confirmation_id"]
        suffix = " [yes/no]" if pending else ""
        if not reply["public_announcement"]:
            replies.put(reply["message"] + suffix)


def run_screen(port: int, label: str, *, monitor: bool = False):
    token = os.environ.pop(SCREEN_TOKEN)
    if os.name == "nt":
        import ctypes
        ctypes.windll.kernel32.SetConsoleTitleW(f"Mafia | {label}")
    print(f"Mafia | {label}", flush=True)
    replies = SimpleQueue()
    done = Event()
    last = {}
    while not done.is_set():
        try:
            view = request(port, token)
        except (URLError, OSError):
            print("[Room] Connection closed.", flush=True)
            return
        if view["waiting"]:
            if view["waiting"] != last.get("waiting"):
                print(f"[Room] Waiting for {', '.join(view['waiting'])}.", flush=True)
        else:
            if "table" not in last:
                mode = "scripted tool calls" if view["scripted"] else "live Gemini"
                print(f"[Room] Connected | {mode}", flush=True)
            for event in view["events"][len(last.get("events", [])):]:
                print(f"[Room] {event}", flush=True)
            if "table" not in last and not monitor:
                role = view["private"]["role"]
                print(f"[Private] You are {role}. Type a message or /quit, then press Enter.", flush=True)
                Thread(target=player_input, args=(port, token, replies, done), daemon=True).start()
            if monitor and (view["table"], view["progress"]) != (last.get("table"), last.get("progress")):
                table, progress = view["table"], view["progress"]
                print(f"[State] Round {table['round']} | {table['phase']} | In play {', '.join(table['alive'])}"
                      f" | Ready {progress['ready']} | Votes {progress['votes']}", flush=True)
            if not monitor and view["private"] != last.get("private"):
                print(f"[Private] {view['private']['prompt']}", flush=True)
        last = view
        while True:
            try:
                message = replies.get_nowait()
            except Empty:
                break
            print(f"[Private] {message}", flush=True)
        done.wait(0.25)


def launch(seats: list[str], mafia: str | None, scripted: bool):
    if os.name != "nt":
        raise ValueError("The meeting launcher opens separate Windows console windows.")
    seats = seats or list(DEMO_SEATS)
    if scripted and (tuple(seats) != DEMO_SEATS or mafia not in (None, "Ada")):
        raise ValueError("The scripted meeting uses Ada, Bea, Cy, Dee and Eli, with Ada as Mafia.")
    game = (Game(tuple(seats), mafia or "Ada") if mafia or scripted else Game.deal(seats))
    children = []
    with MeetingServer(game, None if scripted else gemini(), scripted=scripted) as server:
        port = server.server_address[1]
        mode = "scripted tool calls" if scripted else "live Gemini"
        print(f"Meeting room on {LOOPBACK}:{port} | {mode}. Press Ctrl+C here to close the room.", flush=True)
        screens = [(server.monitor_token, "Admin monitor", "monitor")]
        screens.extend((token, seat, "player") for token, seat in server.players.items())
        try:
            for token, label, kind in screens:
                env = {key: value for key, value in os.environ.items()
                       if key not in {"GOOGLE_API_KEY", "GEMINI_API_KEY", "LANGSMITH_API_KEY"}}
                env[SCREEN_TOKEN] = token
                children.append(subprocess.Popen(
                    [sys.executable, "-m", "mafia.meeting", str(port), label, kind],
                    creationflags=subprocess.CREATE_NEW_CONSOLE, env=env,
                ))
            server.serve_forever()
        finally:
            for child in children:
                if child.poll() is None:
                    child.terminate()
            for child in children:
                child.wait()


if __name__ == "__main__":
    run_screen(int(sys.argv[1]), sys.argv[2], monitor=sys.argv[3] == "monitor")
