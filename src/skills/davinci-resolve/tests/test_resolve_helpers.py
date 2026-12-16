"""Offline checks for duration boundaries and mutation preconditions."""

import sys
import unittest
from fractions import Fraction
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from resolve_helpers import (current_timeline, duplicate_timeline, duration_status,
                             frame_rate, inventory, item_state, project_inventory, trim_item)


class DurationTests(unittest.TestCase):
    def test_inclusive_stock_bounds(self):
        for frames, expected in ((149, "short"), (150, "within_limits"),
                                 (500, "within_limits"), (501, "long")):
            with self.subTest(frames=frames):
                self.assertEqual(duration_status(frames, 25, 6, 20)["status"], expected)

    def test_fractional_rate_uses_actual_time(self):
        self.assertEqual(frame_rate("29.97"), Fraction(30000, 1001))
        self.assertEqual(frame_rate("29.970"), Fraction(30000, 1001))
        self.assertEqual(duration_status(599, "29.97", 6, 20)["status"], "within_limits")
        self.assertEqual(duration_status(600, "29.97", 6, 20)["status"], "long")
        self.assertEqual(duration_status(180, "30000/1001", 6, 20)["status"], "within_limits")

    def test_default_is_unrestricted(self):
        self.assertEqual(duration_status(10, 25)["status"], "unrestricted")

    def test_invalid_limits_and_rates(self):
        for args in ((1, 0), (1, -25), (1, 25, 20, 6), (1, 25, -1, 20), (-1, 25)):
            with self.subTest(args=args), self.assertRaises(ValueError):
                duration_status(*args)


class ProjectAuditTests(unittest.TestCase):
    def test_nested_bin_and_other_timeline_without_switching(self):
        project = Mock()
        root = project.GetMediaPool.return_value.GetRootFolder.return_value
        child = Mock()
        root.GetSubFolderList.return_value = [child]
        child.GetSubFolderList.return_value = []
        timelines = [Mock(), Mock()]
        project.GetTimelineCount.return_value = 2
        project.GetTimelineByIndex.side_effect = lambda i: timelines[i - 1]
        project.GetCurrentTimeline.return_value = timelines[0]
        for folder, tl, rate in zip((root, child), timelines, (25, 50)):
            media, item = Mock(), Mock()
            folder.GetClipList.return_value = [media]
            media.GetUniqueId.return_value = str(rate)
            media.GetClipProperty.side_effect = {"File Path": f"{rate}/same.mov", "FPS": rate}.get
            tl.GetSettings.return_value = {"timelineFrameRate": rate}
            tl.GetTrackCount.side_effect = lambda kind: int(kind == "video")
            tl.GetItemListInTrack.return_value = [item]
            tl.GetIsTrackEnabled.return_value = rate == 25
            item.GetClipEnabled.return_value = rate == 50
            item.GetMediaPoolItem.return_value = media
            item.GetType.return_value = "video"
            item.GetDuration.return_value = 150
        self.assertEqual(len(inventory(Mock(), project)["items"]), 1)
        report = project_inventory(Mock(), project, minimum=6, include_paths=True)
        self.assertEqual([m["path"] for m in report["pool"]], ["25/same.mov", "50/same.mov"])
        rows = [t["items"][0] for t in report["timelines"]]
        self.assertEqual([(r["media_id"], r["status"], r["track_enabled"], r["clip_enabled"])
                          for r in rows], [("25", "within_limits", True, False),
                                           ("50", "short", False, True)])
        project.SetCurrentTimeline.assert_not_called()

    def test_unavailable_timeline_cannot_pass_as_complete(self):
        project = Mock()
        project.GetTimelineCount.return_value = 1
        project.GetTimelineByIndex.return_value = None
        with self.assertRaisesRegex(RuntimeError, "timeline 1"):
            project_inventory(Mock(), project)


