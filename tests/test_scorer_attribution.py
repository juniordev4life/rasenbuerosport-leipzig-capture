"""Tests für scorer_attribution und process_highlights.attribute_scorers
(kein Video, keine API: Bug-Wechsel und Vision-Abstimmung sind Fakes).

Aufruf: venv/bin/python -m unittest tests/test_scorer_attribution.py
"""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
os.environ.setdefault("PIPE_GAME_ID", "game-uuid")
os.environ.setdefault("PIPE_VIDEO", "recordings/none.mov")

import process_highlights as ph  # noqa: E402
import scorer_attribution as sa  # noqa: E402

PLAYERS = [
    {"player_id": "h1", "team": "home", "username": "Anna", "controller_color": "yellow"},
    {"player_id": "h2", "team": "home", "username": "Ben", "controller_color": "purple"},
    {"player_id": "a1", "team": "away", "username": "Cem", "controller_color": "cyan"},
    {"player_id": "a2", "team": "away", "username": "Dana", "controller_color": "pink"},
]


def goal(h, a, team, second, moment=None):
    return {"home": h, "away": a, "team": team, "minute": None, "event_type": "goal",
            "videoSecond": second, "diff": None, "goalMoment": moment}


def pred(scorer, assist="none", auto=True, assist_auto=None):
    return {"scorer_color": scorer, "assist_color": assist, "auto": auto,
            "assist_auto": (auto and assist not in ("none", "unknown")) if assist_auto is None else assist_auto,
            "scorer_votes": 3, "votes": 3}


def load(path):
    with open(path) as f:
        return json.load(f)


def quiet(fn, *args, **kw):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*args, **kw)


class VisionEnabled(unittest.TestCase):
    def test_needs_key(self):
        self.assertFalse(sa.vision_enabled({}))
        self.assertTrue(sa.vision_enabled({"ANTHROPIC_API_KEY": "k"}))

    def test_switch_off(self):
        self.assertFalse(sa.vision_enabled({"ANTHROPIC_API_KEY": "k", "SCORER_VISION": "0"}))


class NeedsAttribution(unittest.TestCase):
    def test_two_colours_on_side(self):
        self.assertTrue(sa.needs_attribution(goal(1, 0, "home", 80, 60), PLAYERS))

    def test_scorer_already_known(self):
        self.assertFalse(sa.needs_attribution({**goal(1, 0, "home", 80), "scored_by": "h1"}, PLAYERS))

    def test_placeholder_without_goal_moment_field(self):
        entry = goal(1, 0, "home", 80)
        del entry["goalMoment"]
        self.assertFalse(sa.needs_attribution(entry, PLAYERS))

    def test_one_colour_on_side(self):
        players = [p for p in PLAYERS if p["player_id"] != "h2"]
        self.assertFalse(sa.needs_attribution(goal(1, 0, "home", 80), players))


class NetTime(unittest.TestCase):
    def test_bug_change_wins(self):
        calls = []

        def bug(t0, t1, side):
            calls.append((t0, t1, side))
            return 57.2
        self.assertEqual(sa.net_time(goal(0, 1, "away", 82, 64), 0.0, "cross_nation", bug), (55.0, "bug"))
        self.assertEqual(calls, [(22.0, 82.0, "away")])

    def test_window_starts_after_previous_board(self):
        calls = []
        sa.net_time(goal(1, 1, "home", 117), 82.0, "cross_nation", lambda *a: calls.append(a))
        self.assertEqual(calls[0][:2], (83.0, 117.0))

    def test_board_fallback_when_bug_did_not_change(self):
        self.assertEqual(sa.net_time(goal(4, 3, "home", 921, 906), 880.0, "cross_nation",
                                     lambda *a: None), (904.0, "board"))

    def test_no_time_without_bug_or_moment(self):
        self.assertEqual(sa.net_time(goal(1, 0, "home", 80), 0.0, "cross_nation", lambda *a: None),
                         (None, None))

    def test_other_skins_are_not_guessed(self):
        self.assertEqual(sa.net_time(goal(1, 0, "home", 80, 60), 0.0, "premier", lambda *a: 70.0),
                         (None, None))


