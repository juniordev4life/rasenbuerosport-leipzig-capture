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


LINEUP = [
    {"player_id": "a", "team": "home", "username": "Jay", "controller_color": "yellow"},
    {"player_id": "b", "team": "home", "username": "Tobi", "controller_color": "purple"},
    {"player_id": "c", "team": "away", "username": "Lena", "controller_color": "pink"},
    {"player_id": "d", "team": "away", "username": "Mo"},
]


def _vote(scorer, assist="none", auto=True, assist_auto=True):
    return {"scorer_color": scorer, "assist_color": assist, "auto": auto,
            "assist_auto": assist_auto, "confidence": 0.6, "reason": ""}


class LoadPlayers(unittest.TestCase):
    def _write(self, data):
        import json
        import tempfile
        f = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        json.dump(data, f)
        f.close()
        self.addCleanup(os.remove, f.name)
        return f.name

    def test_plain_list(self):
        self.assertEqual(ds.load_players(self._write(LINEUP)), LINEUP)

    def test_players_object(self):
        self.assertEqual(ds.load_players(self._write({"players": LINEUP})), LINEUP)

    def test_api_envelope(self):
        self.assertEqual(ds.load_players(self._write({"data": {"players": LINEUP}})), LINEUP)

    def test_no_players_is_empty(self):
        self.assertEqual(ds.load_players(self._write({"data": {}})), [])


class PersonSummary(unittest.TestCase):
    def test_counts_goals_per_person_and_open_goals(self):
        lines = []
        results = [
            {"score": "1:0", "side": "home", "result": _vote("yellow", "purple")},
            {"score": "2:0", "side": "home", "result": _vote("purple")},
            {"score": "2:1", "side": "away", "result": _vote("pink", auto=False)},
            {"score": "3:1", "side": "home", "result": _vote("yellow")},
        ]
        tally = ds.person_summary(results, LINEUP, out=lines.append)
        self.assertEqual(tally, {"Jay": 2, "Tobi": 1})
        text = "\n".join(lines)
        self.assertIn("1:0 |  yellow -> Jay, Vorlage Tobi", text)
        self.assertIn("2:1 |    pink -> offen", text)
        self.assertIn("offen: 1", text)
        self.assertIn("ohne Farbe in der Lobby: Mo", text)

    def test_old_answer_files_without_side_still_attribute(self):
        tally = ds.person_summary([{"score": "0:1", "result": _vote("pink")}], LINEUP,
                                  out=lambda _l: None)
        self.assertEqual(tally, {"Lena": 1})


class EvaluateWithoutColours(unittest.TestCase):
    def test_stops_before_any_vision_call(self):
        lineup = [{"player_id": "a", "team": "home"}, {"player_id": "b", "team": "away"}]
        with self.assertRaises(SystemExit):
            ds.evaluate("video.mov", "goals.json", "labels.json", None, players=lineup)


if __name__ == "__main__":
    unittest.main()


def _p(scorer, assist="none", conf=0.6):
    return {"scorer_color": scorer, "assist_color": assist, "confidence": conf,
            "shot_frame": 3, "reason": scorer}


class Vote(unittest.TestCase):
    def test_unanimous_is_auto(self):
        v = ds.vote([_p("pink", "cyan")] * 3, agree=0)
        self.assertEqual((v["scorer_color"], v["scorer_votes"], v["votes"]), ("pink", 3, 3))
        self.assertTrue(v["auto"])
        self.assertEqual(v["assist_color"], "cyan")

    def test_two_of_three_is_majority_but_not_auto(self):
        v = ds.vote([_p("pink"), _p("cyan"), _p("pink")], agree=0)
        self.assertEqual((v["scorer_color"], v["scorer_votes"]), ("pink", 2))
        self.assertFalse(v["auto"])
        self.assertTrue(ds.vote([_p("pink"), _p("cyan"), _p("pink")], agree=2)["auto"])

    def test_tie_becomes_unknown(self):
        v = ds.vote([_p("pink"), _p("cyan")], agree=0)
        self.assertEqual(v["scorer_color"], "unknown")
        self.assertFalse(v["auto"])

    def test_unanimous_unknown_is_not_auto(self):
        self.assertFalse(ds.vote([_p("unknown")] * 3, agree=0)["auto"])

    def test_assist_counts_only_votes_backing_the_scorer(self):
        v = ds.vote([_p("pink", "cyan"), _p("pink", "cyan"), _p("cyan", "pink")], agree=0)
        self.assertEqual((v["assist_color"], v["assist_votes"]), ("cyan", 2))

    def test_confidence_is_mean_of_backing_votes(self):
        v = ds.vote([_p("pink", conf=0.5), _p("pink", conf=0.7), _p("cyan", conf=0.9)], agree=0)
        self.assertAlmostEqual(v["confidence"], 0.6)
        self.assertEqual(len(v["answers"]), 3)

    def test_single_vote_behaves_like_one_call(self):
        v = ds.vote([_p("pink", conf=0.4)], agree=0)
        self.assertEqual(v["scorer_color"], "pink")
        self.assertTrue(v["auto"])


