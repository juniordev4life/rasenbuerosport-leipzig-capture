"""Tests der reinen Marker-Logik (marker_events): Spur je Farbe, Wechsel-Events.

Aufruf: venv/bin/python -m unittest tests/test_marker_events.py
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import marker_events as mev     # noqa: E402

FPS = 10.0


def frames(track, colour="yellow", extra=None):
    """track: Liste von (x, y) oder None je Frame."""
    out = []
    for i, xy in enumerate(track):
        ms = [] if xy is None else [mev.Marker(colour, *xy)]
        if extra and i in extra:
            ms += extra[i]
        out.append(mev.MarkerFrame(i / FPS, ms))
    return out


class TestSwitches(unittest.TestCase):
    def test_small_moves_are_no_switch(self):
        f = frames([(500 + 4 * i, 400) for i in range(30)])
        self.assertEqual(mev.switch_events(f), [])

    def test_jump_to_other_player_is_a_switch(self):
        f = frames([(500, 400)] * 10 + [(900, 450)] * 10)
        ev = mev.switch_events(f)
        self.assertEqual(len(ev), 1)
        self.assertEqual(ev[0].colour, "yellow")
        self.assertAlmostEqual(ev[0].t, 1.0)
        self.assertEqual(ev[0].to_xy, (900, 450))
        self.assertGreater(ev[0].distance, mev.JUMP_MIN)

    def test_single_frame_outlier_is_ignored(self):
        track = [(500, 400)] * 10 + [(1200, 300)] + [(500, 400)] * 10
        self.assertEqual(mev.switch_events(frames(track)), [])

    def test_switch_needs_min_stable_frames(self):
        track = [(500, 400)] * 10 + [(900, 450)] * (mev.MIN_STABLE - 1) + [(500, 400)] * 5
        self.assertEqual(mev.switch_events(frames(track)), [])

    def test_long_gap_resets_without_switch(self):
        gap = int(mev.MAX_GAP * FPS) + 3
        track = [(500, 400)] * 10 + [None] * gap + [(900, 450)] * 10
        self.assertEqual(mev.switch_events(frames(track)), [])

    def test_short_gap_then_jump_is_a_switch(self):
        track = [(500, 400)] * 10 + [None] * 3 + [(900, 450)] * 10
        self.assertEqual(len(mev.switch_events(frames(track))), 1)

    def test_colours_are_independent(self):
        f = frames([(500, 400)] * 20,
                   extra={i: [mev.Marker("pink", 100 if i < 10 else 700, 300)] for i in range(20)})
        ev = mev.switch_events(f)
        self.assertEqual([e.colour for e in ev], ["pink"])

    def test_duplicate_detection_picks_nearest_to_track(self):
        # zweiter "gelber" Fehltreffer weit weg darf die Spur nicht umlenken
        f = frames([(500 + i, 400) for i in range(20)],
                   extra={i: [mev.Marker("yellow", 1500, 200)] for i in range(5, 20)})
        self.assertEqual(mev.switch_events(f), [])


class TestSummary(unittest.TestCase):
    def test_presence_and_switch_counts(self):
        f = frames([(500, 400)] * 10 + [(900, 450)] * 10 + [None] * 5)
        s = mev.summarise(f, mev.switch_events(f))
        self.assertEqual(s["frames"], 25)
        self.assertEqual(s["frames_with_marker"], 20)
        self.assertEqual(s["presence_in_active"], {"yellow": 1.0})
        self.assertEqual(s["switches"], {"yellow": 1})


if __name__ == "__main__":
    unittest.main()
