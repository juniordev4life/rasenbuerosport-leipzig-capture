"""Auswahl psm 8 / psm 7 fuer cross_nation-Minuten (board_minute.pick_digit_minute).

Die Faelle sind echte Lesungen von Tafeln mit bekannter Minute (2026-12-16).
Aufruf: venv/bin/python -m unittest tests.test_board_minute
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
from board_minute import pick_digit_minute  # noqa: E402


class PickDigitMinute(unittest.TestCase):
    def test_psm8_drops_the_one(self):
        # psm 8 / psm 7 / wahr
        for word, line, truth in (("1", "11", "11"), ("6", "61", "61"), ("7", "71", "71"), ("", "21", "21")):
            self.assertEqual(pick_digit_minute(word, line), truth)

    def test_psm7_reads_seven_as_one(self):
        self.assertEqual(pick_digit_minute("77", "17"), "77")

    def test_agreement(self):
        for v in ("6", "13", "87", "105"):
            self.assertEqual(pick_digit_minute(v, v), v)

    def test_nothing_read(self):
        self.assertEqual(pick_digit_minute("", ""), "")

    def test_longer_but_unrelated_line_loses(self):
        # psm 7 laenger, aber psm 8 ist keine Teilfolge -> psm 8 bleibt
        self.assertEqual(pick_digit_minute("32", "410"), "32")

    def test_apostrophe_as_zero_is_passed_on(self):
        # "32'" -> "320": gewaehlt wird psm 7, read_digit_minute verwirft > 120
        self.assertEqual(pick_digit_minute("32", "320"), "320")


if __name__ == "__main__":
    unittest.main()
