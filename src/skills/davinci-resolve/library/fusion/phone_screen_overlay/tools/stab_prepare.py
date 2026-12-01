"""Prepare the stabilize-then-overlay keys for one clip.

    python -I stab_prepare.py --cfg clip_cfg.json --track track.json --out prep.json --mask-out mask.png [--sigma 12] [--radius 27]
                              [--mode auto|stab|overlay-only]

cfg: clip, start_frame, frame_count, corners (the INSET quad tracked by track_homography.py), fit_quad_outer (glass rim quad).
track.json: output of track_homography.py (run it with "ring": 2000 in the cfg: camera motion over the whole frame).
Writes prep.json (keys for stab_overlay.make_comp_text, zoom, per-frame quads) and the rounded-corner mask PNG.
--mode overlay-only: overlay keys = the RAW tracked quad, no plate correction, zoom 1 (use with overlay_only.py / apply_overlay_only.py).
--mode stab: smoothed quad + plate correction (stab_overlay.py). --mode auto (default): decides from the track, see decide().
Prints how much shake the stabilization removes, the largest frame-corner displacement and the zoom needed to hide the edges.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np  # noqa: E402

import stab_overlay as so  # noqa: E402


# Decision rule (measured on XH2S2996/2998, 1 Dec 2026): stabilizing the plate with a CornerPositioner + zoom resamples the whole frame twice
# and costs ~30 % of the fine detail (Laplacian variance, contrast-normalised 0.90 vs 1.26), and the overlay-only result already locks to the
# glass within 0.3-0.5 px rms. So stabilization is applied only when the camera shake is bad enough to be a defect of the clip itself:
# phone path residual vs its Gaussian-smoothed path rms > 3 px, or a frame-to-frame jump of that residual > 5 px (1080p px).
# Values of this very measure: XH2S2996 rms 2.30 / jump 4.46, XH2S2998 rms 2.48 / jump 0.95 -> both stay unstabilized (thresholds are a judgement; adjust with the sharpness cost in mind).
RMS_LIMIT, STEP_LIMIT = 3.0, 5.0


def decide(P, Ps):
    dev = P.mean(1) - Ps.mean(1)
    rms = float(np.sqrt((dev ** 2).sum(1).mean()))
    jump = float(np.linalg.norm(np.diff(dev, axis=0), axis=1).max())
    return ("stab" if (rms > RMS_LIMIT or jump > STEP_LIMIT) else "overlay-only"), rms, jump


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cfg", required=True)
    ap.add_argument("--track", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--mask-out", required=True)
    ap.add_argument("--sigma", type=float, default=12.0, help="frames; keeps drift/pans slower than ~1 s, removes shake")
    ap.add_argument("--mode", choices=["auto", "stab", "overlay-only"], default="auto")
    ap.add_argument("--radius", type=float, default=27.0, help="screen corner radius in 1080p px (glass corner arc)")
    a = ap.parse_args()
    cfg = json.load(open(a.cfg, encoding="utf-8"))
    tr = json.load(open(a.track))
    W, H, n = tr["width"], tr["height"], tr["frames"]
    P = np.array([[tr["track"][k][i] for k in so.NAMES] for i in range(n)], float)
    Ps = so.smooth_quads(P, a.sigma)
    dev = np.linalg.norm(P - Ps, axis=2)
    verdict, rms, jump = decide(P, Ps)
    mode = verdict if a.mode == "auto" else a.mode
    print(f"shake of the phone path: rms {rms:.2f} px, largest jump {jump:.2f} px -> rule says {verdict}; using {mode}")
    if mode == "overlay-only":
        q0 = np.array([cfg["corners"][k] for k in so.NAMES])
        rx, ry = so.make_mask_png(a.mask_out, q0, a.radius)
        out = {"mode": mode, "frames": n, "zoom": 1.0, "mask": a.mask_out.replace("\\", "/"), "overlay": so.norm_keys(P, W, H),
               "P": P.tolist(), "radius": a.radius, "W": W, "H": H}
        json.dump(out, open(a.out, "w"))
        print(f"frames {n}: overlay keys = raw tracked quad, plate untouched; mask radii {rx:.0f}x{ry:.0f}")
        return
    Q, worst, nsim = so.plate_corners(P, Ps, W, H)
    zoom = so.needed_zoom(Q, W, H)
    q0 = np.array([cfg["corners"][k] for k in so.NAMES])
    rx, ry = so.make_mask_png(a.mask_out, q0, a.radius)
    out = {"mode": "stab", "frames": n, "zoom": zoom, "mask": a.mask_out.replace("\\", "/"), "overlay": so.norm_keys(Ps, W, H),
           "stab": so.norm_keys(Q, W, H), "Ps": Ps.tolist(), "P": P.tolist(), "sigma": a.sigma, "radius": a.radius, "W": W, "H": H}
    json.dump(out, open(a.out, "w"))
    print(f"frames {n} sigma {a.sigma}: shake removed mean {dev.mean():.2f} px, max {dev.max():.2f} px (frame {int(dev.max(1).argmax())}); "
          f"frame-corner displacement worst {worst:.1f} px, similarity fallback frames {nsim}, zoom {zoom:.4f}; mask radii {rx:.0f}x{ry:.0f}")


if __name__ == "__main__":
    main()