class AttributeTimeline(unittest.TestCase):
    def run_it(self, timeline, answers, players=PLAYERS, skin="cross_nation"):
        seen = []

        def predict(entry, colours):
            seen.append((entry["score"], entry["netTime"], sorted(colours)))
            answer = answers[entry["score"]]
            if isinstance(answer, Exception):
                raise answer
            return answer
        out, report = quiet(sa.attribute_timeline, timeline, players, skin,
                            lambda t0, t1, side: t1 - 20, predict)
        return out, report, seen

    def test_scorer_and_assist_become_player_ids(self):
        out, _, seen = self.run_it([goal(1, 0, "home", 100, 85)], {"1:0": pred("purple", "yellow")})
        self.assertEqual(out[0]["scored_by"], "h2")
        self.assertEqual(out[0]["scored_by_name"], "Ben")
        self.assertEqual(out[0]["assist_by"], "h1")
        self.assertEqual(out[0]["assist_by_name"], "Anna")
        self.assertEqual(seen, [("1:0", 77.8, ["purple", "yellow"])])

    def test_only_the_scoring_sides_colours_are_offered(self):
        _, _, seen = self.run_it([goal(0, 1, "away", 100, 85)], {"0:1": pred("pink")})
        self.assertEqual(seen[0][2], ["cyan", "pink"])

    def test_split_vote_leaves_scorer_open(self):
        out, report, _ = self.run_it([goal(1, 0, "home", 100)], {"1:0": pred("yellow", auto=False)})
        self.assertNotIn("scored_by", out[0])
        self.assertNotIn("assist_by", out[0])
        self.assertEqual(report[0]["result"]["scorer_color"], "yellow")

    def test_assist_without_majority_stays_open(self):
        out, _, _ = self.run_it([goal(1, 0, "home", 100)], {"1:0": pred("yellow", "purple", assist_auto=False)})
        self.assertEqual(out[0]["scored_by"], "h1")
        self.assertNotIn("assist_by", out[0])

    def test_failed_call_keeps_goal_and_continues(self):
        out, report, _ = self.run_it([goal(1, 0, "home", 100), goal(1, 1, "away", 200)],
                                     {"1:0": RuntimeError("overloaded"), "1:1": pred("cyan")})
        self.assertEqual(len(out), 2)
        self.assertNotIn("scored_by", out[0])
        self.assertIn("overloaded", report[0]["error"])
        self.assertEqual(out[1]["scored_by"], "a1")

    def test_lone_player_side_is_not_sent(self):
        # 2v1: Gast hat nur einen Menschen, build_hud_timeline setzt ihn schon.
        players = [p for p in PLAYERS if p["player_id"] != "a2"]
        lone = {**goal(0, 1, "away", 100), "scored_by": "a1"}
        del lone["goalMoment"]
        out, _, seen = self.run_it([lone, goal(1, 1, "home", 200)], {"1:1": pred("yellow")}, players)
        self.assertEqual([s[0] for s in seen], ["1:1"])
        self.assertEqual(out[0]["scored_by"], "a1")
        self.assertEqual(out[1]["scored_by"], "h1")

    def test_timeline_input_is_not_mutated(self):
        timeline = [goal(1, 0, "home", 100)]
        self.run_it(timeline, {"1:0": pred("yellow")})
        self.assertNotIn("scored_by", timeline[0])

    def test_skin_without_bug_sends_nothing(self):
        out, report, seen = self.run_it([goal(1, 0, "home", 100, 85)], {}, skin="bundesliga")
        self.assertEqual(seen, [])
        self.assertIsNone(report[0]["netTime"])
        self.assertNotIn("scored_by", out[0])


class AttributeScorers(unittest.TestCase):
    def test_without_key_returns_timeline_unchanged(self):
        timeline = [goal(1, 0, "home", 100)]
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "app.json")
            out = quiet(ph.attribute_scorers, timeline, PLAYERS, "cross_nation", "game_x", path, env={})
            self.assertIs(out, timeline)
            self.assertFalse(os.path.exists(path))

    def test_writes_app_timeline_and_report(self):
        timeline = [goal(1, 0, "home", 100)]
        orig = (ph.video_bug_change, ph.video_predict)
        ph.video_bug_change = lambda video: (lambda t0, t1, side: 90.0)
        ph.video_predict = lambda video: (lambda entry, colours: pred("yellow", "purple"))
        cwd = os.getcwd()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                os.chdir(tmp)
                out = quiet(ph.attribute_scorers, timeline, PLAYERS, "cross_nation", "game_x",
                            "app_game_x.json", env={"ANTHROPIC_API_KEY": "k"})
                self.assertEqual(out[0]["scored_by"], "h1")
                self.assertEqual(load("app_game_x.json")[0]["assist_by"], "h2")
                self.assertEqual(load("scorers_game_x.json")[0]["netTime"], 87.8)
        finally:
            os.chdir(cwd)
            ph.video_bug_change, ph.video_predict = orig


if __name__ == "__main__":
    unittest.main()
