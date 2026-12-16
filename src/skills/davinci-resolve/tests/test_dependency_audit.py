"""Offline checks for project dependency discovery, including ambiguous matches."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from dependency_audit import DependencyAudit


class DependencyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.resolve = Mock()
        self.fu = self.resolve.Fusion.return_value
        self.font = self.root / "font.ttf"
        self.font.write_bytes(b"font")
        self.fu.FontManager.GetFontList.return_value = {"Test": {"Regular": str(self.font)}}
        self.resolve.GetEffectsList.side_effect = lambda kind: [
            dict(name="Motion Blur", id="Resolve FX/Temporal/Motion Blur", category="ofx")
        ] if kind == "video" else []
        self.audit = DependencyAudit(self.resolve, [self.root], False)

    def test_exact_style_and_file_required(self):
        self.audit.font("Test", "Regular", "a")
        self.audit.font("Test", "Bold", "b")
        self.font.unlink()
        self.audit.font("Test", "Regular", "c")
        rows = self.audit.result()["dependencies"]
        self.assertEqual([x["status"] for x in rows], ["ok", "not_listed", "missing"])
        self.assertNotIn(str(self.root), str(rows))

    def test_node_lut_and_ofx(self):
        lut = self.root / "look.cube"
        lut.write_text("fixture")
        graph = Mock()
        graph.GetNumNodes.return_value = 2
        graph.GetLUT.side_effect = ["look.cube", "no.cube"]
        graph.GetToolsInNode.side_effect = [["LUT: look", "OFX: Motion Blur"], ["OFX: Unavailable"]]
        self.audit.graph(graph, "clip")
        rows = self.audit.result()["dependencies"]
        self.assertEqual([(x["kind"], x["status"]) for x in rows],
                         [("lut", "ok"), ("ofx", "ok"), ("lut", "unresolved"), ("ofx", "not_listed")])
        self.assertEqual(self.audit.result()["summary"]["color_nodes"], 2)

    def test_ambiguous_effect_not_assumed_available(self):
        self.resolve.GetEffectsList.side_effect = lambda k: [
            dict(name="Glow", category="ofx", id=i) for i in ("a", "b")
        ] if k == "video" else []
        audit = DependencyAudit(self.resolve, [], False)
        audit.effect("ofx", "Glow", "one")
        audit.effect("ofx", "Glow", "two", "b")
        self.assertEqual([x["status"] for x in audit.result()["dependencies"]], ["ambiguous", "ok"])

    def test_unregistered_tool_and_internal_curve(self):
        self.fu.GetRegAttrs.side_effect = lambda name: {"REGS_ID": name} if name == "LUTBezier" else None
        comp = Mock()
        nodes = [Mock(ID=k) for k in ("LUTBezier", "LostPlugin")]
        comp.GetToolList.return_value = dict(enumerate(nodes))
        self.audit.composition(comp, "test")
        rows = self.audit.result()["dependencies"]
        self.assertEqual([(x["kind"], x["status"]) for x in rows],
                         [("fusion", "ok"), ("fusion", "not_listed")])

    def test_external_lut_path_and_unreadable_plugin_registration(self):
        self.fu.GetRegAttrs.return_value = {"REGS_ID": "FileLUT",
                                          "REGS_FileName": str(self.root / "uninstalled.plugin")}
        comp = Mock()
        tool = Mock(ID="FileLUT")
        tool.GetInput.return_value = "LUTs:/test.cube"
        comp.GetToolList.return_value = {1: tool}
        comp.MapPath.return_value = str(self.root / "test.cube")
        self.audit.composition(comp, "test")
        rows = self.audit.result()["dependencies"]
        self.assertEqual([(x["kind"], x["status"]) for x in rows],
                         [("fusion", "missing"), ("lut", "missing")])

    def test_empty_lut_and_conflicting_directories(self):
        other = self.root / "extra"
        other.mkdir()
        self.audit.roots.append(other)
        (self.root / "custom.cube").touch()
        self.audit.lut("custom.cube", "a")
        (other / "custom.cube").write_text("other")
        self.audit.lut("custom.cube", "b")
        self.assertEqual([x["status"] for x in self.audit.result()["dependencies"]],
                         ["empty", "ambiguous"])
