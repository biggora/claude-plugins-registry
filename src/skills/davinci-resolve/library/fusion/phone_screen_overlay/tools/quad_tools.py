import numpy as np


def inset(quad, d):
    """Move every edge of quad (TL,TR,BR,BL; y down) inward by d px and re-intersect."""
    q = np.asarray(quad, float)
    c = q.mean(0)
    lines = []
    for e in range(4):
        A, B = q[e], q[(e + 1) % 4]
        u = (B - A) / np.linalg.norm(B - A)
        n = np.array([-u[1], u[0]])
        if n @ (c - A) < 0:
            n = -n
        lines.append((A + n * d, u))
    out = []
    for i in range(4):
        (p1, d1), (p2, d2) = lines[(i - 1) % 4], lines[i]
        t = np.linalg.solve(np.array([d1, -d2]).T, p2 - p1)
        out.append(p1 + t[0] * d1)
    return np.array(out)
