"""Track four corners of a flat rectangle (phone display, sign, frame) through a clip.

Normalized cross-correlation (FFT) of corner patches against the first frame, fallback to the
previous frame, median-motion rescue for corners that lose the match. Needs numpy and ffmpeg.
Run with a Python that has numpy (e.g. C:\\Program Files\\Inkscape\\bin\\python.exe, flag -I):

    python -I track_corners.py --config examples/xh2s2985.json --out track.json

Config keys (analysis coordinates are in a WIDTHxHEIGHT downscaled copy of the clip):
    clip, start_frame, frame_count, width, height
    corners:        {"TL": [x, y], "TR": ..., "BR": ..., "BL": ...} anchors at frame 0, placed on the
                    straight edges of the display (measure them on a gridded zoom, see README)
    anchor_offsets: optional {"TL": [0, 60]} to anchor a patch away from a frame edge; the offset is
                    subtracted again from the result
    patch_half (48), search (36)
"""
import argparse
import json
import subprocess

import numpy as np

FFMPEG = r"C:\Portable\ffmpeg\bin\ffmpeg.exe"


def local_stats(win, th, tw):
    ii = np.pad(win, ((1, 0), (1, 0))).cumsum(0).cumsum(1)
    ii2 = np.pad(win * win, ((1, 0), (1, 0))).cumsum(0).cumsum(1)
    n = th * tw

    def box(a):
        return a[th:, tw:] - a[:-th, tw:] - a[th:, :-tw] + a[:-th, :-tw]

    s1, s2 = box(ii), box(ii2)
    return s1, np.sqrt(np.maximum(s2 - s1 * s1 / n, 1e-6))


def ncc_match(win, tpl):
    th, tw = tpl.shape
    wh, ww = win.shape
    tz = tpl - tpl.mean()
    tn = np.sqrt((tz ** 2).sum()) + 1e-9
    corr = np.fft.irfft2(np.fft.rfft2(win, s=(wh, ww)) * np.fft.rfft2(tz[::-1, ::-1], s=(wh, ww)), s=(wh, ww))[th - 1:wh, tw - 1:ww]
    _, sd = local_stats(win, th, tw)
    score = corr / (sd * tn)
    iy, ix = np.unravel_index(np.argmax(score), score.shape)
    dx = dy = 0.0
    if 0 < ix < score.shape[1] - 1:
        a, b, c = score[iy, ix - 1], score[iy, ix], score[iy, ix + 1]
        d = a - 2 * b + c
        dx = 0.5 * (a - c) / d if abs(d) > 1e-9 else 0.0
    if 0 < iy < score.shape[0] - 1:
        a, b, c = score[iy - 1, ix], score[iy, ix], score[iy + 1, ix]
        d = a - 2 * b + c
        dy = 0.5 * (a - c) / d if abs(d) > 1e-9 else 0.0
    return ix + dx, iy + dy, float(score[iy, ix])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    cfg = json.load(open(a.config, encoding="utf-8"))
    W, H = cfg.get("width", 1920), cfg.get("height", 1080)
    P, S = cfg.get("patch_half", 48), cfg.get("search", 36)
    start, count = cfg["start_frame"], cfg["frame_count"]
    offsets = {k: tuple(v) for k, v in cfg.get("anchor_offsets", {}).items()}
    corners = {k: (v[0] + offsets.get(k, (0, 0))[0], v[1] + offsets.get(k, (0, 0))[1]) for k, v in cfg["corners"].items()}

    def crop(img, cx, cy, half):
        x0 = min(max(int(round(cx)) - half, 0), W - 2 * half)
        y0 = min(max(int(round(cy)) - half, 0), H - 2 * half)
        return img[y0:y0 + 2 * half, x0:x0 + 2 * half], x0, y0

    cmd = [FFMPEG, "-hide_banner", "-loglevel", "error", "-i", cfg["clip"], "-vf",
           f"select='between(n,{start},{start + count - 1})',scale={W}:{H},format=gray",
           "-vsync", "0", "-f", "rawvideo", "-pix_fmt", "gray", "-"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE)
    refs, prev, pos = {}, {}, {}
    track = {k: [] for k in corners}
    scores = {k: [] for k in corners}
    i = 0
    while True:
        buf = proc.stdout.read(W * H)
        if len(buf) < W * H:
            break
        frame = np.frombuffer(buf, dtype=np.uint8).reshape(H, W).astype(np.float32)
        if i == 0:
            for k, (cx, cy) in corners.items():
                refs[k] = crop(frame, cx, cy, P)[0].copy()
                prev[k] = refs[k]
                pos[k] = (float(cx), float(cy))
                track[k].append(pos[k]); scores[k].append(1.0)
            i += 1
            continue
        found = {}
        for k in corners:
            px, py = pos[k]
            best = None
            for tpl in (refs[k], prev[k]):
                win, x0, y0 = crop(frame, px, py, P + S)
                fx, fy, sc = ncc_match(win, tpl)
                cand = (float(x0 + fx + P), float(y0 + fy + P), sc)
                if best is None or sc > best[2]:
                    best = cand
                if sc >= 0.8:
                    break
            found[k] = best
        moves = {k: (found[k][0] - pos[k][0], found[k][1] - pos[k][1]) for k in corners}
        good = [k for k in corners if found[k][2] >= 0.6] or list(corners)
        mdx = float(np.median([moves[k][0] for k in good]))
        mdy = float(np.median([moves[k][1] for k in good]))
        for k in corners:
            nx, ny, sc = found[k]
            if sc < 0.6 or abs(moves[k][0] - mdx) > 8 or abs(moves[k][1] - mdy) > 8:
                nx, ny = pos[k][0] + mdx, pos[k][1] + mdy
                sc = min(sc, 0.0) if sc < 0.6 else sc
            pos[k] = (nx, ny)
            track[k].append(pos[k]); scores[k].append(sc)
            prev[k] = crop(frame, nx, ny, P)[0].copy()
        i += 1
    proc.wait()
    track = {k: [(x - offsets.get(k, (0, 0))[0], y - offsets.get(k, (0, 0))[1]) for x, y in v] for k, v in track.items()}
    json.dump({"frames": i, "width": W, "height": H, "track": track, "scores": scores}, open(a.out, "w"))
    print("frames", i, "min scores", {k: round(min(v), 3) for k, v in scores.items()})


if __name__ == "__main__":
    main()
