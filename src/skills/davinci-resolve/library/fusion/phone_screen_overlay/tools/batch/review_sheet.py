"""Draw the tracked glass contour on 5 frames per clip: usage review_sheet.py TAG NAME [NAME ...].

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
import sys, json
sys.path.insert(0, TOOLS)
import numpy as np, cv2
import qc_overlay as qc
names = sys.argv[2:]; tag = sys.argv[1]
strips = []
for nm in names:
    cfg = json.load(open(rf"{V}\{nm}_cfg.json")); tr = json.load(open(rf"{V}\{nm}_track_sel.json"))
    n = tr["frames"]; idx = [0, n // 4, n // 2, 3 * n // 4, n - 1]
    imgs = qc.read_frames(cfg["clip"], [cfg["start_frame"] + i for i in idx])
    q0 = np.array([tr["track"][k][0] for k in qc.NAMES]); outer0 = np.array(cfg["fit_quad_outer"], float)
    Q = [outer0 + (np.array([tr["track"][k][i] for k in qc.NAMES]) - q0) for i in idx]
    allp = np.vstack(Q); x0, y0 = np.maximum(allp.min(0) - 40, 0).astype(int); x1, y1 = np.minimum(allp.max(0) + 40, [1919, 1079]).astype(int)
    tiles = []
    for im, q, i in zip(imgs, Q, idx):
        vis = im.copy(); cv2.polylines(vis, [q.astype(np.int32)], True, (0, 255, 0), 1, cv2.LINE_AA)
        c = vis[y0:y1, x0:x1]; s = 250.0 / c.shape[0]; c = cv2.resize(c, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
        cv2.putText(c, f"{nm[4:]} f{i}", (4, 16), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 255), 1, cv2.LINE_AA)
        tiles.append(c)
    w = max(t.shape[1] for t in tiles)
    strips.append(np.hstack([cv2.copyMakeBorder(t, 0, 0, 0, w - t.shape[1], cv2.BORDER_CONSTANT) for t in tiles]))
W = max(s.shape[1] for s in strips)
sheet = np.vstack([cv2.copyMakeBorder(s, 0, 4, 0, W - s.shape[1], cv2.BORDER_CONSTANT, value=(255, 255, 255)) for s in strips])
cv2.imwrite(rf"{V}\review_{tag}.jpg", sheet, [cv2.IMWRITE_JPEG_QUALITY, 88]); print(sheet.shape)
