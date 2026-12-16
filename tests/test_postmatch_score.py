"""Tests für extract_postmatch: Torliste gegen Endstand und Prompt-Regel.

Anlass: Sonnet 5.5 zählte in fc27_2 den durchgestrichenen Ball bei 68'
(verschossener Elfmeter) als Tor: 4 Tore bei Endstand 2:1.

Aufruf: venv/bin/python -m unittest tests/test_postmatch_score.py
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
import extract_postmatch as pm  # noqa: E402


def goals(home, away):
    return [{"team": "home"}] * home + [{"team": "away"}] * away


class ScoreMismatch(unittest.TestCase):
    def test_matching_list_is_fine(self):
        self.assertIsNone(pm.score_mismatch(goals(2, 1), {"home": 2, "away": 1}))

    def test_extra_goal_is_reported(self):
        msg = pm.score_mismatch(goals(3, 1), {"home": 2, "away": 1})
        self.assertIn("home: 3 Tore", msg)
        self.assertNotIn("away", msg)

    def test_fewer_goals_are_allowed(self):
        # Die Liste kann mitten im Scrollen fehlen; der Endstand zählt.
        self.assertIsNone(pm.score_mismatch(goals(1, 0), {"home": 2, "away": 1}))

    def test_no_final_score(self):
        self.assertIsNone(pm.score_mismatch(goals(3, 0), None))


class Prompt(unittest.TestCase):
    def test_crossed_ball_is_not_a_goal(self):
        self.assertIn("crossed-out ball", pm.EVENTS_PROMPT)
        self.assertIn("MISSED PENALTY", pm.EVENTS_PROMPT)


if __name__ == "__main__":
    unittest.main()
