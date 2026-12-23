"""Steadying. Slow movement is smoothed hard, fast movement passes with little delay (the 1-euro method)."""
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
    forearm back again, which would look like two jumps if each were taken by itself."""
    TIME = 0.07

    def __init__(self):
        from .motion import _LINK, BONES, PARENT
        self.names = [b for b in BONES if b in _LINK]
        self.up = [self.names.index(PARENT[b]) if PARENT.get(b) in self.names else -1 for b in self.names]
        self.t, self.local, self.sets, self.usual = None, None, {}, 1 / 30

    def __call__(self, m):
        dt = 1.0 if self.t is None else m.t - self.t
        if dt <= 0:
            return m
        self.t = m.t
        if dt > 0.5 or self.local is None:
            self.sets, self.local = {}, np.tile((0.0, 0.0, 0.0, 1.0), (len(self.names), 1))
        else:
            self.usual += (min(dt, 2 * self.usual) - self.usual) * 0.1
        there = [i for i, b in enumerate(self.names) if b in m.bones]
        if there:
            local = self.local.copy()  # a part that isn't seen keeps its last turn, for when it comes back
            local[there] = [m.bones[self.names[i]] for i in there]
            room = np.empty_like(local)
            for i, u in enumerate(self.up):
                room[i] = local[i] if u < 0 else Q.mul(room[u], local[i])
            out, moved = self._go('bones', room, dt, True)
            self.local = local
            if moved:
                up = np.array(self.up)
                self.local = np.where(up[:, None] < 0, out, _times(out[up] * (-1, -1, -1, 1), out))
                m.bones = {**m.bones, **{self.names[i]: self.local[i] for i in there}}
        if m.joints is not None:
            names = tuple(m.joints)
            at, moved = self._go(names, np.array([m.joints[j] for j in names]), dt, False)
            if moved:
                m.joints = dict(zip(names, at))
        return m

    def _go(self, kind, new, dt, turns):
        """(eased values, whether anything is being eased)"""
        s = self.sets.get(kind)
        if s is None:
            self.sets[kind] = {'was': new, 'out': new, 'speed': np.zeros(len(new)), 'x': np.zeros((len(new), 3)), 'v': np.zeros((len(new), 3))}
            return new, False
        far = _away(new, s['was']) if turns else new - s['was']
        step = np.linalg.norm(far, axis=1)
        most = np.maximum(0.2 if turns else 0.06, (2.5 * s['speed'] + (1.0 if turns else 0.3)) * dt)  # radians or metres
        snap = step > most
        # What is left of earlier corrections dies away like a door closer: it starts gently and never swings past.
        # After a picture that came late it goes on from where it was, as nobody saw the part in between.
        real, dt = dt, min(dt, 1.5 * self.usual)
        k, x, v = np.exp(-dt / self.TIME), s['x'], s['v']
        a = v + x / self.TIME
        x, v = (x + a * dt) * k, (v - a * dt / self.TIME) * k
        if snap.any():
            left = _away(s['out'], new) if turns else s['out'] - new
            x[snap], v[snap] = left[snap], 0.0
        x[np.abs(x).max(1) < 0.002] = 0.0
        moved = bool(x.any())
        out = new if not moved else _turned(x, new) if turns else new + x
        s.update(was=new, out=out, x=x, v=v, speed=s['speed'] + (np.minimum(step, most) / real - s['speed']) * (1 - np.exp(-real / 0.06)))
        return out, moved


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
