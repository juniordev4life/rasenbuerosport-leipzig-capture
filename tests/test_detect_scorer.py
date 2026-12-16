"""Tests für die reine Logik von detect_scorer (ohne API-Aufruf, ohne Video)."""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
import detect_scorer as ds  # noqa: E402

HOME = {"yellow", "purple"}


class FrameTimes(unittest.TestCase):
    def test_dense_window_ends_tail_before_net(self):
        t = ds.frame_times(100.0, early=0)
        self.assertEqual(len(t), ds.FRAME_COUNT)
        self.assertAlmostEqual(t[0], 100.0 - ds.LEAD)
        self.assertAlmostEqual(t[-1], 100.0 - ds.TAIL)

    def test_evenly_spaced(self):
        t = ds.frame_times(50.0, count=5, lead=2.0, tail=0.0, early=0)
        self.assertEqual(t, [48.0, 48.5, 49.0, 49.5, 50.0])

    def test_single_frame(self):
        self.assertEqual(ds.frame_times(10.0, count=1, early=0), [round(10.0 - ds.TAIL, 2)])

    def test_early_frames_reach_back_for_the_assist(self):
        t = ds.frame_times(100.0)
        self.assertEqual(len(t), ds.EARLY_FRAMES + ds.FRAME_COUNT)
        self.assertAlmostEqual(t[0], 100.0 - ds.EARLY_LEAD)
        early, dense = t[:ds.EARLY_FRAMES], t[ds.EARLY_FRAMES:]
        self.assertAlmostEqual(dense[0] - early[-1], ds.EARLY_GAP)
        self.assertEqual(t, sorted(t))
        self.assertAlmostEqual(t[-1], 100.0 - ds.TAIL)

    def test_prompt_mentions_uneven_spacing(self):
        p = ds.build_prompt(ds.frame_times(100.0), HOME, "home")
        self.assertIn("early frames are about", p)
        self.assertNotIn("early frames", ds.build_prompt([1.0, 1.5, 2.0], HOME, "home"))


class Prompt(unittest.TestCase):
    def test_names_team_and_other_colours(self):
        p = ds.build_prompt(ds.frame_times(100.0), HOME, "home")
        self.assertIn("humans are: purple, yellow", p)
        self.assertIn("other team's humans are: cyan, pink", p)
        self.assertIn("home team", p)

    def test_relative_times_end_at_zero(self):
        p = ds.build_prompt([10.0, 10.5, 11.0], HOME, "away")
        self.assertIn("#0 t=-1.00s", p)
        self.assertIn("#2 t=+0.00s", p)
        self.assertIn("away team", p)


class Schema(unittest.TestCase):
    def test_enums_limited_to_team(self):
        s = ds.output_schema(HOME)
        self.assertEqual(set(s["properties"]["scorer_color"]["enum"]), HOME | {"unknown"})
        self.assertEqual(set(s["properties"]["assist_color"]["enum"]), HOME | {"none", "unknown"})
        self.assertFalse(s["additionalProperties"])
        self.assertEqual(set(s["required"]), set(s["properties"]))


class ParseResult(unittest.TestCase):
    def test_valid_answer_passes(self):
        r = ds.parse_result({"scorer_color": "yellow", "assist_color": "purple",
                             "confidence": 0.9, "shot_frame": 6, "reason": "x"}, HOME)
        self.assertEqual((r["scorer_color"], r["assist_color"], r["shot_frame"]),
                         ("yellow", "purple", 6))
        self.assertAlmostEqual(r["confidence"], 0.9)

    def test_opponent_colour_becomes_unknown_and_low_confidence(self):
        r = ds.parse_result({"scorer_color": "cyan", "confidence": 0.95}, HOME)
        self.assertEqual(r["scorer_color"], "unknown")
        self.assertLessEqual(r["confidence"], 0.5)

    def test_assist_equal_scorer_becomes_none(self):
        r = ds.parse_result({"scorer_color": "purple", "assist_color": "purple",
                             "confidence": 0.8}, HOME)
        self.assertEqual(r["assist_color"], "none")

    def test_bad_confidence_and_empty_answer(self):
        r = ds.parse_result({"scorer_color": "yellow", "confidence": "hoch"}, HOME)
        self.assertEqual(r["confidence"], 0.0)
        r = ds.parse_result({}, HOME)  # z.B. nach einer Ablehnung
        self.assertEqual((r["scorer_color"], r["assist_color"], r["shot_frame"]),
                         ("unknown", "unknown", -1))

    def test_confidence_clamped(self):
        self.assertEqual(ds.parse_result({"scorer_color": "yellow", "confidence": 3}, HOME)
                         ["confidence"], 1.0)


class Annotate(unittest.TestCase):
    def test_draws_only_known_colours(self):
        img = np.zeros((200, 300, 3), np.uint8)
        ds.annotate(img, [("green", 50, 100)])
        self.assertEqual(img.sum(), 0)
        ds.annotate(img, [("cyan", 50, 100)])
        self.assertGreater(img.sum(), 0)


class Helpers(unittest.TestCase):
    def test_score_key_and_owner(self):
        self.assertEqual(ds._key("2:1"), (2, 1))
        self.assertEqual(ds._key(" 10 : 0"), (10, 0))
        self.assertIsNone(ds._key("x"))
        self.assertEqual(ds._owner("yellow=home,cyan=away"), {"yellow": "home", "cyan": "away"})


if __name__ == "__main__":
    unittest.main()
