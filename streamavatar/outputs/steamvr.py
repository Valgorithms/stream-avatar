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
from ..motion import curl, world_turns
from . import Osc, message
from .vrchat import PARTS, Walker, u

HEAD, LEFT, RIGHT = 9, 11, 12  # VMT device numbers; trackers use 1 to 8
BONESETS = {'Thumb': 1, 'Index': 2, 'Middle': 3, 'Ring': 4, 'Little': 5}
_FINGER_SPEC = (
    ('Index', 6, (0.022, 0.000, 0.030), (0.058, 0.040, 0.025, 0.020)),
    ('Middle', 11, (0.007, 0.000, 0.030), (0.060, 0.044, 0.027, 0.021)),
    ('Ring', 16, (-0.009, 0.000, 0.029), (0.056, 0.041, 0.025, 0.020)),
    ('Little', 21, (-0.024, -0.002, 0.027), (0.050, 0.033, 0.020, 0.017)),
)


def skeleton_bones(m, side):
    """31 OpenVR HandSkeletonBone transforms (0..30) in Unity hand space for /VMT/Skeleton/Unity.

    Forward kinematics for Aux tip bones (26..30) runs in right-handed hand-basis space first,
    then every bone's (pos, quat) is converted to Unity left-handed space.
    """
    sign = 1.0 if side == 'left' else -1.0
    grip_q = Q.align((0, 0, 1), (1, 0, 0), (sign, 0, 0), (0, 0, -sign))
    basis = Q.conj(grip_q)

    def hand_q(name):
        q = m.bones.get(name, Q.ID)
        return Q.unit(Q.mul(Q.mul(basis, q), grip_q))

    def pack(idx, p_rh, q_rh):
        pu = u(p_rh)
        qu = Q.unit(Q.unity(q_rh))
        return (int(idx), pu[0], pu[1], pu[2], float(qu[0]), float(qu[1]), float(qu[2]), float(qu[3]))

    def rh_pos(x_u, y_u, z_u):
        return np.array([-x_u, y_u, z_u], float)

    out = [pack(0, np.zeros(3), Q.ID), pack(1, np.zeros(3), Q.ID)]
    aux = []

    # Thumb: bones 2..5 (Thumb0..Thumb3), Aux index 26
    thumb_chain = [
        (2, rh_pos(sign * 0.024, -0.010, 0.032), hand_q(f'{side}ThumbMetacarpal')),
        (3, rh_pos(0.0, 0.0, 0.036), hand_q(f'{side}ThumbProximal')),
        (4, rh_pos(0.0, 0.0, 0.030), hand_q(f'{side}ThumbDistal')),
        (5, rh_pos(0.0, 0.0, 0.024), Q.ID.copy()),
    ]
    wp, wq = np.zeros(3), Q.ID.copy()
    for idx, p_rh, q_rh in thumb_chain:
        out.append(pack(idx, p_rh, q_rh))
        wp = wp + Q.rot(wq, p_rh)
        wq = Q.unit(Q.mul(wq, q_rh))
    aux.append(pack(26, wp, wq))

    # Index, Middle, Ring, Little: bones 6..25, Aux indices 27..30
    for aux_idx, (name, start, meta_u, segs) in enumerate(_FINGER_SPEC, 27):
        chain = [
            (start + 0, rh_pos(sign * meta_u[0], meta_u[1], meta_u[2]), Q.ID.copy()),
            (start + 1, rh_pos(0.0, 0.0, segs[0]), hand_q(f'{side}{name}Proximal')),
            (start + 2, rh_pos(0.0, 0.0, segs[1]), hand_q(f'{side}{name}Intermediate')),
            (start + 3, rh_pos(0.0, 0.0, segs[2]), hand_q(f'{side}{name}Distal')),
            (start + 4, rh_pos(0.0, 0.0, segs[3]), Q.ID.copy()),
        ]
        wp, wq = np.zeros(3), Q.ID.copy()
        for idx, p_rh, q_rh in chain:
            out.append(pack(idx, p_rh, q_rh))
            wp = wp + Q.rot(wq, p_rh)
            wq = Q.unit(Q.mul(wq, q_rh))
        aux.append(pack(aux_idx, wp, wq))

    out.extend(aux)
    return out


class SteamVr:
    name = 'SteamVR'

    def __init__(self, cfg):
        self.cfg, self.osc, self.frames, self.walk, self.to_vr = cfg, Osc(cfg['host'], cfg['port']), 0, Walker(), None
        hands_cfg = cfg.get('hands', 'auto')
        self.hands_mode = ('on' if cfg['headless'] else 'off') if hands_cfg == 'auto' else hands_cfg
        self.hands = self.hands_mode == 'on'
        self.fingers_only = self.hands_mode == 'fingers'
        self.skeleton = cfg.get('skeleton', 'scalar')

    def _skeleton_msgs(self, index, side, m):
        if self.skeleton == 'bones':
            out = [message('/VMT/Skeleton/Unity', index, b, x, y, z, qx, qy, qz, qw) for b, x, y, z, qx, qy, qz, qw in skeleton_bones(m, side)]
        else:
            c = {f: curl(m, side, f) for f in BONESETS}
            out = [message('/VMT/Skeleton/Scalar', index, b, 1.0 - c[f], 0, 0) for f, b in BONESETS.items()]
        out.append(message('/VMT/Skeleton/Apply', index, 0.0))
        return out

    def _pose(self, index, kind, p, q):
        if self.to_vr:  # lined up with a real headset: straight into SteamVR's own space, with nothing to calibrate
            p, q = self.to_vr(p, q)
            return message('/VMT/Raw/Driver', index, kind, 0.0, *[float(x) for x in p], *[float(x) for x in q])
        return message('/VMT/Room/Unity', index, kind, 0.0, *u(p), *[float(x) for x in Q.unity(q)])

    def send(self, m):
        if not m.joints and not self.fingers_only:
            return
        out = []
        if m.joints:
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
                    out += self._skeleton_msgs(i, s, m)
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
        if self.fingers_only:
            for s, i in (('left', LEFT), ('right', RIGHT)):
                if m.live.get(f'{s}Fingers', 0) >= 0.5:
                    out += self._skeleton_msgs(i, s, m)
        if not out:
            return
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
