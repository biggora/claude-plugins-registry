"""Apply the phone_screen_overlay composition to a timeline item WITHOUT calling AddTool('Loader').

It generates the Fusion composition as text (.comp) and imports it with TimelineItem.ImportFusionComp,
so Resolve does not open the Loader "Open File" window. The new composition is built from a base
composition exported from the target item itself (that keeps the item's MediaIn block valid):

    1. item.AddFusionComp()  ->  item.ExportFusionComp(base.comp)   (an empty comp: MediaIn1 -> MediaOut1)
    2. inject Loader1 / CornerPositioner1 / 4 XYPath (+ X/Y BezierSpline keys) / Merge1 and rewire MediaOut1
    3. item.ImportFusionComp(out.comp); the empty base comp is deleted

Run it with ResolvePython (external scripting, can be killed on a timeout) or paste its functions into
run_script_unsafe. Pure Python, no numpy needed:

    ResolvePython.exe apply_overlay.py --timeline SB_TIMELINE --item 0 --keys keys.json \
        --overlay F:/work/charging_seq/charging_0001.png --frames 500 --workdir F:/work/tmp
"""
import argparse
import json
import os
import re

LOADER_TMPL = """\t\tLoader1 = Loader {{
\t\t\tClips = {{
\t\t\t\tClip {{
\t\t\t\t\tID = "Clip1",
\t\t\t\t\tFilename = "{filename}",
\t\t\t\t\tFormatID = "PNGFormat",
\t\t\t\t\tStartFrame = {start},
\t\t\t\t\tLength = {length},
\t\t\t\t\tLengthSetManually = true,
\t\t\t\t\tTrimIn = 0,
\t\t\t\t\tTrimOut = {last},
\t\t\t\t\tExtendFirst = 0,
\t\t\t\t\tExtendLast = 0,
\t\t\t\t\tLoop = 0,
\t\t\t\t\tAspectMode = 0,
\t\t\t\t\tDepth = 0,
\t\t\t\t\tTimeCode = 0,
\t\t\t\t\tGlobalStart = 0,
\t\t\t\t\tGlobalEnd = {last}
\t\t\t\t}}
\t\t\t}},
\t\t\tInputs = {{
\t\t\t\tGlobalIn = Input {{ Value = 0, }},
\t\t\t\tGlobalOut = Input {{ Value = {last}, }},
\t\t\t\t["Gamut.SLogVersion"] = Input {{ Value = FuID {{ "SLog2" }}, }},
\t\t\t\t["Clip1.PNGFormat.PostMultiply"] = Input {{ Value = 1, }}
\t\t\t}},
\t\t\tViewInfo = OperatorInfo {{ Pos = {{ 110, 0.0909077 }} }},
\t\t}},
"""

CORNER_TMPL = """\t\tCornerPositioner1 = CornerPositioner {
\t\t\tInputs = {
\t\t\t\tTopLeft = Input { SourceOp = "XYPath1", Source = "Value", },
\t\t\t\tTopRight = Input { SourceOp = "XYPath2", Source = "Value", },
\t\t\t\tBottomLeft = Input { SourceOp = "XYPath4", Source = "Value", },
\t\t\t\tBottomRight = Input { SourceOp = "XYPath3", Source = "Value", },
\t\t\t\tInput = Input { SourceOp = "Loader1", Source = "Output", }
\t\t\t},
\t\t\tViewInfo = OperatorInfo { Pos = { 220, 0.0909077 } },
\t\t},
"""

PATH_TMPL = """\t\tXYPath{n} = XYPath {{
\t\t\tShowKeyPoints = false,
\t\t\tDrawMode = "ModifyOnly",
\t\t\tInputs = {{
\t\t\t\tX = Input {{ SourceOp = "XYPath{n}X", Source = "Value", }},
\t\t\t\tY = Input {{ SourceOp = "XYPath{n}Y", Source = "Value", }}
\t\t\t}},
\t\t}},
"""

SPLINE_TMPL = """\t\tXYPath{n}{axis} = BezierSpline {{
\t\t\tSplineColor = {{ Red = {red}, Green = 0, Blue = 0 }},
\t\t\tCtrlWZoom = false,
\t\t\tNameSet = true,
\t\t\tKeyFrames = {{
{keys}
\t\t\t}}
\t\t}},
"""

MERGE_TMPL = """\t\tMerge1 = Merge {{
\t\t\tCtrlWZoom = false,
\t\t\tInputs = {{
\t\t\t\tBackground = Input {{ SourceOp = "MediaIn1", Source = "Output", }},
\t\t\t\tForeground = Input {{ SourceOp = "CornerPositioner1", Source = "Output", }},
\t\t\t\tApplyMode = Input {{ Value = FuID {{ "{apply_mode}" }}, }},
{blend_line}\t\t\t\tPerformDepthMerge = Input {{ Value = 0, }}
\t\t\t}},
\t\t\tViewInfo = OperatorInfo {{ Pos = {{ 330, 0.0909077 }} }},
\t\t}},
"""

