"""Tests für die Zuordnung Controller-Farbe -> Person (ohne Video, ohne API)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
import controller_owners as co  # noqa: E402

PLAYERS = [
    {"player_id": "a", "team": "home", "username": "Jay", "controller_color": "yellow"},
    {"player_id": "b", "team": "home", "username": "Tobi", "controller_color": "purple"},
    {"player_id": "c", "team": "away", "username": "Lena", "controller_color": "pink"},
    {"player_id": "d", "team": "away", "username": "Mo", "controller_color": None},
]


def pred(scorer, assist="none", auto=True, assist_auto=True):
    return {"scorer_color": scorer, "assist_color": assist,
            "auto": auto, "assist_auto": assist_auto}


class ColourOwners(unittest.TestCase):
    def test_maps_each_picked_colour(self):
        owners = co.colour_owners(PLAYERS)
        self.assertEqual({c: p["username"] for c, p in owners.items()},
                         {"yellow": "Jay", "purple": "Tobi", "pink": "Lena"})

    def test_ignores_unknown_colours(self):
        self.assertEqual(co.colour_owners([{"player_id": "x", "controller_color": "green"}]), {})

    def test_duplicate_colour_is_ambiguous(self):
        players = [{"player_id": "x", "team": "home", "controller_color": "pink"},
                   {"player_id": "y", "team": "away", "controller_color": "pink"}]
        self.assertEqual(co.colour_owners(players), {})

    def test_sides_replace_the_manual_owner_flag(self):
        self.assertEqual(co.colour_sides(PLAYERS),
                         {"yellow": "home", "purple": "home", "pink": "away"})

    def test_missing_colours(self):
        self.assertEqual([p["username"] for p in co.missing_colours(PLAYERS)], ["Mo"])


class PersonFor(unittest.TestCase):
    def test_finds_the_person(self):
        self.assertEqual(co.person_for("pink", PLAYERS)["username"], "Lena")

    def test_none_and_unknown_are_nobody(self):
        self.assertIsNone(co.person_for("none", PLAYERS))
        self.assertIsNone(co.person_for("unknown", PLAYERS))

    def test_colour_of_the_other_side_is_rejected(self):
        self.assertIsNone(co.person_for("pink", PLAYERS, side="home"))


class AttributeGoal(unittest.TestCase):
    def test_scorer_and_assist_become_people(self):
        r = co.attribute_goal(pred("yellow", "purple"), PLAYERS, "home")
        self.assertEqual(r["scorer"]["username"], "Jay")
        self.assertEqual(r["assist"]["username"], "Tobi")

    def test_no_scorer_without_unanimous_vote(self):
        r = co.attribute_goal(pred("yellow", auto=False), PLAYERS, "home")
        self.assertIsNone(r["scorer"])
        self.assertIsNone(r["assist"])
        self.assertEqual(r["scorer_color"], "yellow")

    def test_assist_only_with_assist_auto(self):
        r = co.attribute_goal(pred("yellow", "purple", assist_auto=False), PLAYERS, "home")
        self.assertEqual(r["scorer"]["username"], "Jay")
        self.assertIsNone(r["assist"])

    def test_colour_without_a_person_stays_open(self):
        r = co.attribute_goal(pred("cyan"), PLAYERS, "away")
        self.assertIsNone(r["scorer"])

    def test_scorer_on_the_wrong_side_stays_open(self):
        r = co.attribute_goal(pred("pink"), PLAYERS, "home")
        self.assertIsNone(r["scorer"])

    def test_assist_cannot_be_the_scorer(self):
        r = co.attribute_goal(pred("yellow", "yellow"), PLAYERS, "home")
        self.assertIsNone(r["assist"])


class PipelineLog(unittest.TestCase):
    def test_logs_colours_and_players_without_one(self):
        import io
        from contextlib import redirect_stdout

        import process_highlights as ph
        buf = io.StringIO()
        with redirect_stdout(buf):
            owners = ph.log_controller_colours(PLAYERS)
        self.assertEqual(owners, {"yellow": "Jay", "purple": "Tobi", "pink": "Lena"})
        self.assertIn("ohne Farbe: Mo", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
