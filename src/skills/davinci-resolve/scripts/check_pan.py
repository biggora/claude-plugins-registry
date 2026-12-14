"""Inspect successive frames of one directional pan. Does not modify media or Resolve."""

import argparse
import json
from itertools import groupby
from math import isfinite
from statistics import median


def intervals(steps, threshold):
    """Report inclusive ranges of transition indices. Index i means frame i -> i+1."""
    def state(step):
        if step is None:
            return "unknown"
        if abs(step) <= threshold:
            return "slow"
        return "forward" if step > 0 else "reverse"

    result = []
    first = 0
    for kind, group in groupby(steps, state):
        end = first + sum(1 for _ in group)
        if kind != "forward":
            result.append([kind, first, end - 1])
        first = end
    return result


def measure(path, direction):
    import cv2 as cv
    import numpy as np

    axis = 0 if direction in ("left", "right") else 1
    sign = -1 if direction in ("left", "up") else 1
    video = cv.VideoCapture(path)
    try:
        expected = int(video.get(cv.CAP_PROP_FRAME_COUNT))
        count = 0
        previous = None
        while True:
            ok, frame = video.read()
            if not ok:
                break
            count += 1
            h, w = frame.shape[:2]
            scale = min(1.0, 1920 / w)
            if scale < 1:
                frame = cv.resize(frame, None, fx=scale, fy=scale, interpolation=cv.INTER_AREA)
            gray = cv.cvtColor(frame, cv.COLOR_BGR2GRAY)
            height, width = gray.shape
            # Keep the central subject, excluding most foreground and frame edges.
            current = gray[height // 6:5 * height // 6, width // 4:3 * width // 4]
            if previous is not None:
                points = cv.goodFeaturesToTrack(previous, 380, 0.001, 18, blockSize=9)
                step = None
                if points is not None:
                    tracked, status, error = cv.calcOpticalFlowPyrLK(
                        previous, current, points, None, winSize=(41, 41), maxLevel=2
                    )
                    good = (status[:, 0] == 1) & (error[:, 0] < 10)
                    if good.sum() >= 10:
                        delta = (tracked - points)[good, 0, axis]
                        ratio = (w / width, h / height)[axis]
                        step = float(np.median(delta)) * ratio * sign
                        if not isfinite(step):
                            step = None
                yield step
            previous = current
    finally:
        video.release()
    if previous is None:
        raise ValueError(f"Cannot decode {path}")
    if expected > 0 and expected != count:
        raise ValueError(f"Decoded {count} frames, metadata reports {expected}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file")
    parser.add_argument("direction", choices=["left", "right", "up", "down"],
                        help="Expected movement of the image, in screen coordinates")
    parser.add_argument("--threshold", type=float, required=True, help="Slow motion limit in source pixels/frame")
    parser.add_argument("--steps", action="store_true", help="Include every signed displacement")
    args = parser.parse_args()
    if not isfinite(args.threshold) or args.threshold < 0:
        parser.error("Use a nonnegative finite threshold")
    steps = list(measure(args.file, args.direction))
    if not steps:
        parser.error("At least two frames are required")
    valid = sorted(x for x in steps if x is not None)
    report = {"file": args.file, "frames": len(steps) + 1, "direction": args.direction,
              "threshold": args.threshold, "flags": intervals(steps, args.threshold)}
    if valid:
        report["min_median_max_px"] = [valid[0], median(valid), valid[-1]]
    if args.steps:
        report["steps_px"] = steps
    print(json.dumps(report, allow_nan=False))


if __name__ == "__main__":
    main()
