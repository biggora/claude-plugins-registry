"""Stabilize-then-overlay composition for a phone screen (v2).

Graph:  MediaIn1 -> StabCP (CornerPositioner, 4 frame corners keyed per frame = plate stabilization, tracked quad -> smoothed quad)
                                \
        Loader1 + MaskLd --(Merge In)--> CornerPositioner1 (overlay on the SMOOTHED quad) --> Merge1 -> Transform1 (zoom) -> MediaOut1

All keys are written per frame (linear). Pure functions, no Resolve import.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import charge_layer as cl  # noqa: E402
try:
    import numpy as np
    import cv2
except ImportError:  # the Resolve-side runner has no numpy; comp text building needs neither
    np = cv2 = None

NAMES = ["TL", "TR", "BR", "BL"]
CORNER_IDX = {"TL": 1, "TR": 2, "BR": 3, "BL": 4}


def smooth_quads(P, sigma):
    """P[n,4,2] -> Gaussian-smoothed along time with odd reflection (keeps the slope at both ends)."""
    n = P.shape[0]
    r = int(max(3, round(4 * sigma)))
    x = np.arange(-r, r + 1)
    g = np.exp(-x ** 2 / (2 * sigma ** 2)); g /= g.sum()
    out = np.empty_like(P)
    for c in range(4):
        for ax in range(2):
            v = P[:, c, ax]
            lo = 2 * v[0] - v[1:r + 1][::-1]
            hi = 2 * v[-1] - v[-r - 1:-1][::-1]
            out[:, c, ax] = np.convolve(np.concatenate([lo, v, hi]), g, mode="valid")
    return out


def plate_corners(P, Ps, W, H, max_disp=30.0):
    """Per-frame image of the four frame corners under the homography tracked quad -> smoothed quad.
    Falls back to a similarity if the homography moves a frame corner by more than max_disp px."""
    F = np.array([[0, 0], [W, 0], [W, H], [0, H]], np.float32)
    out = np.empty((len(P), 4, 2))
    worst = 0.0
    used_sim = 0
    for t in range(len(P)):
        Hm = cv2.getPerspectiveTransform(P[t].astype(np.float32), Ps[t].astype(np.float32))
        Fp = cv2.perspectiveTransform(F.reshape(-1, 1, 2), Hm).reshape(-1, 2)
        d = np.abs(Fp - F).max()
        if d > max_disp:
            M, _ = cv2.estimateAffinePartial2D(P[t].astype(np.float32), Ps[t].astype(np.float32), method=cv2.LMEDS)
            Fp = (F @ M[:, :2].T) + M[:, 2]
            d = np.abs(Fp - F).max()
            used_sim += 1
        worst = max(worst, d)
        out[t] = Fp
    return out, worst, used_sim


def needed_zoom(Q, W, H, margin_px=1.5):
    """Smallest zoom s about the frame centre so that every stabilized frame image Q[t] still covers the whole canvas."""
    C = np.array([W / 2, H / 2])
    canvas = np.array([[0, 0], [W, 0], [W, H], [0, H]], float)

    def ok(s):
        for q in Q:
            poly = q.astype(np.float32).reshape(-1, 1, 2)
            for x in canvas:
                p = C + (x - C) / s
                # inside with margin: signed distance >= margin_px/ s
                if cv2.pointPolygonTest(poly, (float(p[0]), float(p[1])), True) < margin_px:
                    return False
        return True

    lo, hi = 1.0, 1.25
    if ok(lo):
        return 1.0
    for _ in range(30):
        mid = (lo + hi) / 2
        if ok(mid):
            hi = mid
        else:
            lo = mid
    return hi


def norm_keys(arr, W, H):
    """arr[n,4,2] px (y down) -> {name: {'t','x','y'}} normalized, y up, every frame."""
    n = arr.shape[0]
    t = list(range(n))
    return {nm: {"t": t, "x": [float(arr[i, k, 0] / W) for i in t], "y": [float(1.0 - arr[i, k, 1] / H) for i in t]}
            for k, nm in enumerate(NAMES)}


# ---------------------------------------------------------------- comp text
def _loader(name, filename, start, length, last, loop, pos):
    fn = filename.replace("/", "\\").replace("\\", "\\\\")
    return f"""\t\t{name} = Loader {{
\t\t\tClips = {{
\t\t\t\tClip {{
\t\t\t\t\tID = "Clip1",
\t\t\t\t\tFilename = "{fn}",
\t\t\t\t\tFormatID = "PNGFormat",
\t\t\t\t\tStartFrame = {start},
\t\t\t\t\tLength = {length},
\t\t\t\t\tLengthSetManually = true,
\t\t\t\t\tTrimIn = 0,
\t\t\t\t\tTrimOut = {length - 1},
\t\t\t\t\tExtendFirst = 0,
\t\t\t\t\tExtendLast = 0,
\t\t\t\t\tLoop = {loop},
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
\t\t\tViewInfo = OperatorInfo {{ Pos = {{ {pos}, 0.0909077 }} }},
\t\t}},
"""


def _cp(name, paths, input_op, pos):
    return f"""\t\t{name} = CornerPositioner {{
\t\t\tInputs = {{
\t\t\t\tTopLeft = Input {{ SourceOp = "{paths['TL']}", Source = "Value", }},
\t\t\t\tTopRight = Input {{ SourceOp = "{paths['TR']}", Source = "Value", }},
\t\t\t\tBottomLeft = Input {{ SourceOp = "{paths['BL']}", Source = "Value", }},
\t\t\t\tBottomRight = Input {{ SourceOp = "{paths['BR']}", Source = "Value", }},
\t\t\t\tInput = Input {{ SourceOp = "{input_op}", Source = "Output", }}
\t\t\t}},
\t\t\tViewInfo = OperatorInfo {{ Pos = {{ {pos}, 0.0909077 }} }},
\t\t}},
"""


def _mb(cp_text, motion_blur, shutter, quality):
    if not motion_blur:
        return cp_text
    head = "\t\tCornerPositioner1 = CornerPositioner {\n\t\t\tInputs = {\n"
    extra = ("\t\t\t\tMotionBlur = Input { Value = 1, },\n\t\t\t\tQuality = Input { Value = %d, },\n"
             "\t\t\t\tShutterAngle = Input { Value = %g, },\n" % (quality, shutter))
    if head not in cp_text:
        raise ValueError("CornerPositioner1 block layout changed")
    return cp_text.replace(head, head + extra, 1)


def _spline_keys(times, values):
    return ",\n".join("\t\t\t\t[%d] = { %.12g, Flags = { Linear = true } }" % (int(t), v) for t, v in zip(times, values))


def _paths(prefix, keys):
    s = []
    names = {}
    for nm in NAMES:
        p = f"{prefix}{nm}"
        names[nm] = p
        k = keys[nm]
        s.append(f"""\t\t{p} = XYPath {{
\t\t\tShowKeyPoints = false,
\t\t\tDrawMode = "ModifyOnly",
\t\t\tInputs = {{
\t\t\t\tX = Input {{ SourceOp = "{p}X", Source = "Value", }},
\t\t\t\tY = Input {{ SourceOp = "{p}Y", Source = "Value", }}
\t\t\t}},
\t\t}},
""")
        for axis, red, vals in (("X", 255, k["x"]), ("Y", 0, k["y"])):
            s.append(f"""\t\t{p}{axis} = BezierSpline {{
\t\t\tSplineColor = {{ Red = {red}, Green = 0, Blue = 0 }},
\t\t\tCtrlWZoom = false,
\t\t\tNameSet = true,
\t\t\tKeyFrames = {{
{_spline_keys(k['t'], vals)}
\t\t\t}}
\t\t}},
""")
    return "".join(s), names


KEY_SHIFT = 1  # measured: key for tracker frame k must sit at comp time k+1 (otherwise the plate lags the camera by one frame; 5 px at a jerk)


def make_comp_text(base_text, overlay_keys, stab_keys, overlay_first_frame, mask_png, frames, zoom,
                   apply_mode="Screen", blend=None, alpha_gain=None, motion_blur=False, shutter=35.0, mb_quality=4, charge=None):
    shift = KEY_SHIFT
    overlay_keys = {k: dict(v, t=[t + shift for t in v["t"]]) for k, v in overlay_keys.items()}
    stab_keys = {k: dict(v, t=[t + shift for t in v["t"]]) for k, v in stab_keys.items()}
    blend_line = "" if blend is None else "\t\t\t\tBlend = Input { Value = %s, },\n" % blend
    if alpha_gain is not None:
        blend_line += "\t\t\t\tGain = Input { Value = %g, },\n" % alpha_gain
    ov_paths, ov_names = _paths("OvPath", overlay_keys)
    st_paths, st_names = _paths("StPath", stab_keys)
    blocks = [
        _loader("Loader1", overlay_first_frame, 1, frames, frames - 1, 0, 110),
        _loader("MaskLd", mask_png, 0, 1, frames - 1, 1, 110),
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
        ov_paths, _mb(_cp("CornerPositioner1", ov_names, "MaskedOverlay", 220), motion_blur, shutter, mb_quality),
        st_paths, _cp("StabCP", st_names, "MediaIn1", 220),
        f"""\t\tMerge1 = Merge {{
\t\t\tCtrlWZoom = false,
\t\t\tInputs = {{
\t\t\t\tBackground = Input {{ SourceOp = "StabCP", Source = "Output", }},
\t\t\t\tForeground = Input {{ SourceOp = "CornerPositioner1", Source = "Output", }},
\t\t\t\tApplyMode = Input {{ Value = FuID {{ "{apply_mode}" }}, }},
{blend_line}\t\t\t\tPerformDepthMerge = Input {{ Value = 0, }}
\t\t\t}},
\t\t\tViewInfo = OperatorInfo {{ Pos = {{ 330, 0.0909077 }} }},
\t\t}},
""",
        f"""\t\tTransform1 = Transform {{
\t\t\tInputs = {{
\t\t\t\tSize = Input {{ Value = {zoom:.6f}, }},
\t\t\t\tInput = Input {{ SourceOp = "Merge1", Source = "Output", }}
\t\t\t}},
\t\t\tViewInfo = OperatorInfo {{ Pos = {{ 440, 0.0909077 }} }},
\t\t}},
""",
    ]
    marker = "\t\tMediaOut1 = Saver {"
    if marker not in base_text:
        raise ValueError("base composition has no MediaOut1 Saver block")
    head, tail = base_text.split(marker, 1)
    tail = tail.replace('SourceOp = "MediaIn1"', 'SourceOp = "Transform1"', 1)
    text = head + "".join(blocks) + marker + tail
    text = re.sub(r"CurrentID = (\d+)", lambda m: "CurrentID = %d" % (int(m.group(1)) + 400), text, count=1)
    return text


def make_mask_png(path, quad, radius, W=3840, H=2160):
    """Static rounded-rectangle alpha in overlay image space. The overlay is stretched from W x H onto the screen quad, so the
    screen-space corner radius `radius` (1080p px) becomes an ellipse (rx, ry) here."""
    q = np.asarray(quad, float)
    wq = (np.linalg.norm(q[1] - q[0]) + np.linalg.norm(q[2] - q[3])) / 2
    hq = (np.linalg.norm(q[3] - q[0]) + np.linalg.norm(q[2] - q[1])) / 2
    rx, ry = radius * W / wq, radius * H / hq
    img = np.zeros((H, W, 4), np.uint8)
    m = np.zeros((H, W), np.uint8)
    S = 4  # supersample the arcs
    big = np.zeros((H // 4 * 1, W // 4 * 1), np.uint8)
    # draw at full size with antialiasing
    cv2.rectangle(m, (int(rx), 0), (int(W - rx), H), 255, -1)
    cv2.rectangle(m, (0, int(ry)), (W, int(H - ry)), 255, -1)
    for cx, cy in ((rx, ry), (W - rx, ry), (W - rx, H - ry), (rx, H - ry)):
        cv2.ellipse(m, (int(round(cx)), int(round(cy))), (int(round(rx)), int(round(ry))), 0, 0, 360, 255, -1, cv2.LINE_AA)
    img[..., :3] = 255
    img[..., 3] = m
    cv2.imwrite(path, img)
    return rx, ry
