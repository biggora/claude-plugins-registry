"""Read-only Fusion audit using synthetic files and Resolve proxies."""
import base64
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from fusion_audit import audit_fusion

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=")


class FusionAuditTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.report = {"project_id": "p", "timelines": [{"timeline_id": "t", "timeline": "test",
                       "items": [{"id": "i", "name": "item", "type": "video", "track_type": "video",
                                  "clip_enabled": False, "track_enabled": True}]}]}
        self.project = Mock()
        self.project.GetUniqueId.return_value = "p"
        self.item = Mock()
        tl = self.project.GetTimelineFromUniqueId.return_value
        tl.GetItemsByUniqueIds.return_value = [self.item]
        self.item.GetUniqueId.return_value = "i"
        self.item.GetFusionCompCount.return_value = 1
        self.comp = self.item.GetFusionCompByIndex.return_value
        self.nodes = {"MediaIn": {}, "Loader": {}}
        self.comp.GetToolList.side_effect = lambda selected, kind: self.nodes[kind]

    def node(self, kind, attrs):
        node = Mock()
        node.Name = "Loader1"
        node.GetAttrs.return_value = attrs
        self.nodes[kind][1] = node

    def test_middle_frame_missing_and_shared_across_comps(self):
        self.item.GetFusionCompCount.return_value = 2
        for n in (1, 3):
            (self.root / f"a{n:04}.png").write_bytes(PNG)
        self.node("MediaIn", {"TOOLS_Clip_Path": str(self.root / "a[0001-0003].png"),
                              "TOOLI_Clip_Length": 3})
        self.node("Loader", {"TOOLST_Clip_Name": {1: str(self.root / "a0001.png")},
                             "TOOLIT_Clip_Length": {1: 3}})
        result = audit_fusion(self.project, self.report)
        self.assertEqual(result["summary"]["files"], 3)
        self.assertEqual(result["summary"]["compositions"], 2)
        self.assertEqual(len(result["references"]), 4)
        for ref in result["references"]:
            self.assertNotIn("path", ref)
            self.assertEqual(ref["issues"], {"missing": [2]})
        self.project.SetCurrentTimeline.assert_not_called()

    def test_empty_corrupt_and_unresolved_do_not_pass(self):
        (self.root / "mask.png").touch()
        (self.root / "bad.png").write_bytes(PNG[:42] + bytes([PNG[42] ^ 1]) + PNG[43:])
        self.node("Loader", {"TOOLST_Clip_Name": {1: str(self.root / "mask.png"),
                                                   2: str(self.root / "bad.png")}})
        self.node("MediaIn", {"TOOLS_Clip_Path": ""})
        refs = audit_fusion(self.project, self.report, True)["references"]
        self.assertEqual({issue for ref in refs for issue in ref["issues"]},
                         {"empty", "invalid_png", "unresolved"})

    def test_missing_composition_stops_incomplete_audit(self):
        self.item.GetFusionCompByIndex.return_value = None
        with self.assertRaises(RuntimeError):
            audit_fusion(self.project, self.report)

    def test_mapped_sequence_and_numbered_movie(self):
        for n in (41, 42):
            (self.root / f"overlay{n:04}.png").write_bytes(PNG)
        (self.root / "source123.mov").write_bytes(b"movie")
        self.comp.MapPath.return_value = str(self.root / "overlay0041.png")
        self.node("Loader", {"TOOLST_Clip_Name": {1: "Comp:/overlay0041.png"},
                             "TOOLIT_Clip_Length": {1: 2}})
        self.node("MediaIn", {"TOOLS_Clip_Path": str(self.root / "source123.mov"),
                              "TOOLI_Clip_Length": 500})
        result = audit_fusion(self.project, self.report, True)
        self.assertEqual(result["summary"]["files"], 3)
        self.assertEqual(result["summary"]["affected_references"], 0)
        self.comp.MapPath.assert_called_once_with("Comp:/overlay0041.png")

    def test_range_conflict_is_reported(self):
        self.node("MediaIn", {"TOOLS_Clip_Path": str(self.root / "a[0001-0010].png"),
                              "TOOLI_Clip_Length": 500})
        result = audit_fusion(self.project, self.report)
        self.assertEqual(result["summary"]["affected_references"], 1)
        self.assertIn("range_mismatch", result["references"][0]["issues"])
