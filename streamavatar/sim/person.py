"""Somebody whose true movement is known at every moment."""
import json
import os
from collections import namedtuple

import numpy as np

from .. import quat as Q
from ..motion import _JOINT, GROUPS, relaxed
from ..trackers.body import Body

DATA = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'tests', 'data')
Truth = namedtuple('Truth', 'bones hips joints curl')  # curl: how closed the hands are, 0 to 1
ax = Q.axis


def moving(t, still=False, squat=0.0):
    """(bones, hips place) of somebody who waves, turns, leans and marches."""
    s = 0.0 if still else 1.0
    b = {k: relaxed(k) for g in GROUPS.values() for k in g}
    yaw = s * 0.35 * np.sin(0.5 * t)
    b['hips'] = Q.mul(ax((0, 1, 0), yaw), ax((0, 0, 1), s * 0.05 * np.sin(1.3 * t)))
    b['spine'] = b['chest'] = Q.mul(ax((1, 0, 0), 0.08 + s * 0.06 * np.sin(0.9 * t)), ax((0, 1, 0), s * 0.06 * np.sin(1.1 * t)))
    b['neck'] = ax((0, 1, 0), s * 0.12 * np.sin(1.7 * t))
    b['head'] = Q.mul(ax((0, 1, 0), s * 0.3 * np.sin(1.7 * t)), ax((1, 0, 0), s * 0.2 * np.sin(1.2 * t)))
    for side, k in (('left', 1), ('right', -1)):
        up = 0.9 + s * 0.6 * np.sin(1.5 * t + k)
        b[side + 'UpperArm'] = Q.mul(ax((0, 1, 0), -k * (0.4 + s * 0.4 * np.sin(1.1 * t))), ax((0, 0, 1), -k * up))
        b[side + 'LowerArm'] = ax((0, -k, 0), 0.6 + s * 0.5 * np.sin(2.1 * t + 2 * k))
        b[side + 'Hand'] = ax((0, 0, 1), s * 0.3 * np.sin(1.9 * t + k))
        a = s * 0.5 * max(0.0, np.sin(1.2 * t + (0 if k > 0 else np.pi)))  # marching
        b[side + 'UpperLeg'], b[side + 'LowerLeg'] = ax((1, 0, 0), -a), ax((1, 0, 0), 1.6 * a)
        b[side + 'Foot'] = ax((1, 0, 0), -0.6 * a)
    if squat:
        for side in ('left', 'right'):
            b[side + 'UpperLeg'], b[side + 'LowerLeg'], b[side + 'Foot'] = ax((1, 0, 0), -squat), ax((1, 0, 0), 2 * squat), ax((1, 0, 0), -squat)
    return b, np.array([s * 0.35 * np.sin(0.4 * t), 0.0, s * 0.3 * np.sin(0.3 * t)])


class Acted:
    """Moves by formula, for ever. There is no video of this one."""

    def __init__(self, height=1.75):
        self.body, self.still, self.squat, self.height = Body(height), False, 0.0, height

    def at(self, t):
        bones, xz = moving(t, self.still, self.squat)
        at = self.body.joints(bones, (xz[0], 0, xz[2]))
        hips = np.array([xz[0], -min(at[k][1] for k in ('leftToe', 'rightToe')), xz[2]])
        return Truth(bones, hips, self.body.joints(bones, hips), 0.3)


class Filmed:
    """The person in the bundled test videos. The film plays forwards, then backwards, and so on, so nothing ever jumps."""

    def __init__(self, truth=None):
        with open(truth or os.path.join(DATA, 'front.json'), encoding='utf-8') as f:
            d = json.load(f)
        F = d['frames']
        self.fps, self.n, self.camera, self.size = d['fps'], len(F), d['camera'], (d['width'], d['height'])
        self.bones = [b for b in F[0]['bones']]
        self.rest = {k: relaxed(k) for g in GROUPS.values() for k in g if k not in self.bones}
        q = np.array([[f['bones'][b] for b in self.bones] for f in F], float)
        flip = np.cumprod(np.where((q[1:] * q[:-1]).sum(-1) < 0, -1.0, 1.0), axis=0)  # one turn has two spellings; keep to the nearer one
        q[1:] *= flip[..., None]
        name = lambda b: b[:-3] + 'Toes' if b.endswith('Toe') else b
        self.q, self.joints = q, list(_JOINT)
        self.p = np.array([[f['joints'][name(_JOINT[j])] for j in self.joints] for f in F], float)
        self.curl = np.array([f['curl'] for f in F], float)
        self.height = float(np.median(self.p[:, self.joints.index('head'), 1])) / 0.905

    def place(self, t):
        """Where in the film a moment is, as a frame number with a fraction."""
        x = (t * self.fps) % (2 * (self.n - 1))
        return min(x, 2 * (self.n - 1) - x)

    def at(self, t):
        x = self.place(t)
        i = min(int(x), self.n - 2)
        k = x - i
        q = self.q[i] * (1 - k) + self.q[i + 1] * k
        q /= np.linalg.norm(q, axis=1, keepdims=True)
        p = self.p[i] * (1 - k) + self.p[i + 1] * k
        j = dict(zip(self.joints, p))
        return Truth({**self.rest, **dict(zip(self.bones, q))}, j['hips'], j, float(self.curl[i] * (1 - k) + self.curl[i + 1] * k))
