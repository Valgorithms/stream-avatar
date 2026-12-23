"""Compares what the app made of it with how the pretend person really moved."""
import threading
import time
from collections import deque

import numpy as np

from .. import quat as Q
from ..motion import world_turns

DIRS = {'left upper arm': ('leftUpperArm', (1, 0, 0)), 'left forearm': ('leftLowerArm', (1, 0, 0)), 'right upper arm': ('rightUpperArm', (-1, 0, 0)), 'right forearm': ('rightLowerArm', (-1, 0, 0)),
        'left thigh': ('leftUpperLeg', (0, -1, 0)), 'left shin': ('leftLowerLeg', (0, -1, 0)), 'right thigh': ('rightUpperLeg', (0, -1, 0)), 'right shin': ('rightLowerLeg', (0, -1, 0)),
        'chest': ('chest', (1, 0, 0)), 'back': ('chest', (0, 1, 0)), 'head': ('head', (0, 0, 1))}
GROUPS = {'head': ('head',), 'body': ('chest', 'back'), 'left arm': ('left upper arm', 'left forearm'), 'right arm': ('right upper arm', 'right forearm'), 'legs': ('left thigh', 'left shin', 'right thigh', 'right shin')}
NAMES = list(DIRS)
ARMS = [NAMES.index(n) for n in NAMES if 'arm' in n]
WAYS = {n: (b, np.array(d, float)) for n, (b, d) in DIRS.items()}
LAGS = np.arange(0, 0.61, 0.02)
JUMP = 14.0  # degrees between two pictures, beyond what the person really did


def ways(bones):
    W = world_turns(bones)
    return np.array([Q.rot(W[b], d) for b, d in WAYS.values()])


def apart(a, b):
    return np.degrees(np.arccos(np.clip((a * b).sum(-1), -1, 1)))


class Score:
    def __init__(self, world):
        self.world, self.lock = world, threading.Lock()
        self.pictured = lambda: 0.0  # when the camera picture was taken that the pose goes by
        self.seen, self.space, self.n = deque(maxlen=40000), deque(maxlen=8000), 0

    def take(self, m):
        """One finished pose, at the moment it goes out."""
        now = time.monotonic()
        if not m.bones:
            return
        self.n += 1
        row = now, ways(m.bones), self.pictured() or 0.0
        with self.lock:
            self.seen.append(row)
        raw = m.extra.get('to_vr')
        if raw and m.joints and self.n % 4 == 0:
            truth = self.world.person.at(self.world.time(now))
            p, q = raw(m.joints['hips'], Q.ID)
            a, b = self.world.room.raw(truth.joints['hips'])
            with self.lock:
                self.space.append((now, 100 * float(np.linalg.norm(p - a)), float(np.degrees(Q.angle(Q.mul(Q.conj(b), q))))))

    def between(self, a, b):
        """Everything measured between two moments."""
        with self.lock:
            s, g = [x for x in self.seen if a <= x[0] <= b], [x for x in self.space if a <= x[0] <= b]
        if len(s) < 10:
            return {'poses': len(s)}
        t, w = np.array([x[0] for x in s]), np.array([x[1] for x in s])
        step = 0.02
        grid = np.arange(t[0] - LAGS[-1] - step, t[-1] + 2 * step, step)
        true = np.array([ways(self.world.person.at(self.world.time(x)).bones) for x in grid])

        def at(x):
            return true[np.clip(np.round((x - grid[0]) / step).astype(int), 0, len(grid) - 1)]
        # The delay is where both movements fit best. How far one lies beside the other all the time doesn't count.
        late = [float((d - d.mean(0)).var()) for L in LAGS for d in [w[:, ARMS] - at(t - L)[:, ARMS]]]
        lag = float(LAGS[int(np.argmin(late))])
        err, live = apart(w, at(t - lag)), apart(w, at(t))
        dt = np.diff(t)
        turned = apart(w[1:], w[:-1])
        speed = np.maximum(apart(true[2:], true[:-2]) / (2 * step), 0)  # degrees a second the person really turns
        near = np.array([speed[max(0, i - 8):i + 9].max(0) for i in np.clip(np.round((t[1:] - lag - grid[0]) / step).astype(int), 0, len(speed) - 1)])
        # Between two camera pictures only corrections move on. A step at a new picture stands for all the time since the last one.
        extra = turned - near * np.maximum(dt, np.clip(np.diff([x[2] for x in s]), 0, 0.5))[:, None]
        hit = np.flatnonzero(extra.max(1) > JUMP)
        which = [{'second': round(float(self.world.time(t[k + 1])), 2), 'part': NAMES[int(np.argmax(extra[k]))], 'degrees': round(float(extra[k].max())), 'after_ms': round(1000 * float(dt[k]))} for k in hit]
        i = [NAMES.index(n) for n in NAMES]
        out = {'poses': len(s), 'poses_a_second': round(len(s) / (t[-1] - t[0]), 1), 'longest_pause_ms': round(1000 * float(dt.max())), 'delay_ms': round(1000 * lag),
               'degrees_off': {g: round(float(np.median(err[:, [NAMES.index(n) for n in ns]])), 1) for g, ns in GROUPS.items()}, 'all_degrees_off': round(float(np.median(err[:, i])), 1),
               'worst_tenth': round(float(np.percentile(err[:, i], 90)), 1), 'with_the_delay': round(float(np.median(live[:, i])), 1),
               'jumps': len(hit), 'biggest_jump_degrees': round(float(max(0, extra.max())), 1), 'jumped': sorted(which, key=lambda x: -x['degrees'])[:12]}
        if g:
            out['headset_space'] = {'off_cm': round(float(np.median([x[1] for x in g])), 1), 'turned_degrees': round(float(np.median([x[2] for x in g])), 1)}
        return out
