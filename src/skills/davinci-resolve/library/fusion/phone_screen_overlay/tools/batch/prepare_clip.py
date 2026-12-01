"""Per clip: QC both tracks (background plane and phone body) on source frames, pick the better one, keys (auto stabilization rule), mask radius, shutter angle.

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
import sys, json, subprocess, re, shutil
import numpy as np
PY = sys.executable
nm = sys.argv[1]
cfg = json.load(open(rf"{V}\{nm}_cfg.json"))
c = cfg["corners"]


def width(c):
    TL, TR, BR, BL = (np.array(c[k]) for k in ("TL", "TR", "BR", "BL"))
    return (np.linalg.norm(TR - TL) + np.linalg.norm(BR - BL)) / 2


ref = {"TL": [973.0, 192.6], "TR": [1325.7, 109.7], "BR": [1621.9, 744.5], "BL": [1250.1, 839.8]}  # XH2S2996 screen quad: glass corner radius 27 px at this size
c_short = min(width(c), np.linalg.norm(np.array(c["BL"]) - np.array(c["TL"])))
r_short = min(width(ref), np.linalg.norm(np.array(ref["BL"]) - np.array(ref["TL"])))
radius = round(27.0 * c_short / r_short, 1)


def run(args):
    return subprocess.run([PY, "-I"] + args, capture_output=True, text=True).stdout


def qc(track):
    out = run([rf"{TOOLS}\qc_overlay.py", "track", "--cfg", rf"{V}\{nm}_cfg.json", "--track", track, "--step", "10", "--search", "12"])
    m = re.search(r"change vs the first frame.*max\|\.\| \[([^\]]*)\]", out)
    drift = [float(x) for x in m.group(1).split()] if m else None
    m = re.search(r"moved > 2.0 px from frame-0 bias: (\d+)", out)
    return drift, (int(m.group(1)) if m else None), out.strip()


bg, ph = rf"{V}\{nm}_track.json", rf"{V}\{nm}_trackP.json"
dbg, nbg, tbg = qc(bg)
dph, nph, tph = qc(ph)
mb = max(dbg) if dbg else 99
mp = max(dph) if dph else 99
# difference between the two tracks themselves
a = json.load(open(bg)); b = json.load(open(ph))
n = min(a["frames"], b["frames"])
A = np.array([[a["track"][k][i] for k in ("TL", "TR", "BR", "BL")] for i in range(n)])
B = np.array([[b["track"][k][i] for k in ("TL", "TR", "BR", "BL")] for i in range(n)])
diff = float(np.linalg.norm(A - B, axis=2).max())
choice = "phone" if mp <= mb + 0.3 else "background"
shutil.copy(ph if choice == "phone" else bg, rf"{V}\{nm}_track_sel.json")
prep_out = run([rf"{TOOLS}\stab_prepare.py", "--cfg", rf"{V}\{nm}_cfg.json", "--track", rf"{V}\{nm}_track_sel.json", "--out", rf"{V}\{nm}_prep.json",
                "--mask-out", rf"{V}\{nm}_mask.png", "--radius", str(radius), "--mode", "auto"])
sh_out = run([rf"{TOOLS}\estimate_shutter.py", "--cfg", rf"{V}\{nm}_cfg.json", "--track", rf"{V}\{nm}_track_sel.json"])
res = {"radius": radius, "choice": choice, "bg_drift": dbg, "bg_over2": nbg, "phone_drift": dph, "phone_over2": nph, "track_difference_px": round(diff, 2),
       "prep": prep_out.strip(), "shutter": sh_out.strip(), "qc_bg": tbg, "qc_phone": tph}
m = re.search(r"rms ([\d.]+) px, largest jump ([\d.]+) px -> rule says (\S+)", prep_out)
if m:
    res["shake_rms"], res["shake_jump"], res["verdict"] = float(m.group(1)), float(m.group(2)), m.group(3)
m = re.search(r"median shutter angle ~(\d+) deg", sh_out)
res["shutter_deg"] = int(m.group(1)) if m else None
json.dump(res, open(rf"{V}\{nm}_result.json", "w"), indent=1)
print(nm, choice, "bg", mb, nbg, "phone", mp, nph, "diff", round(diff, 2), res.get("verdict"), res.get("shake_rms"), res.get("shake_jump"), res.get("shutter_deg"), flush=True)
