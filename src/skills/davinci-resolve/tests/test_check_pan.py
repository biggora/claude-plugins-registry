"""Offline checks for motion flags, without OpenCV or Resolve."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from check_pan import intervals


class PanTests(unittest.TestCase):
    def test_both_ends_and_reverse(self):
        steps = [0, -0.05, 0.8, 1, -0.9, -1.1, 0.1]
        self.assertEqual(intervals(steps, 0.1),
                         [["slow", 0, 1], ["reverse", 4, 5], ["slow", 6, 6]])

    def test_missing_tracks_are_not_stops(self):
        self.assertEqual(intervals([1, None, None, 1], 0.2), [["unknown", 1, 2]])

    def test_continuous_pan(self):
        self.assertEqual(intervals([0.22, 0.24, 0.23], 0.1), [])