class TrimTests(unittest.TestCase):
    def setUp(self):
        self.state = dict(id="clip", name="fixture", type="video", media_id="media",
                          start=90000, end=90250, duration=250, left=100, right=50)
        self.item = Mock()
        for method, key in (("GetUniqueId", "id"), ("GetName", "name"),
                            ("GetType", "type"), ("GetStart", "start"),
                            ("GetEnd", "end"), ("GetDuration", "duration"),
                            ("GetLeftOffset", "left"), ("GetRightOffset", "right")):
            getattr(self.item, method).side_effect = lambda key=key: self.state[key]
        self.item.GetMediaPoolItem.return_value.GetUniqueId.return_value = "media"
        self.item.GetLinkedItems.return_value = []
        self.item.GetFusionCompCount.return_value = 0
        self.item.GetSpeed.return_value = {"Percentage": 100}
        self.item.SetRightOffset.side_effect = self.set_right
        self.item.SetLeftOffset.side_effect = self.set_left
        self.timeline = Mock()
        self.timeline.GetUniqueId.return_value = "timeline"
        self.timeline.GetTrackCount.return_value = 1
        self.timeline.GetItemListInTrack.return_value = [self.item]
        self.project = Mock()
        self.project.GetCurrentTimeline.return_value = self.timeline
        self.before = item_state(self.item)

    def set_right(self, offset, *_):
        delta = offset - self.state["right"]
        self.state.update(right=offset, end=self.state["end"] - delta,
                          duration=self.state["duration"] - delta)
        return True

    def set_left(self, offset, *_):
        delta = offset - self.state["left"]
        self.state.update(left=offset, start=self.state["start"] + delta,
                          duration=self.state["duration"] - delta)
        return True

    def apply(self, **overrides):
        return trim_item(self.project, "timeline", self.before,
                         overrides.get("left", 125), overrides.get("right", 100))

    def assert_no_writes(self):
        self.item.SetLeftOffset.assert_not_called()
        self.item.SetRightOffset.assert_not_called()

    def test_absolute_offsets_preserve_record_layout(self):
        result = self.apply()
        self.assertEqual(result["after"]["duration"], 175)
        self.assertEqual(result["after"]["start"], 90025)
        self.assertEqual(result["after"]["end"], 90200)
        self.item.SetRightOffset.assert_called_once_with(100, False, False)
        self.item.SetLeftOffset.assert_called_once_with(125, False, False)

    def test_stale_clip_is_rejected_before_writes(self):
        self.state["end"] -= 1
        with self.assertRaisesRegex(RuntimeError, "Clip changed"):
            self.apply()
        self.assert_no_writes()

    def test_wrong_timeline_is_rejected_before_writes(self):
        self.timeline.GetUniqueId.return_value = "other"
        with self.assertRaisesRegex(RuntimeError, "Timeline changed"):
            self.apply()
        self.assert_no_writes()

    def test_missing_identity_is_rejected_before_write(self):
        with self.assertRaisesRegex(ValueError, "ID is required"):
            trim_item(self.project, None, self.before, 125, 100)
        with self.assertRaisesRegex(ValueError, "ID is required"):
            duplicate_timeline(self.project, None, "copy")
        self.assert_no_writes()
        self.timeline.DuplicateTimeline.assert_not_called()

    def test_linked_fusion_and_retimed_clips_are_rejected(self):
        cases = (("GetLinkedItems", [Mock()]), ("GetFusionCompCount", 1),
                 ("GetSpeed", {"Percentage": 50}))
        for method, value in cases:
            with self.subTest(method=method):
                target = getattr(self.item, method)
                original = target.return_value
                target.return_value = value
                with self.assertRaises(ValueError):
                    self.apply()
                self.assert_no_writes()
                target.return_value = original

    def test_invalid_offsets_do_not_write(self):
        for left, right in ((99, 100), (125, 49), (350, 50), (125.5, 100),
                            (float("nan"), 100), (float("inf"), 100), (True, 100)):
            with self.subTest(left=left, right=right), self.assertRaises(ValueError):
                self.apply(left=left, right=right)
            self.assert_no_writes()

    def test_partial_failure_does_not_retry_or_claim_rollback(self):
        self.item.SetLeftOffset.side_effect = None
        self.item.SetLeftOffset.return_value = False
        with self.assertRaisesRegex(RuntimeError, "may already have completed"):
            self.apply()
        self.assertEqual(self.state["right"], 100)
        self.item.SetRightOffset.assert_called_once()
        self.item.SetLeftOffset.assert_called_once()

    def test_success_response_without_actual_edit_is_caught(self):
        self.item.SetRightOffset.side_effect = None
        self.item.SetRightOffset.return_value = True
        with self.assertRaisesRegex(RuntimeError, "readback differs"):
            self.apply()

    def test_transition_rejects_before_write(self):
        transition = Mock()
        transition.GetType.return_value = "transition"
        self.timeline.GetItemListInTrack.return_value.append(transition)
        with self.assertRaisesRegex(ValueError, "Transitions"):
            self.apply()
        self.assert_no_writes()

    def test_duplicate_name_collision_does_not_create_timeline(self):
        self.timeline.GetName.return_value = "existing"
        self.project.GetTimelineCount.return_value = 1
        self.project.GetTimelineByIndex.return_value = self.timeline
        with self.assertRaisesRegex(ValueError, "already exists"):
            duplicate_timeline(self.project, "timeline", "existing")
        self.timeline.DuplicateTimeline.assert_not_called()

    def test_missing_project_is_explicit(self):
        with self.assertRaisesRegex(RuntimeError, "No project"):
            current_timeline(None)


if __name__ == "__main__":
    unittest.main()
