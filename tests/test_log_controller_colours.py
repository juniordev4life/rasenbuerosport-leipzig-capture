"""Tests für process_highlights.log_controller_colours (kein Video, keine API)."""
import contextlib
import io
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
os.environ.setdefault("PIPE_GAME_ID", "game-uuid")
os.environ.setdefault("PIPE_VIDEO", "recordings/none.mov")

import process_highlights as ph  # noqa: E402


def run(players):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        owners = ph.log_controller_colours(players)
    return owners, buf.getvalue()


class LogControllerColours(unittest.TestCase):
    def test_logs_colour_to_username(self):
        players = [{"player_id": "a", "username": "Jay", "controller_color": "pink"},
                   {"player_id": "b", "username": "Lena", "controller_color": "cyan"}]
        owners, out = run(players)
        self.assertEqual(owners, {"pink": "Jay", "cyan": "Lena"})
        self.assertIn("pink=Jay", out)
        self.assertIn("cyan=Lena", out)
        self.assertNotIn("ohne Farbe", out)

    def test_lists_players_without_colour(self):
        players = [{"player_id": "a", "username": "Jay", "controller_color": "pink"},
                   {"player_id": "b", "username": "Mo"}]
        _, out = run(players)
        self.assertIn("(ohne Farbe: Mo)", out)

    def test_falls_back_to_player_id_without_username(self):
        owners, _ = run([{"player_id": "a", "controller_color": "yellow"}])
        self.assertEqual(owners, {"yellow": "a"})

    def test_no_colours_logs_keine(self):
        owners, out = run([{"player_id": "a", "username": "Jay"}])
        self.assertEqual(owners, {})
        self.assertIn("keine", out)


if __name__ == "__main__":
    unittest.main()
