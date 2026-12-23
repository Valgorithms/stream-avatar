"""Lines SteamVR's space up with the camera's, from the head, hands and trackers that both see. It runs all the time:
the turn and shift between the spaces, how late the camera's pictures are, how big the camera thinks you are, and
which source disagrees with the rest. Nothing here moves the avatar by itself; `Align.step` lets a correction in slowly.
"""
from collections import deque

import numpy as np

from .. import quat as Q

Y = np.array([0.0, 1.0, 0.0])
LAGS = np.arange(-0.05, 0.36, 0.02)


def turn(a):
    return Q.axis(Y, a)


def yaw_of(q):
    """Which way something faces, seen from above."""
    f = Q.rot(q, (0.0, 0.0, 1.0))
    return float(np.arctan2(f[0], f[2]))


def wrap(a):
    return (a + np.pi) % (2 * np.pi) - np.pi


def spin(theta, p):
    c, s = np.cos(theta), np.sin(theta)
    p = np.asarray(p, float)
    return np.stack([c * p[..., 0] + s * p[..., 2], p[..., 1], -s * p[..., 0] + c * p[..., 2]], -1)


def fit(a, b, w, who, yaws=(), rounds=8):
    """Turn about the vertical and shift that take b onto a. who: source number of each pair; a source that disagrees with
    the others is left out by itself. yaws: how far the same thing's facing differs between the two, as extra evidence.
    Returns (turn, shift, typical distance for each source, usual distance), or None when there is too little to go by."""
    n = int(who.max()) + 1
    gate, soft, th = np.ones(n), np.ones(len(a)), 0.0
    d = np.array([np.angle(np.exp(1j * np.asarray(yaws)).mean())]) if len(yaws) else ()
    for _ in range(rounds):
        k = w * soft * gate[who]
        if k.sum() < 1e-6:
            return None
        ca, cb = (a * k[:, None]).sum(0) / k.sum(), (b * k[:, None]).sum(0) / k.sum()
        p, q = a - ca, b - cb
        c, s = (k * (p[:, 0] * q[:, 0] + p[:, 2] * q[:, 2])).sum() / k.sum(), (k * (p[:, 0] * q[:, 2] - p[:, 2] * q[:, 0])).sum() / k.sum()
        for x in d:  # worth as much as two points 30 cm apart
            c, s = c + 0.0225 * np.cos(x), s + 0.0225 * np.sin(x)
        if np.hypot(c, s) < 0.004:
            return None
        th = float(np.arctan2(s, c))
        T = ca - spin(th, cb)
        r = np.linalg.norm((a - spin(th, b) - T) * (1, 0.5, 1), axis=1)
        mid = np.array([np.median(r[who == i]) if (who == i).any() else np.nan for i in range(n)])
        usual = float(np.nanmedian(mid))
        if np.isfinite(mid).sum() > 2:
            gate = np.where(np.nan_to_num(mid, nan=9.0) > max(0.18, 2.5 * usual), 0.0, 1.0)
        soft = np.minimum(1.0, 0.1 / np.maximum(r, 1e-6))
    return th, T, mid, usual


