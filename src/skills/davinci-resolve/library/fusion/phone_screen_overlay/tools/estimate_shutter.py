"""Estimate the shutter angle the PLATE was shot with, to set Motion Blur on the overlay (CornerPositioner1.ShutterAngle).

    python -I estimate_shutter.py --cfg clip_cfg.json --track track.json [--fps 25]

Method: take frames where the phone barely moves (speed < 0.8 px/frame) and the fastest frames (speed >= 2.5 px/frame). On the background
(outside the phone) measure fine-detail energy (Laplacian variance). The loss on a fast frame vs the still frames around it is matched by
a synthetic line blur of a still frame along the phone's motion direction; blur length L px / speed px per frame * 360 = shutter angle.
Prints one estimate per fast frame and the median. XH2S2996 (Fujifilm X-H2S, 25 fps): ~35 deg (about 1/260 s); the tutorial's 180 deg
over-blurs the overlay (text sharpness 0.37 of still against 0.84 for the plate at the same frame).
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cv2  # noqa: E402
import numpy as np  # noqa: E402

import qc_overlay as qc  # noqa: E402


def line_kernel(L, ang):
    n = int(np.ceil(L)) * 2 + 3
    k = np.zeros((n, n))
    c = n // 2
    dx, dy = np.cos(ang), np.sin(ang)
    for s in np.linspace(-L / 2, L / 2, 200):
        x, y = c + s * dx, c + s * dy
        x0, y0 = int(np.floor(x)), int(np.floor(y))
        fx, fy = x - x0, y - y0
        for xx, yy, w in ((x0, y0, (1 - fx) * (1 - fy)), (x0 + 1, y0, fx * (1 - fy)), (x0, y0 + 1, (1 - fx) * fy), (x0 + 1, y0 + 1, fx * fy)):
            if 0 <= xx < n and 0 <= yy < n:
                k[yy, xx] += w
    return k / k.sum()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cfg", required=True)
    ap.add_argument("--track", required=True)
    ap.add_argument("--max-fast", type=int, default=6)
    a = ap.parse_args()
    cfg = json.load(open(a.cfg, encoding="utf-8"))
    tr = json.load(open(a.track))
    n = tr["frames"]
    P = np.array([[tr["track"][k][i] for k in qc.NAMES] for i in range(n)], float)
    sp = np.r_[0.0, np.linalg.norm(np.diff(P.mean(1), axis=0), axis=1)]
    fast = [i for i in np.argsort(-sp)[:40] if sp[i] >= 2.5][:a.max_fast]
    if not fast:
        print("no frame moves faster than 2.5 px/frame: blur cannot be measured, use a default of 35 deg or skip motion blur")
        return
    still = [i for i in range(1, n) if sp[i] < 0.8]
    sel = sorted(set(fast) | {s for f in fast for s in sorted(still, key=lambda x: abs(x - f))[:4]})
    fr = dict(zip(sel, qc.read_frames(cfg["clip"], [cfg["start_frame"] + i for i in sel])))
    H, W = next(iter(fr.values())).shape[:2]

    def bg_mask(i):
        m = np.full((H, W), 255, np.uint8)
        cv2.fillConvexPoly(m, P[i].astype(np.int32), 0)
        m = cv2.erode(m, np.ones((61, 61), np.uint8))
        m[:12] = 0; m[-12:] = 0; m[:, :12] = 0; m[:, -12:] = 0
        return m > 0

    def lv(g, m):
        return cv2.Laplacian(g, cv2.CV_64F)[m].var()

    est = []
    for f in fast:
        m = bg_mask(f)
        near = sorted(still, key=lambda x: abs(x - f))[:4]
        gray = lambda i: cv2.cvtColor(fr[i], cv2.COLOR_BGR2GRAY).astype(np.float64)
        base = np.mean([lv(gray(s), m) for s in near])
        target = lv(gray(f), m) / base
        d = P[f].mean(0) - P[f - 1].mean(0)
        ang = np.arctan2(d[1], d[0])
        g0 = gray(near[0])
        r0 = lv(g0, m)
        best = (0.0, 1.0)
        for L in np.arange(0.25, 8.01, 0.25):
            r = lv(cv2.filter2D(g0, -1, line_kernel(L, ang)), m) / r0
            if abs(r - target) < abs(best[1] - target):
                best = (L, r)
        angle = 360.0 * best[0] / sp[f]
        est.append(angle)
        print(f"frame {f}: speed {sp[f]:.2f} px, plate sharpness {target:.2f} of still -> blur {best[0]:.2f} px -> shutter ~{angle:.0f} deg")
    print(f"median shutter angle ~{np.median(est):.0f} deg (use it for CornerPositioner1.ShutterAngle; 360*fps/ (1/exposure) cross-check from the camera)")


if __name__ == "__main__":
    main()