CORNER_ORDER = {"TL": 1, "TR": 2, "BR": 3, "BL": 4}


def spline_keys(times, values):
    lines = ["\t\t\t\t[%d] = { %.12g, Flags = { Linear = true } }" % (int(t), v) for t, v in zip(times, values)]
    return ",\n".join(lines)


def make_comp_text(base_text, keys, overlay_first_frame, frames, apply_mode="Screen", blend=None):
    """Return the composition text with the overlay graph injected into base_text.

    apply_mode "Screen" suits a dark glass (the dark graphic background adds almost nothing); for a glass that reflects
    the bright sky use "Normal" (optionally blend=0.9): the opaque dark screen then replaces the reflection."""
    blend_line = "" if blend is None else "\t\t\t\tBlend = Input { Value = %s, },\n" % blend
    filename = overlay_first_frame.replace("/", "\\").replace("\\", "\\\\")
    blocks = [LOADER_TMPL.format(filename=filename, start=1, length=frames, last=frames - 1), CORNER_TMPL]
    for corner, n in CORNER_ORDER.items():
        k = keys[corner]
        blocks.append(PATH_TMPL.format(n=n))
        blocks.append(SPLINE_TMPL.format(n=n, axis="X", red=255, keys=spline_keys(k["t"], k["x"])))
        blocks.append(SPLINE_TMPL.format(n=n, axis="Y", red=0, keys=spline_keys(k["t"], k["y"])))
    blocks.append(MERGE_TMPL.format(apply_mode=apply_mode, blend_line=blend_line))
    marker = "\t\tMediaOut1 = Saver {"
    if marker not in base_text:
        raise ValueError("base composition has no MediaOut1 Saver block")
    head, tail = base_text.split(marker, 1)
    # MediaOut1 must read from Merge1 instead of MediaIn1
    tail = tail.replace('SourceOp = "MediaIn1"', 'SourceOp = "Merge1"', 1)
    text = head + "".join(blocks) + marker + tail
    text = re.sub(r"CurrentID = (\d+)", lambda m: "CurrentID = %d" % (int(m.group(1)) + 200), text, count=1)
    return text


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--timeline", required=True)
    ap.add_argument("--item", type=int, default=0)
    ap.add_argument("--keys", required=True)
    ap.add_argument("--overlay", required=True, help="first frame of the PNG sequence (name_0001.png)")
    ap.add_argument("--frames", type=int, required=True)
    ap.add_argument("--workdir", required=True)
    ap.add_argument("--apply-mode", default="Screen")
    a = ap.parse_args()
    import DaVinciResolveScript as dvr
    resolve = dvr.scriptapp("Resolve")
    project = resolve.GetProjectManager().GetCurrentProject()
    timeline = next(project.GetTimelineByIndex(i) for i in range(1, project.GetTimelineCount() + 1)
                    if project.GetTimelineByIndex(i).GetName() == a.timeline)
    item = timeline.GetItemListInTrack("video", 1)[a.item]
    os.makedirs(a.workdir, exist_ok=True)
    base_path = os.path.join(a.workdir, "base.comp")
    out_path = os.path.join(a.workdir, "overlay.comp")
    empty = item.AddFusionComp()
    names = item.GetFusionCompNameList()
    empty_name = names[-1]
    if not item.ExportFusionComp(base_path, len(names)):
        raise RuntimeError("could not export the base composition")
    keys = json.load(open(a.keys))
    text = make_comp_text(open(base_path, encoding="utf-8").read(), keys, a.overlay, a.frames, a.apply_mode)
    open(out_path, "w", encoding="utf-8").write(text)
    comp = item.ImportFusionComp(out_path)
    item.DeleteFusionCompByName(empty_name)
    fixed = pin_loader_range(item, a.frames)
    print(json.dumps({"imported": bool(comp), "loader_range_pinned": fixed, "comps": item.GetFusionCompNameList(), "out": out_path}))


def pin_loader_range(item, frames):
    """After ImportFusionComp Resolve stretches Loader1.GlobalIn/GlobalOut to the whole source range of the clip
    (for a clip used from source frame 350 that is -350..849), so the PNG sequence plays offset by the source start
    frame and loops. Pin it back to 0..frames-1. Verified: Loader1.SetInput('GlobalIn', 0) works on an imported comp."""
    comp = item.GetFusionCompByIndex(1)
    ld = comp.FindTool("Loader1")
    ok = ld.SetInput("GlobalIn", 0) and ld.SetInput("GlobalOut", frames - 1)
    # For an item shorter than the sequence Resolve also sets Loader1.ClipTimeStart to (sequence length - item length)
    # (clip of 300 frames -> 200), so the animation would start in the middle: reset the clip time as well.
    ok = ld.SetInput("ClipTimeStart", 0) and ld.SetInput("ClipTimeEnd", frames - 1) and ok
    return bool(ok)


if __name__ == "__main__":
    main()
