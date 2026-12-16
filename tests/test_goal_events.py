"""Tests der reinen Tor-Logik (goal_events): Torzeitpunkt, Fuß-Zone, letzter Kontakt.

Aufruf: venv/bin/python -m unittest tests/test_goal_events.py
"""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import goal_events as gev     # noqa: E402


def glyph(kind):
    """Grobe 8x6-Ziffern als bool-Masken."""
    g = np.zeros((8, 6), bool)
    if kind == "0":
        g[1:7, 1] = g[1:7, 4] = g[1, 1:5] = g[6, 1:5] = True
    elif kind == "1":
        g[1:7, 3] = True
        g[2, 2] = True
    elif kind == "2":
        g[1, 1:5] = g[1:4, 4:6] = g[3, 1:5] = g[3:7, 0:2] = g[6, 1:5] = True
    elif kind == "3":
        g[1, 1:5] = g[1:7, 4:6] = g[3, 2:5] = g[6, 1:5] = True
    elif kind == "half0":            # Einblend-Animation: halbe Ziffer
        g[1:4, 1] = g[1:4, 4] = g[1, 1:5] = True
    return g


def series(spec, fps=10.0, t0=0.0):
    """spec: Liste von (Ziffer oder None = unsichtbar, Anzahl Frames)."""
    out, k = [], 0
    for kind, n in spec:
        for _ in range(n):
            vis = kind is not None
            ink = glyph(kind) if vis else np.zeros((8, 6), bool)
            out.append(gev.DigitSample(t0 + k / fps, vis, ink))
            k += 1
    return out


class ScoreChangeTime(unittest.TestCase):
    def test_simple_change(self):
        s = series([("0", 30), ("1", 30)])
        self.assertAlmostEqual(gev.score_change_time(s), 3.0)

    def test_celebration_gap_after_change_is_skipped(self):
        s = series([("0", 20), ("1", 25), (None, 80), ("1", 15)])
        self.assertAlmostEqual(gev.score_change_time(s), 2.0)

    def test_fade_in_at_window_start_is_ignored(self):
        # Fenster beginnt mit dem Einblenden nach dem letzten Tor
        s = series([(None, 5), ("half0", 2), ("0", 40), ("1", 20)])
        self.assertAlmostEqual(gev.score_change_time(s), 4.7)

    def test_two_to_three_is_a_change(self):
        # 2 und 3 überlappen stark; die Schwelle muss sie trennen
        self.assertLess(gev.glyph_iou(glyph("2"), glyph("3")), gev.SAME_GLYPH_IOU)
        s = series([("2", 30), ("3", 30)])
        self.assertAlmostEqual(gev.score_change_time(s), 3.0)

    def test_no_stable_state_returns_none(self):
        s = series([("0", 3), (None, 20), ("1", 3)])
        self.assertIsNone(gev.score_change_time(s))

    def test_no_change_in_window_returns_none(self):
        # Jubel übersprungen: der Bug zeigt bis zur Tafel den alten Stand
        s = series([(None, 5), ("3", 60), (None, 40)])
        self.assertIsNone(gev.score_change_time(s))

    def test_fade_in_then_unchanged_returns_none(self):
        # 4:3 in 8f4eec34: Einblenden nach der 3:3-Tafel, dann bis zur 4:3-Tafel
        # nur die alte 3 (Jubel übersprungen) -> kein Wechsel
        s = series([(None, 5), ("half0", 3), ("3", 60), (None, 40)])
        self.assertIsNone(gev.score_change_time(s))

    def test_change_animation_between_stable_states(self):
        s = series([("0", 30), ("half0", 2), ("1", 30)])
        self.assertAlmostEqual(gev.score_change_time(s), 3.2)

    def test_board_fallback_subtracts_board_lag(self):
        self.assertAlmostEqual(gev.board_net_time(906.0), 906.0 - gev.BOARD_LAG)

    def test_net_time_subtracts_lag(self):
        self.assertAlmostEqual(gev.net_time(57.2), 55.0)


class TouchingColour(unittest.TestCase):
    def test_ball_at_feet(self):
        self.assertEqual(gev.touching_colour((742, 539), [("pink", 741.5, 461.0)]), "pink")

    def test_ball_above_marker_is_not_a_touch(self):
        self.assertIsNone(gev.touching_colour((742, 450), [("pink", 741.5, 461.0)]))

    def test_ball_too_far_sideways(self):
        self.assertIsNone(gev.touching_colour((800, 530), [("pink", 741.5, 461.0)]))

    def test_nearest_of_two_markers_wins(self):
        ms = [("pink", 740, 460), ("cyan", 760, 470)]
        self.assertEqual(gev.touching_colour((758, 541), ms), "cyan")


class LastTouch(unittest.TestCase):
    def test_last_own_colour_before_goal(self):
        touches = [(50.0, "cyan"), (52.0, "pink"), (53.3, "pink"), (54.0, "yellow")]
        self.assertEqual(gev.last_touch(touches, {"cyan", "pink"}, 55.0), "pink")

    def test_touches_in_flight_window_are_ignored(self):
        touches = [(53.3, "pink"), (54.9, "cyan")]
        self.assertEqual(gev.last_touch(touches, {"cyan", "pink"}, 55.0), "pink")

    def test_no_own_touch(self):
        self.assertIsNone(gev.last_touch([(54.0, "yellow")], {"cyan", "pink"}, 55.0))


if __name__ == "__main__":
    unittest.main()
