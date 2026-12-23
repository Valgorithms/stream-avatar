"""Steadying. Slow movement is smoothed hard, fast movement passes with little delay (the 1-euro method)."""
import copy
import threading

import numpy as np

from . import quat as Q


class OneEuro:
    """Works on a whole array at once. trust (0..1 per row) smooths doubtful points more."""

    def __init__(self, cutoff=1.2, beta=0.6, dcut=1.0):
        self.cutoff, self.beta, self.dcut, self.x, self.dx, self.t = cutoff, beta, dcut, None, None, None

    def reset(self):
        self.x = None

    def __call__(self, x, t, trust=None):
        x = np.asarray(x, float)
        if self.x is None or t - self.t > 0.6 or t <= self.t:
            self.x, self.dx, self.t = x.copy(), np.zeros_like(x), t
            return x.copy()
        dt, self.t = t - self.t, t
        a = 1 / (1 + 1 / (2 * np.pi * self.dcut * dt))
        self.dx += a * ((x - self.x) / dt - self.dx)
        speed = np.linalg.norm(self.dx, axis=-1, keepdims=True) if x.ndim > 1 else np.abs(self.dx)
        fc = self.cutoff + self.beta * speed
        if trust is not None:
            fc = fc * (0.15 + 0.85 * np.asarray(trust)[..., None])
        a = 1 / (1 + 1 / (2 * np.pi * fc * dt))
        self.x = self.x + a * (x - self.x)
        return self.x.copy()


class Gate:
    """On/off with a dead band and a hold, so a part doesn't flicker in and out at the edge of the picture."""

    def __init__(self, on=0.6, off=0.35, hold=0.25):
        self.on, self.off, self.hold, self.state, self.last = on, off, hold, False, -1e9

    def __call__(self, v, t):
        if v >= (self.off if self.state else self.on):
            self.state, self.last = True, t
        elif self.state and t - self.last > self.hold:
            self.state = False
        return self.state


