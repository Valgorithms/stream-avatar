"""Several cameras, one body. No calibration board: the cameras are lined up from your own movement.

Each camera knows left-right and up-down well and depth badly. Once the turn between two cameras is
known, each one's good directions cover the other's weak one.
"""
import threading
import time

import numpy as np

CORE = [11, 12, 13, 14, 23, 24, 25, 26, 27, 28]


def turn_between(a, b, w):
    """Rotation R with a ~ b @ R.T for two sets of points (Kabsch), and how badly they disagree in metres."""
    ca, cb = (a * w[:, None]).sum(0) / w.sum(), (b * w[:, None]).sum(0) / w.sum()
    U, _, Vt = np.linalg.svd(((b - cb) * w[:, None]).T @ (a - ca))
    d = np.sign(np.linalg.det(Vt.T @ U.T))
    R = Vt.T @ np.diag([1, 1, d]) @ U.T
    return R, float(np.sqrt((((a - ca) - (b - cb) @ R.T) ** 2).sum(1).mean()))


class Fusion:
    def __init__(self, main):
        self.main, self.last, self.pairs, self.sum, self.lock = main, {}, {}, {}, threading.Lock()
        self.error, self.used, self.seen, self.lead, self.based, self.to_main = {}, 0, {}, None, main, {}

    def add(self, name, t, body):
        """A side camera's newest body, in its own view."""
        with self.lock:
            h = self.last.setdefault(name, [])
            h.append((t, body.world.copy(), body.vis.copy()))
            del h[:-8]

    def _at(self, name, t):
        """That camera's body at time t, between its two nearest pictures."""
        h = self.last.get(name) or []
        if not h or abs(h[-1][0] - t) > 0.15:
            return None
        for (t0, w0, v0), (t1, w1, v1) in zip(h, h[1:]):
            if t0 <= t <= t1:
                k = (t - t0) / max(1e-6, t1 - t0)
                return w0 + (w1 - w0) * k, np.minimum(v0, v1)
        return h[-1][1], h[-1][2]

    def __call__(self, t, body):
        """Improve the main camera's body with the others. Changes body.world and body.vis."""
        with self.lock:
            views = [(np.eye(3), body.world, body.vis)]
            for name in self.last:
                o = self._at(name, t)
                if o is None:
                    continue
                w, v = o
                k = np.minimum(body.vis, v)[CORE]
                if k.min() > 0.6:
                    # Sum the evidence over time, so many poses settle one turn.
                    a, b = body.world[CORE], w[CORE]
                    a, b = a - a.mean(0), b - b.mean(0)
                    S, n = self.sum.get(name, (np.zeros((3, 3)), 0.0))
                    S, n = S * 0.998 + (b * k[:, None]).T @ a, n * 0.998 + 1
                    self.sum[name] = (S, n)
                    U, _, Vt = np.linalg.svd(S)
                    self.pairs[name] = Vt.T @ np.diag([1, 1, np.sign(np.linalg.det(Vt.T @ U.T))]) @ U.T
                    self.error[name] = float(np.sqrt(((a - b @ self.pairs[name].T) ** 2).sum(1).mean()))
                if name in self.pairs and self.sum[name][1] > 15:
                    views.append((self.pairs[name], w, v))
            if len(views) == 1:
                return
            # Weighted least squares: each view trusts its own depth a tenth as much as its flat directions.
            A, y = np.zeros((33, 3, 3)), np.zeros((33, 3))
            for R, w, v in views:
                W = R @ np.diag([1.0, 1.0, 0.1]) @ R.T
                k = np.clip(v, 0.02, 1) ** 2
                A += k[:, None, None] * W
                y += k[:, None] * ((w @ R.T) @ W)
            body.world = np.linalg.solve(A + np.eye(3) * 1e-6, y[:, :, None])[:, :, 0].astype(np.float32)
            body.vis = np.max([v for _, _, v in views], axis=0)
            self.used += 1

    # ---- which camera is in charge
    def leads(self, name, t, body):
        """True for the camera whose picture is solved in full. The others hand over their points."""
        with self.lock:
            now = time.monotonic()
            self.seen[name] = now
            lead = self.lead
            if lead is None or lead != name and now - self.seen.get(lead, -1e9) > 0.7:
                self.lead = lead = name
                if name != self.main:
                    self._remember()
        if name != lead:
            self.add(name, t, body)
            return False
        self._lead_changed(name)
        self(t, body)
        return True

    def _remember(self):
        """Keep the turn to the first camera, since pairs are measured from whichever camera leads."""
        if self.lead in self.pairs and self.based == self.main:
            self.to_main[self.lead] = self.pairs[self.lead].copy()

    def _lead_changed(self, name):
        with self.lock:
            if self.based != name:
                self.based, self.pairs, self.sum = name, {}, {}
                self.last.pop(name, None)

    def gone(self, name):
        """A camera lost sight of the person. True when nobody else has them."""
        with self.lock:
            self.seen.pop(name, None)
            return not any(time.monotonic() - t < 0.7 for t in self.seen.values())

    def frame(self, name):
        if name == self.main or name not in self.to_main:
            return None
        F = np.diag([1.0, -1.0, -1.0])
        return F @ self.to_main[name] @ F

    def status(self):
        out = {}
        for n, R in self.pairs.items():
            fwd = R @ np.array([0, 0, 1.0])
            out[n] = {'degrees_round': round(float(np.degrees(np.arctan2(fwd[0], fwd[2])))), 'disagreement_mm': round(self.error.get(n, 0) * 1000)}
        return out
