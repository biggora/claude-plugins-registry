"""Track a flat quad (phone display lying on the ground) with a plane homography instead of four independent corner patches.

Features (Shi-Tomasi) are taken on the surface around the quad (the ground the phone lies on, same plane), followed with
pyramidal Lucas-Kanade; a frame-to-frame homography is fitted with RANSAC and accumulated; the four corners of the display
are moved with the accumulated homography. Better than track_corners.py when the camera zooms or the display edge has no
texture (dark glass against dark frame). Writes the same track.json format as track_corners.py, so make_keys.py works unchanged.

    python -I track_homography.py --config cfg.json --out track.json

Config: same keys as track_corners.py (clip, start_frame, frame_count, width, height, corners). Needs numpy + opencv
(C:\\Users\\biggora\\.claude\\tools\\resolve-env). Optional: ring (px, width of the feature band around the quad, default 260; >= 1000 = whole frame but the phone; NEGATIVE = phone mode,
features on the phone body: rim, frame, cable, margin = -ring px around the glass, glass interior excluded).
"""
import argparse
import json
import subprocess

import cv2
import numpy as np

FFMPEG = r"C:\Portable\ffmpeg\bin\ffmpeg.exe"
NAMES = ["TL", "TR", "BR", "BL"]


def band_mask(shape, quad, ring):
    m = np.zeros(shape, np.uint8)
    hull = cv2.convexHull(quad.astype(np.float32)).astype(np.int32)
    if ring < 0:
        # PHONE mode (ring = -margin): features on the phone itself, in the phone's own plane: the rim, the frame, the body, the cable.
        # The black glass interior is left out (no texture, only reflections that move with the world, not with the phone).
        cv2.fillConvexPoly(m, hull, 255)
        outer = cv2.dilate(m, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * int(-ring) + 1, 2 * int(-ring) + 1)))
        core = cv2.erode(m, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (31, 31)))
        outer[core > 0] = 0
        return outer
    if ring >= 1000:
        m[:] = 255  # whole frame: the camera motion is then estimated over the full image, so the homography stays valid far from the screen
    else:
        cv2.fillConvexPoly(m, hull, 255)
        m = cv2.dilate(m, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * ring + 1, 2 * ring + 1)))
    inner = np.zeros(shape, np.uint8)
    cv2.fillConvexPoly(inner, hull, 255)
    inner = cv2.dilate(inner, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (31, 31)))  # keep clear of the glass and its reflections
    m[inner > 0] = 0
    return m


def detect(gray, mask, n, existing=None):
    if existing is not None and len(existing):
        mask = mask.copy()
        for x, y in existing.reshape(-1, 2):
            cv2.circle(mask, (int(x), int(y)), 12, 0, -1)
    p = cv2.goodFeaturesToTrack(gray, maxCorners=n, qualityLevel=0.01, minDistance=10, mask=mask, blockSize=7)
    return p if p is not None else np.zeros((0, 1, 2), np.float32)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    cfg = json.load(open(a.config, encoding="utf-8"))
    W, H = cfg.get("width", 1920), cfg.get("height", 1080)
    start, count = cfg["start_frame"], cfg["frame_count"]
    ring = cfg.get("ring", 260)
    c0 = np.array([cfg["corners"][k] for k in NAMES], np.float32)
    cmd = [FFMPEG, "-hide_banner", "-loglevel", "error", "-i", cfg["clip"], "-vf",
           f"select='between(n,{start},{start + count - 1})',scale={W}:{H},format=gray",
           "-vsync", "0", "-f", "rawvideo", "-pix_fmt", "gray", "-"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE)
    lk = dict(winSize=(41, 41), maxLevel=5, criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 30, 0.01))
    Hcum = np.eye(3)
    prev = None
    pts = None
    track = {k: [] for k in NAMES}
    scores = {k: [] for k in NAMES}
    i = 0
    while True:
        buf = proc.stdout.read(W * H)
        if len(buf) < W * H:
            break
        gray = np.frombuffer(buf, np.uint8).reshape(H, W)
        if prev is None:
            pts = detect(gray, band_mask(gray.shape, c0, ring), 900)
            ratio = 1.0
        else:
            nxt, st, _ = cv2.calcOpticalFlowPyrLK(prev, gray, pts, None, **lk)
            back, st2, _ = cv2.calcOpticalFlowPyrLK(gray, prev, nxt, None, **lk)
            ok = (st.ravel() == 1) & (st2.ravel() == 1) & (np.linalg.norm((back - pts).reshape(-1, 2), axis=1) < 1.0)
            p0, p1 = pts[ok], nxt[ok]
            ratio = 0.0
            if len(p0) >= 12:
                Hs, inl = cv2.findHomography(p0, p1, cv2.RANSAC, 1.5)
                if Hs is not None:
                    inl = inl.ravel().astype(bool)
                    ratio = float(inl.mean())
                    Hcum = Hs @ Hcum
                    pts = p1[inl]
            if ratio == 0.0:
                pts = np.zeros((0, 1, 2), np.float32)
            if len(pts) < 880 and (len(pts) < 500 or i % 25 == 0):  # top up with fresh features around the current quad
                quad = cv2.perspectiveTransform(c0.reshape(-1, 1, 2), Hcum).reshape(-1, 2)
                new = detect(gray, band_mask(gray.shape, quad, ring), 900 - len(pts), pts)
                # fresh points need a frame-0 reference only through the accumulated homography, which we do not need: tracking is incremental
                pts = np.vstack([pts, new]) if len(pts) else new
        quad = cv2.perspectiveTransform(c0.reshape(-1, 1, 2), Hcum).reshape(-1, 2)
        for k, (x, y) in zip(NAMES, quad):
            track[k].append((float(x), float(y)))
            scores[k].append(ratio)
        prev = gray
        i += 1
    proc.wait()
    json.dump({"frames": i, "width": W, "height": H, "track": track, "scores": scores}, open(a.out, "w"))
    print("frames", i, "min inlier ratio", round(min(min(v) for v in scores.values()), 3), "features at end", len(pts))


if __name__ == "__main__":
    main()