class Settle:
    """Takes the snap out of a camera's corrections. When a picture suddenly shows an arm somewhere else, much further on than it
    was moving, the avatar swings there within about a third of a second. Ordinary movement passes through untouched and on time.

    It works on the bones' turns in the room. An elbow that starts to bend another way turns the upper arm about itself and the
    forearm back again, which would look like two jumps if each were taken by itself.

    Call it with each new pose. While `busy`, `more` carries the swing on between the camera's pictures, which come too seldom
    on a slow computer to swing smoothly."""
    TIME = 0.07

    def __init__(self):
        from .motion import _LINK, BONES, PARENT
        self.names = [b for b in BONES if b in _LINK]
        self.up = np.array([self.names.index(PARENT[b]) if PARENT.get(b) in self.names else -1 for b in self.names])
        self.t, self.at, self.m, self.local, self.sets, self.there, self.busy, self.lock = None, None, None, None, {}, [], False, threading.Lock()

    def __call__(self, m, now=None):
        """now: the time to swing on to; left out, the pose's own."""
        with self.lock:
            dt = 1.0 if self.t is None else m.t - self.t
            if dt <= 0:
                return m
            self.t, now = m.t, m.t if now is None else now
            if dt > 0.5 or self.local is None:
                self.sets, self.local = {}, np.tile((0.0, 0.0, 0.0, 1.0), (len(self.names), 1))
            self._on(now)
            self.there = [i for i, b in enumerate(self.names) if b in m.bones]
            if self.there:
                local = self.local.copy()  # a part that isn't seen keeps its last turn, for when it comes back
                local[self.there] = [m.bones[self.names[i]] for i in self.there]
                room = np.empty_like(local)
                for i, u in enumerate(self.up):
                    room[i] = local[i] if u < 0 else Q.mul(room[u], local[i])
                self._see('bones', room, dt, True)
                self.local = local
            if m.joints is not None:
                self._see(tuple(m.joints), np.array([*m.joints.values()]), dt, False)
            self.m = m
            return self._shown()

    def more(self, now):
        """The newest pose with the swing carried on, or None when there is nothing to do."""
        with self.lock:
            if not self.busy or self.m is None:
                return None
            self._on(now)
            return self._shown()

    def forget(self):
        """Nobody is there any more."""
        with self.lock:
            self.m, self.busy = None, False

    def _on(self, now):
        """What is left of earlier corrections dies away like a door closer: it starts gently and never swings past."""
        dt = 0.0 if self.at is None else min(0.05, max(0.0, now - self.at))  # after a hold-up it goes on from where it was, as nobody saw the part in between
        self.at = now
        k = np.exp(-dt / self.TIME)
        for s in self.sets.values():
            a = s['v'] + s['x'] / self.TIME
            s['x'], s['v'] = (s['x'] + a * dt) * k, (s['v'] - a * dt / self.TIME) * k
            s['x'][np.abs(s['x']).max(1) < 0.002] = 0.0

    def _see(self, kind, new, dt, turns):
        s = self.sets.get(kind)
        if s is None:
            self.sets[kind] = {'was': new, 'turns': turns, 'speed': np.zeros(len(new)), 'x': np.zeros((len(new), 3)), 'v': np.zeros((len(new), 3))}
            return
        far = _away(new, s['was']) if turns else new - s['was']
        step = np.linalg.norm(far, axis=1)
        # Radians or metres. Shaky pictures look like speed, so there is a limit at what a quick throw does: 800 degrees or 6 metres a second.
        most = np.maximum(0.2 if turns else 0.06, np.minimum(2.5 * s['speed'] + (1.0 if turns else 0.3), 14.0 if turns else 6.0) * dt)
        snap = step > most
        if snap.any():
            left = _away(self._out(s), new) if turns else self._out(s) - new
            s['x'][snap], s['v'][snap] = left[snap], 0.0
        s['speed'] = s['speed'] + (np.minimum(step, most) / dt - s['speed']) * (1 - np.exp(-dt / 0.06))
        s['was'] = new

    @staticmethod
    def _out(s):
        return _turned(s['x'], s['was']) if s['turns'] else s['was'] + s['x']

    def _shown(self):
        m, s = self.m, self.sets.get('bones')
        self.busy = False
        bones, joints = m.bones, m.joints
        if s and self.there and s['x'].any():
            out, self.busy = self._out(s), True
            self.local = np.where(self.up[:, None] < 0, out, _times(out[self.up] * (-1, -1, -1, 1), out))
            bones = {**bones, **{self.names[i]: self.local[i] for i in self.there}}
        s = self.sets.get(tuple(joints)) if joints is not None else None
        if s and s['x'].any():
            joints, self.busy = dict(zip(joints, self._out(s))), True
        if self.busy:
            m = copy.copy(m)
            m.bones, m.joints = bones, joints
        return m


def _times(a, b):
    x, y, z, w = b.T
    p, q, r, s = a.T
    return np.stack([s * x + p * w + q * z - r * y, s * y - p * z + q * w + r * x, s * z + p * y - q * x + r * w, s * w - p * x - q * y - r * z], 1)


def _away(a, b):
    """The turn from b to a, as an axis times an angle, row by row."""
    d = _times(a, b * (-1, -1, -1, 1))
    d = np.where(d[:, 3:] < 0, -d, d)
    n = np.linalg.norm(d[:, :3], axis=1)
    return d[:, :3] * np.where(n > 1e-9, 2 * np.arctan2(n, d[:, 3]) / np.maximum(n, 1e-9), 2.0)[:, None]


def _turned(x, b):
    """b turned further by x."""
    n = np.linalg.norm(x, axis=1, keepdims=True)
    return _times(np.hstack([x * np.where(n > 1e-9, np.sin(n / 2) / np.maximum(n, 1e-9), 0.5), np.cos(n / 2)]), b)
