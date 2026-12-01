"""Fit the four straight edges of a screen quad to the strongest edge near an initial guess (independent QC of overlay placement).

fit_quad(img_bgr_1080, quad_init, search=20) -> (quad_fit[4,2], info)
  Each edge A->B is moved by (d1, d2) px along its normal at both ends (grid search); score = mean |image gradient . normal|
  over the middle 70 % of the edge (corner arcs ignored). Quad corners are intersections of the fitted lines.
"""
import numpy as np
import cv2


def grad_maps(img_bgr):
    g = cv2.GaussianBlur(img_bgr.astype(np.float32), (0, 0), 1.2)
    gx = cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3).sum(2)  # sum over channels keeps sign: bright|dark transitions of same polarity add
    gy = cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3).sum(2)
    return gx, gy


def sample(m, pts):
    return cv2.remap(m, pts[:, 0].astype(np.float32).reshape(1, -1), pts[:, 1].astype(np.float32).reshape(1, -1),
                     cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE).ravel()


def inter(l1, l2):
    (p1, d1), (p2, d2) = l1, l2
    A = np.array([d1, -d2]).T
    t = np.linalg.solve(A, p2 - p1)
    return p1 + t[0] * d1


def fit_quad(img, quad, search=20, step=1.0, frac=(0.15, 0.85), polarity=None, n=60):
    quad = np.asarray(quad, float)
    gx, gy = grad_maps(img)
    lines, info = [], []
    for e in range(4):
        A, B = quad[e], quad[(e + 1) % 4]
        d = B - A
        L = np.linalg.norm(d)
        u = d / L
        nrm = np.array([-u[1], u[0]])  # for TL->TR (u=+x) this is -y (up). Sign irrelevant: we use |g.n| or polarity
        s = np.linspace(frac[0], frac[1], n)
        base = A[None] + s[:, None] * d[None]
        best = None
        offs = np.arange(-search, search + 1e-9, step)
        # precompute response for every integer offset at every sample (shift each sample along the normal independently)
        resp = np.empty((len(offs), n), np.float32)
        for k, o in enumerate(offs):
            P = base + o * nrm[None]
            resp[k] = sample(gx, P) * nrm[0] + sample(gy, P) * nrm[1]
        if polarity is not None:
            resp = resp * polarity[e]
            resp = np.maximum(resp, 0)
        else:
            resp = np.abs(resp)
        for i1, o1 in enumerate(offs):
            for i2, o2 in enumerate(offs):
                # linear offset ramp from o1 (at s=frac0) to o2 (at s=frac1)
                oo = o1 + (o2 - o1) * (s - frac[0]) / (frac[1] - frac[0])
                idx = np.clip(np.round((oo + search) / step).astype(int), 0, len(offs) - 1)
                sc = resp[idx, np.arange(n)].mean()
                if best is None or sc > best[0]:
                    best = (sc, o1, o2)
        sc, o1, o2 = best
        # line through the two end points shifted by o1 at s=frac0 and o2 at s=frac1
        p0 = A + frac[0] * d + o1 * nrm
        p1 = A + frac[1] * d + o2 * nrm
        lines.append((p0, (p1 - p0) / np.linalg.norm(p1 - p0)))
        info.append({"offset_a": float(o1), "offset_b": float(o2), "score": float(sc), "mean_resp": float(resp.mean())})
    out = np.array([inter(lines[(i - 1) % 4], lines[i]) for i in range(4)])  # corner i = edge (i-1) ∩ edge i
    return out, info