class ContentAndCost(unittest.TestCase):
    def test_cache_point_on_last_block_only(self):
        c = ds.build_content([b"a", b"b"], "prompt", cache=True)
        self.assertEqual([b["type"] for b in c], ["image", "image", "text"])
        self.assertEqual(c[-1]["cache_control"], {"type": "ephemeral"})
        self.assertNotIn("cache_control", c[0])
        self.assertNotIn("cache_control", ds.build_content([b"a"], "p")[-1])

    def test_cost(self):
        u = {"input": 1_000_000, "output": 100_000, "cache_write": 0, "cache_read": 1_000_000}
        self.assertAlmostEqual(ds.cost_usd(u, "claude-sonnet-5-5"), 2.0 + 1.0 + 0.10)
        self.assertIsNone(ds.cost_usd(u, "other-model"))


class ScoreResults(unittest.TestCase):
    def test_counts_majority_singles_assist_and_auto(self):
        res = [{"score": "0:1", "result": ds.vote([_p("pink", "cyan")] * 3, agree=0)},
               {"score": "1:1", "result": ds.vote([_p("cyan"), _p("pink"), _p("cyan")], agree=0)}]
        labels = [{"score": "0:1", "scorer_color": "pink", "assist_color": "cyan"},
                  {"score": "1:1", "scorer_color": "pink", "assist_color": "unknown"}]
        lines = []
        t = ds.score_results(res, labels, out=lines.append)
        self.assertEqual((t["correct"], t["total"]), (1, 2))
        self.assertEqual((t["single_ok"], t["single"]), (4, 6))
        self.assertEqual((t["a_correct"], t["a_total"]), (1, 1))
        self.assertEqual((t["auto_ok"], t["auto"]), (1, 1))
        self.assertTrue(any("einstimmig" in l for l in lines))


class Retry(unittest.TestCase):
    def test_transient_error_is_retried_then_succeeds(self):
        import anthropic
        calls = []

        def fn():
            calls.append(1)
            if len(calls) < 3:
                raise anthropic.APIConnectionError(request=None)
            return "ok"

        waits = []
        self.assertEqual(ds.call_with_retry(fn, attempts=3, waits=(1, 2), sleep=waits.append), "ok")
        self.assertEqual((len(calls), waits), (3, [1, 2]))

    def test_gives_up_after_last_attempt(self):
        import anthropic

        def fn():
            raise anthropic.APIConnectionError(request=None)

        with self.assertRaises(anthropic.APIConnectionError):
            ds.call_with_retry(fn, attempts=2, waits=(0,), sleep=lambda _: None)

    def test_other_errors_are_not_retried(self):
        calls = []

        def fn():
            calls.append(1)
            raise ValueError("bad")

        with self.assertRaises(ValueError):
            ds.call_with_retry(fn, sleep=lambda _: None)
        self.assertEqual(len(calls), 1)


class AssistRule(unittest.TestCase):
    def test_majority_colour_is_auto(self):
        v = ds.vote([_p("pink", "cyan"), _p("pink", "none"), _p("pink", "cyan")], agree=0)
        self.assertTrue(v["assist_auto"])

    def test_none_and_unknown_go_to_the_app(self):
        self.assertFalse(ds.vote([_p("pink", "none")] * 3, agree=0)["assist_auto"])
        self.assertFalse(ds.vote([_p("pink", "unknown")] * 3, agree=0)["assist_auto"])

    def test_no_assist_auto_without_scorer_auto(self):
        v = ds.vote([_p("pink", "cyan"), _p("pink", "cyan"), _p("cyan", "pink")], agree=0)
        self.assertFalse(v["auto"])
        self.assertFalse(v["assist_auto"])

    def test_plurality_without_majority_is_not_auto(self):
        preds = [_p("pink", "cyan"), _p("pink", "cyan"), _p("pink", "none"),
                 _p("pink", "unknown"), _p("pink", "none")]
        v = ds.vote(preds, agree=0)
        self.assertEqual(v["assist_color"], "unknown")  # Gleichstand 2:2
        self.assertFalse(v["assist_auto"])
