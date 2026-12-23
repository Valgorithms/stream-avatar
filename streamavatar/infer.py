"""Fills in what the camera can't see, and keeps still what isn't really moving.

Every body part ends up as one of: seen (tracked), inferred (worked out from the parts that are seen)
or resting (nothing to go on, so a natural pose).
"""
import numpy as np

from . import quat as Q

X, Y, Z = np.eye(3)
THIGH, SHIN, HIP_OUT = 0.445, 0.445, 0.095  # shares of hip height
PARTS = {'head': range(0, 11), 'arms': range(11, 23), 'legs': range(23, 33)}


class Still:
    """A dead zone that doesn't stick. Each point is on a short leash: inside it nothing moves, beyond it the point
    follows smoothly. The leash is longer for doubtful points and for a person far away. Impossible jumps are refused."""

    def __init__(self, sizes=None):
        self.sizes, self.x, self.t, self.bad = sizes or {}, None, None, None
        self.past, self.shake, self.noise = [], [], None  # noise: metres of shake per point, over the last second or two

    def __call__(self, w, vis, t, distance):
        if self.x is None or t - self.t > 0.5 or t <= self.t:
            self.x, self.t, self.bad = w.copy(), t, np.zeros(len(w))
            self.past, self.shake, self.noise = [w.copy()], [], np.zeros(len(w))
            return w.copy()
        dt, self.t = t - self.t, t
        if len(self.past) == 2:  # what a straight line doesn't explain is shake; the median ignores short real moves
            self.shake = (self.shake + [np.linalg.norm(w - 2 * self.past[1] + self.past[0], axis=1) / 2.45])[-40:]
            if len(self.shake) % 4 == 0 or len(self.shake) == 40:
                self.noise = np.median(self.shake, axis=0)
        self.past = (self.past + [w.copy()])[-2:]
        base = np.empty(len(w))
        for k, ids in PARTS.items():
            base[list(ids)] = 0.006 * float(self.sizes.get(k, 1.0))
        r = base * (1 + 3 * (1 - np.clip(vis, 0, 1))) * np.clip(distance / 2.0, 0.5, 2.5)
        r = r + base / 0.006 * 1.3 * np.maximum(0, self.noise - 0.003)
        d = w - self.x
        n = np.linalg.norm(d, axis=1)
        jump = (n / dt > 9.0) & (n > 0.12)  # faster than a punch
        self.bad = np.where(jump, self.bad + dt, 0)
        ok = ~jump | (self.bad > 0.15)  # if it stays there, it was real
        self.bad[self.bad > 0.15] = 0
        k = np.where(ok & (n > r), (n - r) / np.maximum(n, 1e-9), 0.0)
        self.x = self.x + d * k[:, None]
        return self.x.copy()


def leg(hip, foot, toe_dir, side_axis):
    """Two-bone reach from hip to ankle with the knee forward. Returns turns of thigh, shin and foot."""
    d = foot - hip
    L = float(np.clip(np.linalg.norm(d), 0.25, THIGH + SHIN - 1e-3))
    u = Q.unit(d)
    a = np.arccos(np.clip((THIGH ** 2 + L * L - SHIN ** 2) / (2 * THIGH * L), -1, 1))
    ax = Q.unit(side_axis - u * float(side_axis @ u))
    knee = hip + Q.rot(Q.axis(ax, -a), u) * THIGH
    q_up, q_lo = Q.align(-Y, X, knee - hip, ax), Q.align(-Y, X, foot - knee, ax)
    return q_up, q_lo, Q.align(Z, Y, toe_dir, Y)


class Legs:
    """Legs for a half-body view: feet stay planted, knees bend when you duck, and a step is taken when you move away
    from your feet. Sitting keeps them resting on a chair."""

    def __init__(self, mode='auto'):
        self.mode, self.feet, self.step, self.t, self.down = mode, None, None, None, 0.0

    def __call__(self, bones, root, drop, t):
        """bones: solved upper body. root: hips over the floor (x, z) in hip heights. drop: how far the shoulders sank."""
        q = bones.get('hips', Q.ID)
        _, tw = Q.twist(q, Y)
        yaw = 2 * np.arctan2(tw[1], tw[3])
        dt = 0.0 if self.t is None else min(0.2, max(0.0, t - self.t))
        self.t = t
        if self.mode == 'sit':
            return self._sit(q)
        self.down += (float(np.clip(drop, 0, 0.6)) - self.down) * (1 - np.exp(-dt / 0.12)) if dt else 0.0
        turn = Q.axis(Y, yaw)
        here = np.array([root[0], 0.0, root[1]])
        home = {s: here + Q.rot(turn, np.array([k * HIP_OUT, 0, 0])) for s, k in (('left', 1), ('right', -1))}
        if self.feet is None:
            self.feet = {s: [home[s].copy(), yaw] for s in home}
        if self.step:
            s, t0, a, ya = self.step
            x = min(1.0, (t - t0) / 0.32)
            e = x * x * (3 - 2 * x)
            self.feet[s] = [a + (home[s] - a) * e, ya + _wrap(yaw - ya) * e]
            up = 0.09 * np.sin(np.pi * x)
            if x >= 1:
                self.step = None
        else:
            s, up = None, 0.0
            off = {k: float(np.linalg.norm(home[k] - self.feet[k][0])) + 0.35 * abs(_wrap(yaw - self.feet[k][1])) for k in home}
            k = max(off, key=off.get)
            if off[k] > 0.17:
                self.step = (k, t, self.feet[k][0].copy(), self.feet[k][1])
        out, hips = {}, here + (0, 0.05 + 0.995 * (THIGH + SHIN) - self.down, 0)
        for side, k in (('left', 1), ('right', -1)):
            p, fy = self.feet[side]
            foot = p + (0, 0.05 + (up if side == s else 0), 0)
            ft = Q.axis(Y, fy + k * 0.12)
            hip = hips + Q.rot(q, np.array([k * HIP_OUT, 0, 0]))
            a, b, c = leg(hip, foot, Q.rot(ft, Z), Q.rot(Q.axis(Y, (yaw + fy) / 2), X))
            out.update({side + 'UpperLeg': Q.mul(Q.conj(q), a), side + 'LowerLeg': Q.mul(Q.conj(a), b), side + 'Foot': Q.mul(Q.conj(b), c)})
        return out

    def _sit(self, q):
        out = {}
        for side, k in (('left', 1), ('right', -1)):
            a = Q.mul(Q.axis(Y, k * 0.12), Q.axis(X, -1.45))
            b = Q.mul(Q.axis(Y, k * 0.12), Q.axis(X, 0.05))
            out.update({side + 'UpperLeg': a, side + 'LowerLeg': Q.mul(Q.conj(a), b), side + 'Foot': Q.mul(Q.conj(b), Q.axis(Y, k * 0.15))})
        return out


def _wrap(a):
    return (a + np.pi) % (2 * np.pi) - np.pi
