"""Fit the glass rim on frame 0 of every clip from the old hand-measured corners (iterated), write NAME_cfg.json and review images.

Batch tool of the phone_screen_overlay skill (written 1 Dec 2026 for the 42-clip rerun). Paths come from the environment:
  V3_WORK        work folder for per-clip files (default: ./work)
  STOCKFUSION    folder with names.json and clips/NAME.json of the old pipeline (default: %USERPROFILE%\\StockFusion\\phone_screen_overlay)
  OVERLAY_TOOLS  the skill's phone_screen_overlay\\tools folder (default: the parent of this file)
Order: batch_fit_corners.py -> track_homography.py (ring 2000, and ring -45 as NAME_cfgP.json -> NAME_trackP.json, 3-4 in parallel)
       -> prepare_clip.py NAME (qc of both tracks, selection, keys, mask, shutter) -> select_tracks.py -> review_sheet.py (visual check)
       -> job json -> apply_overlay_only.py.
"""
import os as _os
_HERE = _os.path.dirname(_os.path.abspath(__file__))
TOOLS = _os.environ.get("OVERLAY_TOOLS", _os.path.dirname(_HERE))
V = _os.environ.get("V3_WORK", _os.path.join(_os.getcwd(), "work"))
SF = _os.environ.get("STOCKFUSION", _os.path.join(_os.path.expanduser("~"), "StockFusion", "phone_screen_overlay"))
import sys, json, os
sys.path.insert(0, TOOLS)
import numpy as np, cv2
import fit_edges as fe, quad_tools as qt, qc_overlay as qc

OUT = V
names = [n for n in json.load(open(SF + r"\names.json")) if n not in ("XH2S2996", "XH2S2998")]
SEARCH, STEP = 14, 0.5
report = {}
for nm in names:
    old = json.load(open(SF + rf"\clips\{nm}.json", encoding="utf-8"))
    img = qc.read_frames(old["clip"], [old["start_frame"]])[0]
    hand = np.array([old["corners"][k] for k in qc.NAMES], float)
    # the old corners are the screen's visible area, usually inside the rim: start from them
    q = hand.copy()
    hist = []
    for it in range(4):
        qn, info = fe.fit_quad(img, q, search=SEARCH, step=STEP)
        move = float(np.abs(qn - q).max())
        hist.append(round(move, 2))
        q = qn
        if move < 0.6:
            break
    offs = [max(abs(i["offset_a"]), abs(i["offset_b"])) for i in info]
    ratio = [i["score"] / max(i["mean_resp"], 1e-6) for i in info]
    outer = q
    inner = qt.inset(outer, 3.0)
    cfg = {k: old[k] for k in ("clip", "start_frame", "frame_count", "width", "height")}
    cfg["corners"] = dict(zip(qc.NAMES, [[round(float(x), 1), round(float(y), 1)] for x, y in inner]))
    cfg["fit_quad_outer"] = [[round(float(x), 1), round(float(y), 1)] for x, y in outer]
    cfg["inset_px"] = 3.0
    cfg["ring"] = 2000
    cfg["hand_corners"] = old["corners"]
    json.dump(cfg, open(OUT + rf"\{nm}_cfg.json", "w"), indent=1)
    shift = float(np.abs(outer - hand).max())
    report[nm] = {"iters": len(hist), "last_move": hist[-1], "edge_offset_at_limit": [round(o, 1) for o in offs],
                  "contrast_ratio": [round(r, 1) for r in ratio], "max_shift_from_hand_px": round(shift, 1), "start_frame": old["start_frame"], "frames": old["frame_count"]}
    # review image: whole phone, hand quad (red) and fitted outer quad (green)
    vis = img.copy()
    cv2.polylines(vis, [hand.astype(np.int32)], True, (0, 0, 255), 2, cv2.LINE_AA)
    cv2.polylines(vis, [outer.astype(np.int32)], True, (0, 255, 0), 1, cv2.LINE_AA)
    x0, y0 = np.maximum(np.minimum(outer.min(0), hand.min(0)) - 40, 0).astype(int)
    x1, y1 = np.minimum(np.maximum(outer.max(0), hand.max(0)) + 40, [1919, 1079]).astype(int)
    crop = vis[y0:y1, x0:x1]
    s = 420.0 / max(crop.shape[:2])
    crop = cv2.resize(crop, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    cv2.putText(crop, nm[4:] + f" d{shift:.0f}", (6, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2, cv2.LINE_AA)
    cv2.imwrite(OUT + rf"\fitview_{nm}.jpg", crop)
    print(nm, report[nm], flush=True)
json.dump(report, open(OUT + r"\fit_report.json", "w"), indent=1)
# contact sheets, 14 per sheet (7 x 2)
for si in range(0, len(names), 12):
    tiles = []
    for nm in names[si:si + 12]:
        t = cv2.imread(OUT + rf"\fitview_{nm}.jpg")
        c = np.zeros((420, 420, 3), np.uint8); c[:t.shape[0], :t.shape[1]] = t
        tiles.append(c)
    while len(tiles) % 4: tiles.append(np.zeros((420, 420, 3), np.uint8))
    rows = [np.hstack(tiles[i:i + 4]) for i in range(0, len(tiles), 4)]
    cv2.imwrite(OUT + rf"\sheet_fit_{si // 12 + 1}.jpg", np.vstack(rows), [cv2.IMWRITE_JPEG_QUALITY, 88])
print("sheets done")
