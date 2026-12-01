"""Build the phone_screen_overlay Fusion composition on a timeline item through the Resolve API.

Run inside `run_script_unsafe` (needs file access to read keys.json):

    exec(open(r"<...>\\library\\fusion\\phone_screen_overlay\\tools\\build_comp.py", encoding="utf-8").read())
    result = build_phone_overlay(project, "SOLAR_FUSION_PHONE", 0,
                                 overlay_first_frame=r"F:\\work\\charging_seq\\charging_0001.png",
                                 keys_path=r"F:\\work\\keys.json", comp_frames=500)

Graph: Loader1 -> CornerPositioner1.Input; MediaIn1 -> Merge1.Background; CornerPositioner1 -> Merge1.Foreground
(ApplyMode Screen); Merge1 -> MediaOut1. The four corners are animated with XYPath modifiers.

Dialogs that block the API (answer them with Computer Use):
  * Resolve opens an "Open File" window for a new Loader when the Fusion page is shown: type the same
    path into "File name" and press Enter.
  * Changing a Loader clip to one of a different length asks "reset your trimming and extend settings?":
    answer Yes. Check `resolve.GetCurrentPage()`: None means a dialog is open.
"""
import json


def _find_timeline(project, name):
    for i in range(1, project.GetTimelineCount() + 1):
        t = project.GetTimelineByIndex(i)
        if t.GetName() == name:
            return t
    raise ValueError("timeline not found: " + name)


def build_phone_overlay(project, timeline_name, item_index, overlay_first_frame, keys_path,
                        comp_frames, apply_mode="Screen", global_out=None):
    timeline = _find_timeline(project, timeline_name)
    item = timeline.GetItemListInTrack("video", 1)[item_index]
    comp = item.AddFusionComp()
    keys = json.load(open(keys_path))
    mi, mo = comp.FindTool("MediaIn1"), comp.FindTool("MediaOut1")

    loader = comp.AddTool("Loader", -32768, -32768)
    loader.SetInput("Clip", overlay_first_frame)
    loader.SetInput("GlobalIn", 0.0)
    loader.SetInput("GlobalOut", float(global_out if global_out is not None else comp_frames - 1))

    cp = comp.AddTool("CornerPositioner", -32768, -32768)
    cp.ConnectInput("Input", loader)
    merge = comp.AddTool("Merge", -32768, -32768)
    merge.ConnectInput("Background", mi)
    merge.ConnectInput("Foreground", cp)
    mo.ConnectInput("Input", merge)
    merge.SetInput("ApplyMode", apply_mode)

    corner_input = {"TL": "TopLeft", "TR": "TopRight", "BR": "BottomRight", "BL": "BottomLeft"}
    before = {v.Name for v in comp.GetToolList(False).values()}
    paths = {}
    for c, inp in corner_input.items():
        cp.AddModifier(inp, "XYPath")
        now = {v.Name: v for v in comp.GetToolList(False).values()}
        new = [n for n in now if n not in before and n.startswith("XYPath") and not n.endswith(("X", "Y"))]
        paths[c] = now[new[0]]
        before |= set(now)
    for c, p in paths.items():
        k = keys[c]
        for t, x, y in zip(k["t"], k["x"], k["y"]):
            p.SetInput("X", x, float(t))
            p.SetInput("Y", y, float(t))
    return {"item": item.GetName(), "paths": {c: p.Name for c, p in paths.items()},
            "TL_0": str(cp.GetInput("TopLeft", 0.0)), "page": resolve.GetCurrentPage()}
