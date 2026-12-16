import unittest
from threading import Thread
from urllib.error import HTTPError

from mafia.game import Game
from mafia.meeting import MeetingServer, request
from mafia.scenario import DEMO_SEATS, DEMO_TURNS


class MeetingTests(unittest.TestCase):
    def test_shared_room_routes_public_and_private_messages(self):
        server = MeetingServer(Game(DEMO_SEATS, "Ada"), scripted=True)
        self.addCleanup(server.server_close)
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(worker.join)
        self.addCleanup(server.shutdown)
        port = server.server_address[1]
        monitor = server.monitor_token
        players = {seat: token for token, seat in server.players.items()}
        self.assertEqual(request(port, monitor)["waiting"], list(DEMO_SEATS))
        with self.assertRaises(HTTPError) as invalid_session:
            request(port, "Ada")
        self.assertEqual(invalid_session.exception.code, 401)
        with self.assertRaises(HTTPError) as forbidden:
            request(port, monitor, {"text": "I choose Eli."})
        self.assertEqual(forbidden.exception.code, 403)

        for token in players.values():
            request(port, token)
        self.assertEqual(request(port, players["Ada"])["private"]["role"], "Mafia")
        self.assertEqual(request(port, players["Bea"])["private"]["role"], "Town")
        self.assertIsNone(request(port, monitor)["private"])
        self.assertEqual(request(port, monitor)["events"], ["Night 1 has started."])

        for seat, text, _, _, approved in DEMO_TURNS:
            reply = request(port, players[seat], {"text": text})
            if text == "Remind me who I used my night action on?":
                expected = ("On Night 1, you chose Eli." if seat == "Ada"
                            else "Private night choices are available only to the Mafia seat.")
                self.assertEqual(reply["message"], expected)
                self.assertFalse(reply["public_announcement"])
            if text == "How many votes are in?":
                self.assertIn("1 of 4 ballots are in.", reply["message"])
            if text == "Who has voted for Ada so far?":
                self.assertIn("no published votes", reply["message"])
                self.assertNotIn("Dee voted", reply["message"])
            if text == "Who voted for Ada?":
                self.assertEqual(reply["message"], "Round 1 ballot. Bea voted for Ada. Cy voted for Ada. Dee voted for Ada.")
            if text == "Give me a recap of the round.":
                self.assertIn("Town wins. Final tally was Ada 3, Cy 1.", reply["message"])
            if reply["confirmation_id"]:
                choice = {"confirmation_id": reply["confirmation_id"], "approved": approved}
                if text == "I choose Eli.":
                    self.assertNotIn("confirmation_id", request(port, players["Bea"])["private"])
                    self.assertNotIn("Eli is out", str(request(port, monitor)["events"]))
                    self.assertEqual(request(port, players["Bea"], choice)["status"], "rejected")
                request(port, players[seat], choice)

        shared = request(port, monitor)
        self.assertEqual(shared["table"]["winner"], "Town")
        self.assertEqual(shared["events"], [
            "Night 1 has started.", "At dawn, Eli is out.", "Voting is open.",
            "The town voted out Ada. Town wins.",
        ])
        for token in players.values():
            self.assertEqual(request(port, token)["events"], shared["events"])


if __name__ == "__main__":
    unittest.main()
