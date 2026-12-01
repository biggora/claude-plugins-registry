"""Re-apply the track selection rule (fewest frames over 2 px, then max drift, then prefer the phone track) and list clips to review by eye.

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
import json, glob, shutil, subprocess, re, sys
PY = sys.executable
def pick(r):
    nb, np_ = r["bg_over2"], r["phone_over2"]
    mb, mp = max(r["bg_drift"]), max(r["phone_drift"])
    if abs(nb - np_) > 2: return "phone" if np_ < nb else "background"
    if abs(mb - mp) > 0.3: return "phone" if mp < mb else "background"
    return "phone"
changed, review = [], []
for p in sorted(glob.glob(V + r"\X*_result.json")):
    nm = p.split("\\")[-1].split("_")[0]
    r = json.load(open(p)); new = pick(r)
    sel_over = r["phone_over2"] if new == "phone" else r["bg_over2"]
    sel_max = max(r["phone_drift"] if new == "phone" else r["bg_drift"])
    r["selected_over2"], r["selected_max"] = sel_over, sel_max
    if new != r["choice"]:
        changed.append((nm, r["choice"], new))
        shutil.copy(rf"{V}\{nm}_trackP.json" if new == "phone" else rf"{V}\{nm}_track.json", rf"{V}\{nm}_track_sel.json")
        out = subprocess.run([PY, "-I", rf"{TOOLS}\stab_prepare.py", "--cfg", rf"{V}\{nm}_cfg.json", "--track", rf"{V}\{nm}_track_sel.json", "--out", rf"{V}\{nm}_prep.json",
                              "--mask-out", rf"{V}\{nm}_mask.png", "--radius", str(r["radius"]), "--mode", "auto"], capture_output=True, text=True).stdout
        sh = subprocess.run([PY, "-I", rf"{TOOLS}\estimate_shutter.py", "--cfg", rf"{V}\{nm}_cfg.json", "--track", rf"{V}\{nm}_track_sel.json"], capture_output=True, text=True).stdout
        m = re.search(r"rms ([\d.]+) px, largest jump ([\d.]+) px -> rule says (\S+)", out)
        if m: r["shake_rms"], r["shake_jump"], r["verdict"] = float(m.group(1)), float(m.group(2)), m.group(3).rstrip(";")
        m = re.search(r"median shutter angle ~(\d+) deg", sh); r["shutter_deg"] = int(m.group(1)) if m else None
        r["choice"] = new
    r["verdict"] = r.get("verdict", "").rstrip(";")
    json.dump(r, open(p, "w"), indent=1)
    if sel_over > 3 or sel_max > 4: review.append((nm, r["choice"], sel_over, sel_max, r["track_difference_px"], r["verdict"]))
print("changed", changed)
print("needs review (selected track: frames over 2px > 3 or max drift > 4):")
for x in review: print("  ", x)
