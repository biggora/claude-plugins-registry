"""Overlay-only composition for a phone screen (default for clips that do not need stabilization).

Graph:  MediaIn1 (untouched) ------------------------------------> Merge1 -> MediaOut1
        Loader1 + MaskLd --(Merge In)--> CornerPositioner1 (keys = raw tracked quad) -> Merge1 (Screen or Normal + Alpha Gain)

The plate is NOT resampled (a stabilizing CornerPositioner + zoom costs ~30 % of the fine detail, measured). The overlay follows the
real phone, so the camera shake stays natural. Optional motion blur on the overlay (CornerPositioner1) matches the plate's own blur:
use `estimate_shutter.py` for the angle, 180 deg from the tutorial is far too much for a clip shot at 1/250 s.
Pure functions, no Resolve import.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stab_overlay as so  # noqa: E402
import charge_layer as cl  # noqa: E402


def make_comp_text(base_text, overlay_keys, overlay_first_frame, mask_png, frames, apply_mode="Screen", alpha_gain=None,
                   motion_blur=False, shutter=35.0, mb_quality=4, charge=None):
    """charge: None = the PNG sequence at overlay_first_frame is a complete animation (old full layer); {"percent": 63, "time_minutes": None}
    = overlay_first_frame is the BASE sequence (assets/charging_screen_anim.py --layer base) and the percent-dependent parts are live nodes
    (charge_layer.py): ChargeSettings has the Percent slider, PctText/TimeText/ArcMask/BattMask follow it.
    overlay_keys: so.norm_keys(P, W, H) of the RAW tracked quad. apply_mode "Screen" keeps the glass reflections on top of the
    graphic; "Normal" with alpha_gain < 1 (e.g. 0.9) lets part of the reflections through; Normal with alpha_gain None is opaque."""
    shift = so.KEY_SHIFT
    overlay_keys = {k: dict(v, t=[t + shift for t in v["t"]]) for k, v in overlay_keys.items()}
    gain_line = "" if alpha_gain is None else "\t\t\t\tGain = Input { Value = %g, },\n" % alpha_gain
    ov_paths, ov_names = so._paths("OvPath", overlay_keys)
    cp = so._cp("CornerPositioner1", ov_names, "MaskedOverlay", 220)
    if motion_blur:
        head_cp = "\t\tCornerPositioner1 = CornerPositioner {\n\t\t\tInputs = {\n"
        extra = ("\t\t\t\tMotionBlur = Input { Value = 1, },\n\t\t\t\tQuality = Input { Value = %d, },\n"
                 "\t\t\t\tShutterAngle = Input { Value = %g, },\n" % (mb_quality, shutter))
        if head_cp not in cp:
            raise ValueError("CornerPositioner1 block layout changed")
        cp = cp.replace(head_cp, head_cp + extra, 1)
    blocks = [
        so._loader("Loader1", overlay_first_frame, 1, frames, frames - 1, 0, 110),
        so._loader("MaskLd", mask_png, 0, 1, frames - 1, 1, 110),
        (cl.make_blocks(charge["percent"], charge.get("time_minutes")) + cl._merge("OverlayMix", "Loader1", "ChargeStretched")) if charge else "",
        """\t\tMaskedOverlay = Merge {
\t\t\tInputs = {
\t\t\t\tBackground = Input { SourceOp = "MaskLd", Source = "Output", },
\t\t\t\tForeground = Input { SourceOp = "{FG}", Source = "Output", },
\t\t\t\tOperator = Input { Value = FuID { "In" }, },
\t\t\t\tPerformDepthMerge = Input { Value = 0, }
\t\t\t},
\t\t},
""".replace("{FG}", "OverlayMix" if charge else "Loader1"),
        ov_paths, cp,
        f"""\t\tMerge1 = Merge {{
\t\t\tCtrlWZoom = false,
\t\t\tInputs = {{
\t\t\t\tBackground = Input {{ SourceOp = "MediaIn1", Source = "Output", }},
\t\t\t\tForeground = Input {{ SourceOp = "CornerPositioner1", Source = "Output", }},
\t\t\t\tApplyMode = Input {{ Value = FuID {{ "{apply_mode}" }}, }},
{gain_line}\t\t\t\tPerformDepthMerge = Input {{ Value = 0, }}
\t\t\t}},
\t\t\tViewInfo = OperatorInfo {{ Pos = {{ 330, 0.0909077 }} }},
\t\t}},
""",
    ]
    marker = "\t\tMediaOut1 = Saver {"
    if marker not in base_text:
        raise ValueError("base composition has no MediaOut1 Saver block")
    head, tail = base_text.split(marker, 1)
    tail = tail.replace('SourceOp = "MediaIn1"', 'SourceOp = "Merge1"', 1)
    text = head + "".join(blocks) + marker + tail
    return re.sub(r"CurrentID = (\d+)", lambda m: "CurrentID = %d" % (int(m.group(1)) + 400), text, count=1)
