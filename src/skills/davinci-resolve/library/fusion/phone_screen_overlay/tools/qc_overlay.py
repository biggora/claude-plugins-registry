"""Quality control for the phone_screen_overlay composition (independent of the tracker that made the keys).

    python -I qc_overlay.py track  --cfg cfg.json --track track.json [--step 10] [--search 10]
    python -I qc_overlay.py output --cfg cfg.json --prep prep.json --dir frames_dir [--search 8] [--lag 1]
    python -I qc_overlay.py shake  --cfg cfg.json --prep prep.json --dir frames_dir --first 100 --last 159
    python -I qc_overlay.py fit    --cfg cfg.json --frame 0 --quad "[[x,y],...]" [--search 14]

track : fits the glass edges on SOURCE frames (fit_edges) around the tracked quad; reports per-edge error, worst frames.
output: fits the glass edges on frames rendered by Resolve (files NAME_0000.png ...) and compares with where the keys put them.
shake : background translation between consecutive source and rendered frames (phase correlation outside the screen):
        residual shake rms/max and the largest frame-to-frame step change, source vs output. This is the check for "jerky".
fit   : fits the 4 glass edges on source frame N from an initial quad (use for the frame-0 corners; look at the result on tiles).

cfg: clip, start_frame, corners (INSET quad), fit_quad_outer (glass rim quad). Frames are numbered like the tracker does.
Gate used in this project: track/output edge error within 2 px after removing the constant bias seen at frame 0
(some edges lock onto the phone body, a constant offset, which is fine); shake residual rms <= 0.6 px; step change <= 1 px.
"""
import argparse
import glob
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cv2  # noqa: E402
import numpy as np  # noqa: E402

import fit_edges as fe  # noqa: E402

FFMPEG = r"C:\Portable\ffmpeg\bin\ffmpeg.exe"
NAMES = ["TL", "TR", "BR", "BL"]


