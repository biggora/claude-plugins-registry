"""Offline tests for Fusion import that replaces the base or appends a version."""

import sys
import unittest
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "library/fusion/phone_screen_overlay/tools"))
from apply_overlay import export_base, import_overlay, pin_loader_range


class OverlayImportTests(unittest.TestCase):
    def setUp(self):
        self.item = Mock()
        self.item.GetFusionCompCount.return_value = 1
        self.overlay = Mock()
        self.empty = Mock()
        self.empty.FindTool.return_value = None
        self.comps = {"Composition 1": self.overlay}
        self.item.GetFusionCompNameList.side_effect = lambda: list(self.comps)
        self.item.GetFusionCompByName.side_effect = self.comps.get
        self.item.LoadFusionCompByName.side_effect = self.comps.get

    def tearDown(self):
        self.item.DeleteFusionCompByName.assert_not_called()

    def test_existing_graph_is_protected(self):
        with self.assertRaises(RuntimeError):
            export_base(self.item, "base.comp")
        self.item.AddFusionComp.assert_not_called()

    def test_replaced_in_place(self):
        self.assertIs(import_overlay(self.item, "overlay.comp"), self.overlay)

    def test_load_returns_another_graph_after_switching(self):
        self.comps["Composition 2"] = self.empty
        self.item.LoadFusionCompByName.side_effect = None
        self.item.LoadFusionCompByName.return_value = self.empty
        self.assertIs(import_overlay(self.item, "overlay.comp"), self.overlay)
        self.item.LoadFusionCompByName.assert_called_once_with("Composition 1")
        self.empty.SetInput.assert_not_called()

    def test_appended_overlay_gets_loader_range(self):
        self.comps.update({"Composition 1": self.empty, "Composition 2": self.overlay})
        comp = import_overlay(self.item, "overlay.comp")
        self.item.LoadFusionCompByName.assert_called_once_with("Composition 2")
        loader = self.overlay.FindTool("Loader1")
        values = {}

        def set_value(key, value):
            values[key] = value
            if key == "ClipTimeStart":
                values["GlobalOut"] = 157
            return True

        loader.SetInput.side_effect = set_value
        loader.GetInput.side_effect = values.get
        self.assertTrue(pin_loader_range(self.item, 157, comp))
        self.overlay.FindTool("Loader1").SetInput.assert_any_call("GlobalOut", 156)
        self.item.GetFusionCompByIndex.assert_not_called()

    def test_bad_readback_despite_successful_writes(self):
        loader = self.overlay.FindTool("Loader1")
        loader.SetInput.return_value = True
        loader.GetInput.return_value = 0
        with self.assertRaisesRegex(RuntimeError, "range mismatch"):
            pin_loader_range(self.item, 48, self.overlay)

    def test_still_mask_keeps_its_trim(self):
        loaders = {"Loader1": Mock(), "MaskLd": Mock()}
        self.overlay.FindTool.side_effect = loaders.get
        for loader in loaders.values():
            loader.GetInput.side_effect = {"GlobalIn": 0, "GlobalOut": 47, "ClipTimeStart": 0, "ClipTimeEnd": 47}.get
        self.assertTrue(pin_loader_range(self.item, 48, self.overlay, mask=True))
        self.assertEqual(loaders["MaskLd"].SetInput.call_count, 2)

    def test_ambiguous_or_missing_overlay_stops_before_activation(self):
        for graph in (self.empty, self.overlay):
            self.comps.update({"Composition 1": graph, "Composition 2": graph})
            with self.assertRaises(RuntimeError):
                import_overlay(self.item, "overlay.comp")
        self.item.LoadFusionCompByName.assert_not_called()

    def test_failed_import_is_not_retried(self):
        self.item.ImportFusionComp.return_value = None
        with self.assertRaises(RuntimeError):
            import_overlay(self.item, "overlay.comp")
        self.item.ImportFusionComp.assert_called_once_with("overlay.comp")
        self.item.LoadFusionCompByName.assert_not_called()
