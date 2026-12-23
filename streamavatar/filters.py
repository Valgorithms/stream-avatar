"""Steadying. Slow movement is smoothed hard, fast movement passes with little delay (the 1-euro method)."""
import numpy as np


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