def read_frames(clip, idx, W=1920, H=1080):
    sel = "+".join(f"eq(n\\,{i})" for i in idx)
    cmd = [FFMPEG, "-hide_banner", "-loglevel", "error", "-i", clip, "-vf", f"select='{sel}',scale={W}:{H}:flags=area",
           "-vsync", "0", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"]
    raw = subprocess.run(cmd, capture_output=True).stdout
    n = len(raw) // (W * H * 3)
    return np.frombuffer(raw[:n * W * H * 3], np.uint8).reshape(n, H, W, 3)


def edge_errors(q_ref, q_fit):
    """Signed mean normal distance fit - reference for each edge (top, right, bottom, left), + = outward."""
    c = q_ref.mean(0)
    out = []
    for e in range(4):
        A, B = q_ref[e], q_ref[(e + 1) % 4]
        u = (B - A) / np.linalg.norm(B - A)
        n = np.array([-u[1], u[0]])
        if n @ (c - A) > 0:
            n = -n
        out.append(float(np.mean([(q_fit[k] - A) @ n for k in (e, (e + 1) % 4)])))
    return out


def report(rows, label):
    E = np.array([r[1] for r in rows])
    drift = E - E[0]
    print(f"{label}: frames {len(rows)}; edge order top,right,bottom,left")
    print("  error mean", np.round(E.mean(0), 2), "std", np.round(E.std(0), 2), "max|err|", np.round(np.abs(E).max(0), 2))
    print("  change vs the first frame (bias removed): max|.|", np.round(np.abs(drift).max(0), 2))
    bad = [(r[0], np.round(d, 1).tolist()) for r, d in zip(rows, drift) if np.abs(d).max() > 2.0]
    print(f"  frames where any edge moved > 2.0 px from frame-0 bias: {len(bad)}", bad[:20])


def load_cfg(path):
    return json.load(open(path, encoding="utf-8"))


def cmd_track(a):
    cfg, tr = load_cfg(a.cfg), json.load(open(a.track))
    n, start = tr["frames"], cfg["start_frame"]
    idx = list(range(0, n, a.step)) + [n - 1]
    frames = read_frames(cfg["clip"], [start + i for i in idx])
    q0 = np.array([tr["track"][k][0] for k in NAMES])
    outer0 = np.array(cfg["fit_quad_outer"], float)
    rows = []
    for k, i in enumerate(idx):
        qt = np.array([tr["track"][nm][i] for nm in NAMES])
        ref = outer0 + (qt - q0)
        qf, _ = fe.fit_quad(frames[k], ref, search=a.search, step=0.5)
        rows.append((i, edge_errors(ref, qf)))
    report(rows, "track vs edges on source frames")


def ref_quad(cfg, prep, t, lag):
    Ps = np.array(prep["Ps"] if "Ps" in prep else prep["P"])  # overlay-only prep has the raw quad P and no zoom
    inset0 = np.array([cfg["corners"][k] for k in NAMES], float)
    outer0 = np.array(cfg["fit_quad_outer"], float)
    Hm = cv2.getPerspectiveTransform(inset0.astype(np.float32), Ps[max(t - lag, 0)].astype(np.float32))
    ref = cv2.perspectiveTransform(outer0.reshape(-1, 1, 2).astype(np.float32), Hm).reshape(-1, 2)
    C = np.array([prep["W"] / 2, prep["H"] / 2])
    return C + prep.get("zoom", 1.0) * (ref - C)


def cmd_output(a):
    cfg, prep = load_cfg(a.cfg), json.load(open(a.prep))
    rows = []
    for p in sorted(glob.glob(os.path.join(a.dir, "*_[0-9][0-9][0-9][0-9].png"))):
        t = int(os.path.basename(p).split("_")[-1][:4])
        ref = ref_quad(cfg, prep, t, a.lag)
        qf, _ = fe.fit_quad(cv2.imread(p), ref, search=a.search, step=0.5)
        rows.append((t, edge_errors(ref, qf)))
    report(rows, "rendered output vs keys")


def cmd_shake(a):
    cfg, prep = load_cfg(a.cfg), json.load(open(a.prep))
    P = np.array(prep["P"])
    idx = list(range(a.first, a.last + 1))
    src = read_frames(cfg["clip"], [cfg["start_frame"] + i for i in idx])
    prefix = sorted(glob.glob(os.path.join(a.dir, "*_[0-9][0-9][0-9][0-9].png")))[0]
    prefix = os.path.basename(prefix).rsplit("_", 1)[0]
    out = [cv2.imread(os.path.join(a.dir, f"{prefix}_{i:04d}.png")) for i in idx]
    hull = np.concatenate([P[i] for i in idx])
    minx, maxx = hull[:, 0].min(), hull[:, 0].max()
    x0, x1 = (0, int(minx - 70)) if minx > 1920 - maxx else (int(maxx + 70), 1920)

    def steps(frames):
        g = [cv2.cvtColor(f, cv2.COLOR_BGR2GRAY).astype(np.float32)[:, x0:x1] for f in frames]
        win = cv2.createHanningWindow((g[0].shape[1], g[0].shape[0]), cv2.CV_32F)
        return np.array([cv2.phaseCorrelate(g[i - 1], g[i], win)[0] for i in range(1, len(g))])

    def metrics(d, label):
        path = np.vstack([[0, 0], np.cumsum(d, 0)])
        k = np.exp(-np.arange(-12, 13) ** 2 / (2 * 4.0 ** 2)); k /= k.sum()
        sm = np.stack([np.convolve(np.pad(path[:, c], 12, mode="reflect"), k, mode="valid") for c in range(2)], 1)
        res = np.linalg.norm((path - sm)[8:-8], axis=1)
        jerk = np.abs(np.diff(d, axis=0)).max(1)
        print(f"  {label}: residual shake rms {np.sqrt((res ** 2).mean()):.2f} px, max {res.max():.2f} px; "
              f"largest frame-to-frame step change {jerk.max():.2f} px at frame {idx[1 + int(jerk.argmax())]}")

    print(f"shake over frames {a.first}-{a.last}, background ROI x {x0}-{x1}")
    metrics(steps(src), "source")
    metrics(steps(out), "output")


def cmd_fit(a):
    cfg = load_cfg(a.cfg)
    img = read_frames(cfg["clip"], [cfg["start_frame"] + a.frame])[0]
    q, info = fe.fit_quad(img, json.loads(a.quad), search=a.search, step=1.0)
    print("quad", np.round(q, 1).tolist())
    for k, e in zip(["top", "right", "bottom", "left"], info):
        print(" ", k, {x: round(y, 2) for x, y in e.items()})
    print("Offsets at the search limit mean the fit has not converged or locks onto another line: re-run from this quad and LOOK at tiles.")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn in (("track", cmd_track), ("output", cmd_output), ("shake", cmd_shake), ("fit", cmd_fit)):
        p = sub.add_parser(name)
        p.add_argument("--cfg", required=True)
        p.add_argument("--track")
        p.add_argument("--prep")
        p.add_argument("--dir")
        p.add_argument("--step", type=int, default=10)
        p.add_argument("--search", type=float, default=10)
        p.add_argument("--lag", type=int, default=1)
        p.add_argument("--first", type=int, default=0)
        p.add_argument("--last", type=int, default=59)
        p.add_argument("--frame", type=int, default=0)
        p.add_argument("--quad")
        p.set_defaults(fn=fn)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
