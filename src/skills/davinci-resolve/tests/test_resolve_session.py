"""Offline safety checks for a shared Resolve sandbox."""

import sys
import unittest
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from resolve_session import cleanup_tests, restore, snapshot


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.resolve = Mock()
        self.resolve.GetCurrentPage.return_value = "edit"
        self.project = self.resolve.GetProjectManager().GetCurrentProject()
        self.project.GetUniqueId.return_value = "project"
        self.project.GetName.return_value = "sandbox"
        self.timelines = []
        for uid, name in [("old", "CLAUDE_T_old"), ("own", "CLAUDE_T_new"), ("work", "MAIN")]:
            tl = Mock()
            tl.GetUniqueId.return_value = uid
            tl.GetName.return_value = name
            self.timelines.append(tl)
        self.old, self.own, self.work = self.timelines
        self.project.GetTimelineCount.side_effect = lambda: len(self.timelines)
        self.project.GetTimelineByIndex.side_effect = lambda i: self.timelines[i - 1]
        self.project.GetCurrentTimeline.return_value = self.old
        self.project.GetTimelineFromUniqueId.return_value = self.old
        self.old.GetCurrentTimecode.return_value = "01:00:08:22"
        self.delete = self.project.GetMediaPool().DeleteTimelines

    def test_only_owned_inactive_test_is_removed(self):
        self.project.GetCurrentTimeline.return_value = self.work
        self.delete.side_effect = lambda items: self.timelines.remove(items[0])
        report = cleanup_tests(self.project, created_ids={"own"})
        self.delete.assert_called_once_with([self.own])
        self.assertTrue(report["ok"])
        self.assertEqual(self.timelines, [self.old, self.work])

    def test_protect_active_and_non_test_timelines(self):
        report = cleanup_tests(self.project, created_ids={"old", "work"})
        self.delete.assert_not_called()
        self.assertEqual(report["remaining_ids"], ["old", "work"])

    def test_delete_requires_readback(self):
        self.delete.return_value = True
        report = cleanup_tests(self.project, created_ids={"own"})
        self.assertFalse(report["ok"])
        self.assertEqual(report["deleted"], [])

    def test_restore_keeps_other_jobs_and_preset(self):
        self.project.GetRenderJobList.return_value = [{"JobId": "before"}]
        snap = snapshot(self.resolve, self.project)
        self.project.GetRenderJobList.return_value.append({"JobId": "other"})
        self.old.GetCurrentTimecode.side_effect = ["01:00:00:00", snap["timecode"]]
        result = restore(self.resolve, self.project, snap)
        self.old.SetCurrentTimecode.assert_called_once_with("01:00:08:22")
        self.assertTrue(result["timecode"])
        self.project.DeleteRenderJob.assert_not_called()
        self.project.LoadRenderPreset.assert_not_called()

    def test_navigation_only_skips_render_queries(self):
        snap = snapshot(self.resolve, self.project, include_render=False)
        restore(self.resolve, self.project, snap)
        self.project.GetRenderJobList.assert_not_called()
        self.project.GetCurrentRenderFormatAndCodec.assert_not_called()
        self.project.GetCurrentRenderMode.assert_not_called()

    def test_same_name_different_project_stops_restore(self):
        snap = snapshot(self.resolve, self.project, include_render=False)
        self.project.GetUniqueId.return_value = "other-project"
        result = restore(self.resolve, self.project, snap, render_preset="saved")
        self.assertIn("warning", result)
        self.project.LoadRenderPreset.assert_not_called()
        self.project.SetCurrentTimeline.assert_not_called()
        self.resolve.OpenPage.assert_not_called()