class Align:
    def __init__(self):
        self.pairs, self.names = deque(maxlen=160), []
        self.want, self.now, self.good = None, None, False  # (turn, shift): SteamVR's raw space to the room the camera sees
        self.off, self.usual, self.lag, self.lag_sure, self.scale, self.sizes = {}, None, 0.06, False, 1.0, deque(maxlen=120)

    def start(self, head_p, head_q, floor):
        """Before any camera has helped: you stand in the middle and look ahead."""
        th = -yaw_of(head_q)
        self.want = self.now = (th, np.array([0.0, floor, 0.0]) - spin(th, head_p) * (1, 0, 1))

    def floor(self, y):
        for k in ('want', 'now'):
            v = getattr(self, k)
            if v:
                v[1][1] = y

    def add(self, pairs, dyaw):
        """pairs: {role: (place the camera saw, place in SteamVR, trust)}, taken at the same moment."""
        self.pairs.append((pairs, dyaw))

    def size(self, seen, true):
        """How tall the camera thinks you stand, against the headset's height over the floor."""
        if seen > 1.0 and true > 1.0:
            self.sizes.append(true / seen)
            if len(self.sizes) >= 30:
                self.scale += 0.05 * (float(np.clip(np.median(self.sizes), 0.75, 1.3)) - self.scale)

    def solve(self, y):
        if len(self.pairs) < 12:
            return False
        names = sorted({r for p, _ in self.pairs for r in p})
        rows = [(names.index(r), *v) for p, _ in self.pairs for r, v in p.items()]
        if not rows:
            return False
        got = fit(np.array([r[1] for r in rows]), np.array([r[2] for r in rows]), np.array([r[3] for r in rows], float), np.array([r[0] for r in rows]), [d for _, d in self.pairs if d is not None])
        if got is None:
            return False
        th, T, mid, usual = got
        self.off, self.usual = {n: float(m) for n, m in zip(names, mid)}, usual
        if usual > 0.3:  # nothing fits together, so nothing is believed
            return False
        T[1] = y
        self.want, self.good = (th, T), True
        return True

    def step(self, dt, about, loose):
        """Let the correction in around the place where you are. loose: nothing that shows depends on it, so take it at once."""
        if self.want is None:
            return
        if self.now is None or loose:
            self.now = (self.want[0], self.want[1].copy())
            return
        at, to = self.room(about), spin(self.want[0], about) + self.want[1]
        dth, dp = wrap(self.want[0] - self.now[0]), to - at
        k = 1 - np.exp(-dt / 2.5)
        th = self.now[0] + np.clip(dth * k, -0.45 * dt, 0.45 * dt)
        step = dp * k
        n = np.linalg.norm(step)
        at = at + step * min(1.0, 0.35 * dt / max(n, 1e-9))
        self.now = (th, at - spin(th, about))

    def room(self, p):
        return spin(self.now[0], p) + self.now[1]

    def turned(self, q):
        return Q.mul(turn(self.now[0]), q)

    def raw(self, p, q):
        """From the room back into SteamVR's raw space, for the trackers we make there."""
        th, T = self.now
        return spin(-th, np.asarray(p, float) - T), Q.mul(turn(-th), q)

    def late(self, tracks):
        """How many seconds the camera's picture is behind the devices, from when both see the same movement up, down and
        sideways (a camera's depth is too rough). tracks: [(camera times, places, device times, places)]."""
        if not self.good:
            return False
        a, B = [], []
        for t, p, td, pd in tracks:
            j = np.minimum(np.searchsorted(t, t + 0.12), len(t) - 1)
            ok = (t[j] - t > 0.08) & (t[j] - t < 0.25) & (t - 0.4 > td[0]) & (t[j] < td[-1])
            if ok.sum() < 40:
                continue
            step, room = (t[j] - t)[ok, None], spin(self.want[0], pd)
            v = ((p[j] - p)[ok] / step)[:, :2]
            if v.std(0).max() < 0.08:
                continue
            at = lambda x: np.stack([np.interp(x, td, room[:, i]) for i in (0, 1)], 1)
            rows = [(at(t[j][ok] - L) - at(t[ok] - L)) / step for L in LAGS]
            a.append((v - v.mean(0)).ravel())
            B.append([(r - r.mean(0)).ravel() for r in rows])
        if not a:
            return False
        a = np.concatenate(a)
        score = [float(a @ b / max(1e-9, np.linalg.norm(a) * np.linalg.norm(b))) for b in (np.concatenate([x[i] for x in B]) for i in range(len(LAGS)))]
        i = int(np.argmax(score))
        if score[i] < 0.6 or i in (0, len(LAGS) - 1):
            return False
        y0, y1, y2 = score[i - 1:i + 2]
        best = float(LAGS[i] + (LAGS[1] - LAGS[0]) * 0.5 * (y0 - y2) / min(-1e-9, y0 - 2 * y1 + y2))
        self.lag = best if not self.lag_sure else self.lag + 0.3 * (best - self.lag)
        self.lag_sure = True
        return True
