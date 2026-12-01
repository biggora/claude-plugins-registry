"""Turn track.json into Fusion corner keyframes (normalized, y up) for CornerPositioner/XYPath.

    python -I make_keys.py --track track.json --config examples/xh2s2985.json --out keys.json

Config keys used: insets ({"TL": [dx, dy], ...} in analysis px, applied after smoothing),
smooth_sigma (frames, default 1.5), key_step (default 2).
"""
import argparse
import json

import numpy as np

NAMES = ["TL", "TR", "BR", "BL"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--track", required=True)
    ap.add_argument("--config", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    cfg = json.load(open(a.config, encoding="utf-8"))
    tr = json.load(open(a.track))
    W, H, n = tr["width"], tr["height"], tr["frames"]
    P = np.array([[tr["track"][k][i] for k in NAMES] for i in range(n)], dtype=float)
    sig = cfg.get("smooth_sigma", 1.5)
    r = int(max(3, round(4 * sig)))
    x = np.arange(-r, r + 1)
    g = np.exp(-x ** 2 / (2 * sig ** 2)); g /= g.sum()
    Ps = np.empty_like(P)
    for c in range(4):
        for ax in range(2):
            Ps[:, c, ax] = np.convolve(np.pad(P[:, c, ax], r, mode="edge"), g, mode="valid")
    ins = cfg.get("insets", {})
    Pi = Ps + np.array([ins.get(k, [0.0, 0.0]) for k in NAMES], dtype=float)[None, :, :]
    step = cfg.get("key_step", 2)
    frames = sorted(set(list(range(0, n, step)) + [n - 1]))
    keys = {k: {"t": frames,
                "x": [float(Pi[f, i, 0] / W) for f in frames],
                "y": [float(1.0 - Pi[f, i, 1] / H) for f in frames]} for i, k in enumerate(NAMES)}
    json.dump(keys, open(a.out, "w"))
    print("keys", len(frames), "max step px:", round(float(np.abs(np.diff(Ps, axis=0)).max()), 2))


if __name__ == "__main__":
    main()
