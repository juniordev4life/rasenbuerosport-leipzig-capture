"""Tests der reinen Radar-Logik (radar_events): Tracking, Ballbesitz, Pass-Regeln.

Synthetische Frames bei 12 fps, Koordinaten in Radar-Pixeln. Kein Video nötig.

Aufruf: venv/bin/python -m unittest tests/test_radar_events.py
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import radar_events as rev      # noqa: E402

FPS = 12.0


def frame(i, ball, players, usable=True):
    """players: Liste (x, y, team[, controller])."""
    obs = [rev.PlayerObs(p[0], p[1], p[2], p[3] if len(p) > 3 else None) for p in players]
    return rev.FrameObs(t=i / FPS, usable=usable, ball=ball, players=obs)


def lerp(a, b, k, n):
    return (a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n)


class Scenario:
    """Baut eine Frame-Folge: Spieler stehen fest, der Ball wird bewegt."""

    def __init__(self, players):
        self.players = players          # name -> (x, y, team, controller)
        self.frames = []

    def hold(self, name, n, offset=(3.0, 0.0)):
        x, y = self.players[name][:2]
        for _ in range(n):
            self._add((x + offset[0], y + offset[1]))
        return self

    def fly(self, a, b, n):
        pa, pb = self.players[a][:2], self.players[b][:2]
        for k in range(1, n):
            self._add(lerp(pa, pb, k, n))
        return self

    def blind(self, n):
        for _ in range(n):
            self.frames.append(frame(len(self.frames), None, [], usable=False))
        return self

    def _add(self, ball):
        self.frames.append(frame(len(self.frames), ball, list(self.players.values())))

    def run(self):
        tracked = rev.track_players(self.frames)
        poss = rev.possession_timeline(tracked)
        return poss, rev.pass_events(poss, tracked)


PLAYERS = {
    "a1": (100.0, 80.0, "A", "yellow"),
    "a2": (140.0, 80.0, "A", "purple"),
    "a3": (100.0, 120.0, "A", None),
    "b1": (180.0, 80.0, "B", "pink"),
}


def owner(f):
    """raw_owner braucht Track-IDs (ohne Track zählt ein Icon nicht)."""
    rev.track_players([f])
    return rev.raw_owner(f)


class TestRawOwner(unittest.TestCase):
    def test_nearest_player_within_radius(self):
        f = frame(0, (103, 80), [(100, 80, "A"), (140, 80, "A")])
        self.assertEqual(owner(f).x, 100)

    def test_nobody_close_enough(self):
        f = frame(0, (120, 80), [(100, 80, "A"), (140, 80, "A")])
        self.assertIsNone(owner(f))

    def test_contested_by_opponent(self):
        f = frame(0, (104, 80), [(100, 80, "A"), (108.5, 80, "B")])
        self.assertIsNone(owner(f))

    def test_teammate_equally_close_is_not_contested(self):
        f = frame(0, (104, 80), [(100, 80, "A"), (108.5, 80, "A")])
        self.assertEqual(owner(f).team, "A")

    def test_unusable_frame(self):
        f = frame(0, (103, 80), [(100, 80, "A")], usable=False)
        self.assertIsNone(owner(f))


class TestPossession(unittest.TestCase):
    def test_owner_needs_min_hold_frames(self):
        s = Scenario(PLAYERS).hold("a1", rev.MIN_HOLD_FRAMES - 1)
        poss, _ = s.run()
        self.assertTrue(all(p.state == "loose" for p in poss))

    def test_confirmed_owner_backfills_pending_frames(self):
        s = Scenario(PLAYERS).hold("a1", rev.MIN_HOLD_FRAMES + 2)
        poss, _ = s.run()
        self.assertTrue(all(p.state == "own" for p in poss))
        self.assertEqual({p.team for p in poss}, {"A"})

    def test_brief_touch_by_passing_ball_is_ignored(self):
        # Ball fliegt an b1 vorbei: nur 1 Frame in dessen Nähe -> kein Besitz
        s = Scenario(PLAYERS).hold("a1", 6)
        s.frames.append(frame(len(s.frames), (182, 80), list(PLAYERS.values())))
        s.frames.append(frame(len(s.frames), (200, 80), list(PLAYERS.values())))
        poss, events = s.run()
        self.assertEqual(events, [])

    def test_blind_frames_marked(self):
        s = Scenario(PLAYERS).hold("a1", 5).blind(3)
        poss, _ = s.run()
        self.assertEqual([p.state for p in poss[-3:]], ["blind"] * 3)


class TestPassEvents(unittest.TestCase):
    def test_completed_pass_same_team(self):
        s = Scenario(PLAYERS).hold("a1", 12).fly("a1", "a2", 6).hold("a2", 12, (-3, 0))
        _, events = s.run()
        self.assertEqual(len(events), 1)
        e = events[0]
        self.assertEqual((e.kind, e.team, e.to_team), ("pass", "A", "A"))
        self.assertEqual(e.controller, "yellow")
        self.assertGreater(e.distance, rev.MIN_PASS_DIST)

    def test_misplaced_pass_to_opponent(self):
        s = Scenario(PLAYERS).hold("a2", 12).fly("a2", "b1", 6).hold("b1", 12, (-3, 0))
        _, events = s.run()
        self.assertEqual([(e.kind, e.team, e.to_team, e.controller) for e in events],
                         [("misplaced", "A", "B", "purple")])

    def test_tackle_is_not_a_pass(self):
        players = {"a1": (100.0, 80.0, "A", "yellow"), "b1": (108.0, 80.0, "B", "pink")}
        s = Scenario(players)
        for _ in range(12):
            s.frames.append(frame(len(s.frames), (101, 80), list(players.values())))
        for _ in range(4):
            s.frames.append(frame(len(s.frames), (104, 74), list(players.values())))
        for _ in range(12):
            s.frames.append(frame(len(s.frames), (108, 77), list(players.values())))
        _, events = s.run()
        self.assertEqual([e.kind for e in events], ["tackle"])

    def test_duel_flicker_is_not_a_turnover(self):
        # b1 steht im Zweikampf kurz näher am Ball (< FLICKER_MAX), dann wieder a1
        players = {"a1": (100.0, 80.0, "A", "yellow"), "b1": (112.0, 80.0, "B", "pink"),
                   "a2": (150.0, 80.0, "A", None)}
        s = Scenario(players).hold("a1", 10)
        for _ in range(4):
            s.frames.append(frame(len(s.frames), (110, 80), list(players.values())))
        s.hold("a1", 10).fly("a1", "a2", 6).hold("a2", 10, (-3, 0))
        _, events = s.run()
        self.assertEqual([(e.kind, e.team) for e in events], [("pass", "A")])

    def test_pass_chain_counts_each_pass(self):
        s = (Scenario(PLAYERS).hold("a1", 10).fly("a1", "a2", 6).hold("a2", 10, (-3, 0))
             .fly("a2", "a3", 8).hold("a3", 10, (0, -3)))
        _, events = s.run()
        self.assertEqual([e.kind for e in events], ["pass", "pass"])
        self.assertEqual([e.controller for e in events], ["yellow", "purple"])

    def test_dribble_with_loose_ball_stays_one_spell(self):
        s = Scenario(PLAYERS).hold("a1", 6)
        for _ in range(4):      # Ball kurz vorgelegt, außerhalb des Radius
            s.frames.append(frame(len(s.frames), (112, 80), list(PLAYERS.values())))
        s.hold("a1", 6)
        _, events = s.run()
        self.assertEqual(events, [])

    def test_blind_gap_makes_event_unresolved(self):
        n_blind = int(rev.MAX_BLIND_GAP * FPS) + 3
        s = Scenario(PLAYERS).hold("a1", 10).blind(n_blind).hold("b1", 10, (-3, 0))
        _, events = s.run()
        self.assertEqual([e.kind for e in events], ["unresolved"])

    def test_long_flight_is_unresolved(self):
        # Ball lange fern von allen (z.B. hoher Ball ins Aus und zurück)
        s = Scenario(PLAYERS).hold("a1", 10)
        for _ in range(int(rev.MAX_FLIGHT * FPS) + 6):
            s.frames.append(frame(len(s.frames), (300, 170), list(PLAYERS.values())))
        s.hold("a2", 10, (-3, 0))
        _, events = s.run()
        self.assertEqual([e.kind for e in events], ["unresolved"])

    def test_controller_unknown_when_no_ring_seen(self):
        s = Scenario(PLAYERS).hold("a3", 10, (0, -3)).fly("a3", "a1", 6).hold("a1", 10)
        _, events = s.run()
        self.assertEqual(len(events), 1)
        self.assertIsNone(events[0].controller)

    def test_controller_majority_in_release_window(self):
        f = []
        for i in range(24):
            ctrl = "yellow" if i < 6 else "cyan"
            f.append(frame(i, (103, 80), [(100, 80, "A", ctrl), (140, 80, "A")]))
        spell = rev.spells(rev.possession_timeline(rev.track_players(f)))[0]
        self.assertEqual(rev.release_controller(spell), "cyan")


class TestTracking(unittest.TestCase):
    def test_ids_stable_for_small_moves(self):
        f = [frame(i, None, [(100 + i, 80, "A"), (150 - i, 80, "A")]) for i in range(10)]
        rev.track_players(f)
        self.assertEqual({p.tid for fr in f for p in fr.players if p.x < 125}, {0})

    def test_teams_never_share_a_track(self):
        f = [frame(0, None, [(100, 80, "A")]), frame(1, None, [(101, 80, "B")])]
        rev.track_players(f)
        self.assertNotEqual(f[0].players[0].tid, f[1].players[0].tid)

    def test_ball_covered_icon_inherits_team_from_track(self):
        # Frame 1: Icon unter dem Ball, Team unbekannt -> erbt "A" vom Track
        f = [frame(0, None, [(100, 80, "A"), (104, 90, "B")]),
             frame(1, None, [(101, 80, None), (104, 90, "B")])]
        rev.track_players(f)
        self.assertEqual(f[1].players[0].team, "A")
        self.assertEqual(f[1].players[0].tid, f[0].players[0].tid)

    def test_unmatched_teamless_icon_is_ignored_for_possession(self):
        f = [frame(0, (101, 80), [(100, 80, None), (140, 80, "A")])]
        rev.track_players(f)
        self.assertIsNone(f[0].players[0].tid)
        self.assertIsNone(rev.raw_owner(f[0]))

    def test_big_jump_starts_new_track(self):
        f = [frame(0, None, [(100, 80, "A")]), frame(1, None, [(100 + rev.TRACK_MAX_STEP + 5, 80, "A")])]
        rev.track_players(f)
        self.assertNotEqual(f[0].players[0].tid, f[1].players[0].tid)


class TestSummary(unittest.TestCase):
    def test_counts_per_team_and_controller(self):
        s = (Scenario(PLAYERS).hold("a1", 10).fly("a1", "a2", 6).hold("a2", 10, (-3, 0))
             .fly("a2", "b1", 6).hold("b1", 10, (-3, 0)))
        _, events = s.run()
        summ = rev.summarise(s.frames, events)
        self.assertEqual(summ["per_team"]["A"], {"pass": 1, "misplaced": 1})
        self.assertEqual(summ["per_controller"]["A:yellow"], {"pass": 1})
        self.assertEqual(summ["per_controller"]["A:purple"], {"misplaced": 1})
        self.assertEqual(summ["usable_ratio"], 1.0)


if __name__ == "__main__":
    unittest.main()
