"""SteamVR through Virtual Motion Tracker (VMT), a free driver that turns OSC into SteamVR devices.

With a headset: hips, feet, chest, knees (and elbows) appear as trackers. The headset's own controllers stay in charge of hands.
Without one: SteamVR's built-in "null" headset runs, a tracker moves its head, and two Index-style controllers carry the hands.
"""
import json
import os
import shutil
import time

import numpy as np

from .. import quat as Q
from ..motion import world_turns
from . import Osc, message
from .vrchat import PARTS, Walker, u

HEAD, LEFT, RIGHT = 9, 11, 12  # VMT device numbers; trackers use 1 to 8
BONESETS = {'Thumb': 1, 'Index': 2, 'Middle': 3, 'Ring': 4, 'Little': 5}


def curl(m, s, f):
    """How closed a finger is, 0 open to 1 fist."""
    q = [m.bones.get(f'{s}{f}{j}', Q.ID) for j in (('Metacarpal', 'Proximal', 'Distal') if f == 'Thumb' else ('Proximal', 'Intermediate', 'Distal'))]
    return float(np.clip((sum(Q.angle(x) for x in q) - 0.3) / (1.9 if f == 'Thumb' else 3.6), 0, 1))


class SteamVr:
    name = 'SteamVR'

    def __init__(self, cfg):
        self.cfg, self.osc, self.frames, self.walk, self.to_vr = cfg, Osc(cfg['host'], cfg['port']), 0, Walker(), None
        self.hands = cfg['headless'] if cfg['hands'] == 'auto' else cfg['hands'] == 'on'

    def _pose(self, index, kind, p, q):
        if self.to_vr:  # lined up with a real headset: straight into SteamVR's own space, with nothing to calibrate
            p, q = self.to_vr(p, q)
            return message('/VMT/Raw/Driver', index, kind, 0.0, *[float(x) for x in p], *[float(x) for x in q])
        return message('/VMT/Room/Unity', index, kind, 0.0, *u(p), *[float(x) for x in Q.unity(q)])

    def send(self, m):
        if not m.joints:
            return
        turns = world_turns(m.bones)
        # Where a real device is worn, SteamVR already has it, so ours is switched off there.
        there, self.to_vr = m.extra.get('covered', ()), m.extra.get('to_vr')
        out = [self._pose(i, 0 if j in there else 7, m.joints[j], turns[b]) for i, (j, b, _) in enumerate(PARTS, 1)]
        if self.cfg['headless'] and 'head' not in there:
            out.append(self._pose(HEAD, 1, m.joints['head'] + (0, 0.08, 0.08), turns['head']))
        if self.hands:
            axes, jump = self.walk.step(m, time.monotonic())
            for s, i, kind in (('left', LEFT, 5), ('right', RIGHT, 6)):
                if s + 'Wrist' in there:
                    out.append(self._pose(i, 0, m.joints[s + 'Wrist'], Q.ID))
                    continue
                sign = 1 if s == 'left' else -1
                # A controller points along the fingers with its face up; the hand bone lies along the arm, palm down.
                grip = Q.mul(turns[s + 'Hand'], Q.align((0, 0, 1), (1, 0, 0), (sign, 0, 0), (0, 0, -sign)))
                out.append(self._pose(i, kind, m.joints[s + 'Wrist'], grip))
                c = {f: curl(m, s, f) for f in BONESETS}
                out += [message('/VMT/Skeleton/Scalar', i, b, 1.0 - c[f], 0, 0) for f, b in BONESETS.items()]
                out.append(message('/VMT/Skeleton/Apply', i, 0.0))
                hold = (c['Middle'] + c['Ring'] + c['Little']) / 3
                pull = max(0.0, (c['Index'] - 0.55) / 0.35)
                out += [message('/VMT/Input/Trigger', i, 0, 0.0, float(min(1, pull))), message('/VMT/Input/Trigger', i, 1, 0.0, float(np.clip((hold - 0.5) / 0.35, 0, 1)))]
                out += [message('/VMT/Input/Trigger', i, k, 0.0, c[f]) for f, k in (('Index', 3), ('Middle', 4), ('Ring', 5), ('Little', 6))]
            ex = dict(m.extra.get('controls') or {})
            if 'walk' in m.extra:
                ex.setdefault('move_y', m.extra['walk'][0])
                ex.setdefault('turn', m.extra['walk'][1])
            out += [message('/VMT/Input/Joystick', LEFT, 1, 0.0, float(ex.get('move_x', axes['Horizontal'])), float(ex.get('move_y', axes['Vertical']))),
                    message('/VMT/Input/Joystick', RIGHT, 1, 0.0, float(ex.get('turn', axes['LookHorizontal'])), 0.0),
                    message('/VMT/Input/Button', RIGHT, 1, 0.0, int(bool(ex.get('jump', jump)))), message('/VMT/Input/Button', LEFT, 3, 0.0, int(bool(ex.get('menu', 0))))]
        self.osc.bundle(out)
        self.frames += 1

    def status(self):
        return {'output': 'SteamVR (VMT)', 'address': '%s:%d' % self.osc.to, 'state': 'sending' if self.frames else 'waiting for a whole body', 'on': True, 'frames': self.frames}

    def stop(self):
        self.osc.send(message('/VMT/Reset'))
        self.osc.close()


def headless_settings(path, on=True):
    """Set SteamVR's own settings file for playing with no headset, or put it back. Keeps a copy first."""
    with open(path, encoding='utf-8') as f:
        d = json.load(f)
    copy = path + '.before-stream-avatar'
    if on:
        if not os.path.exists(copy):
            shutil.copy2(path, copy)
        d.setdefault('steamvr', {}).update(requireHmd=False, forcedDriver='null', activateMultipleDrivers=True)
        d.setdefault('driver_null', {}).update(enable=True, id='Null Driver', windowX=100, windowY=100, windowWidth=1280, windowHeight=720, renderWidth=1280, renderHeight=720, displayFrequency=60)
        d.setdefault('TrackingOverrides', {})[f'/devices/vmt/VMT_{HEAD}'] = '/user/head'
    else:
        if not os.path.exists(copy):
            raise ValueError('There is no saved copy to go back to.')
        with open(copy, encoding='utf-8') as f:
            d = json.load(f)
        os.remove(copy)
    with open(path + '.new', 'w', encoding='utf-8') as f:
        json.dump(d, f, indent=3)
    os.replace(path + '.new', path)
    return d
