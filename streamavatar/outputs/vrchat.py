"""VRChat over OSC: full body trackers (in VR), walking (desktop or VR), face tracking, and optional finger curls.

VRChat uses trackers only in VR. On desktop it takes walking, turning, jumping and face data, not a body.
Hands stay off until you opt in with `outputs.vrchat.fingers`, so with a Quest its own controllers or hand tracking stay in charge.
"""
import time

import numpy as np

from .. import quat as Q
from ..motion import FINGERS, curl, world_turns
from . import Osc, message

FACE_KEYS = ('EyeLookOutRight EyeLookInRight EyeLookUpRight EyeLookDownRight EyeLookOutLeft EyeLookInLeft EyeLookUpLeft EyeLookDownLeft EyeClosedRight EyeClosedLeft '
             'EyeDilationRight EyeDilationLeft EyeConstrictRight EyeConstrictLeft EyeSquintRight EyeSquintLeft EyeWideRight EyeWideLeft BrowPinchRight BrowPinchLeft '
             'BrowLowererRight BrowLowererLeft BrowInnerUpRight BrowInnerUpLeft BrowOuterUpRight BrowOuterUpLeft NasalDilationRight NasalDilationLeft NasalConstrictRight '
             'NasalConstrictLeft CheekSquintRight CheekSquintLeft CheekPuffRight CheekPuffLeft CheekSuckRight CheekSuckLeft JawOpen JawRight JawLeft JawForward JawBackward '
             'JawClench JawMandibleRaise MouthClosed LipSuckUpperRight LipSuckUpperLeft LipSuckLowerRight LipSuckLowerLeft LipSuckCornerRight LipSuckCornerLeft '
             'LipFunnelUpperRight LipFunnelUpperLeft LipFunnelLowerRight LipFunnelLowerLeft LipPuckerUpperRight LipPuckerUpperLeft LipPuckerLowerRight LipPuckerLowerLeft '
             'MouthUpperUpRight MouthUpperUpLeft MouthUpperDeepenRight MouthUpperDeepenLeft NoseSneerRight NoseSneerLeft MouthLowerDownRight MouthLowerDownLeft '
             'MouthUpperRight MouthUpperLeft MouthLowerRight MouthLowerLeft MouthCornerPullRight MouthCornerPullLeft MouthCornerSlantRight MouthCornerSlantLeft '
             'MouthFrownRight MouthFrownLeft MouthStretchRight MouthStretchLeft MouthDimpleRight MouthDimpleLeft MouthRaiserUpper MouthRaiserLower MouthPressRight '
             'MouthPressLeft MouthTightenerRight MouthTightenerLeft TongueOut TongueUp TongueDown TongueRight TongueLeft TongueRoll TongueBendDown TongueCurlUp '
             'TongueSquish TongueFlat TongueTwistRight TongueTwistLeft SoftPalateClose ThroatSwallow NeckFlexRight NeckFlexLeft').split()
_AT = {k: i for i, k in enumerate(FACE_KEYS)}


def _pairs():
    """Which VRChat keys each ARKit strength feeds."""
    m = {'jawOpen': ['JawOpen'], 'jawLeft': ['JawLeft'], 'jawRight': ['JawRight'], 'jawForward': ['JawForward'], 'mouthClose': ['MouthClosed'],
         'browInnerUp': ['BrowInnerUpLeft', 'BrowInnerUpRight'], 'cheekPuff': ['CheekPuffLeft', 'CheekPuffRight'],
         'mouthFunnel': [f'LipFunnel{a}{b}' for a in ('Upper', 'Lower') for b in ('Left', 'Right')],
         'mouthPucker': [f'LipPucker{a}{b}' for a in ('Upper', 'Lower') for b in ('Left', 'Right')],
         'mouthLeft': ['MouthUpperLeft', 'MouthLowerLeft'], 'mouthRight': ['MouthUpperRight', 'MouthLowerRight'],
         'mouthRollUpper': ['LipSuckUpperLeft', 'LipSuckUpperRight'], 'mouthRollLower': ['LipSuckLowerLeft', 'LipSuckLowerRight'],
         'mouthShrugUpper': ['MouthRaiserUpper'], 'mouthShrugLower': ['MouthRaiserLower']}
    for s in ('Left', 'Right'):
        for a, b in (('eyeLookOut', ['EyeLookOut']), ('eyeLookIn', ['EyeLookIn']), ('eyeLookUp', ['EyeLookUp']), ('eyeLookDown', ['EyeLookDown']), ('eyeBlink', ['EyeClosed']),
                     ('eyeSquint', ['EyeSquint']), ('eyeWide', ['EyeWide']), ('browDown', ['BrowLowerer', 'BrowPinch']), ('browOuterUp', ['BrowOuterUp']), ('cheekSquint', ['CheekSquint']),
                     ('noseSneer', ['NoseSneer']), ('mouthUpperUp', ['MouthUpperUp']), ('mouthLowerDown', ['MouthLowerDown']), ('mouthSmile', ['MouthCornerPull', 'MouthCornerSlant']),
                     ('mouthFrown', ['MouthFrown']), ('mouthStretch', ['MouthStretch']), ('mouthDimple', ['MouthDimple']), ('mouthPress', ['MouthPress'])):
            m[a + s] = [x + s for x in b]
    return {k: [_AT[x] for x in v] for k, v in m.items()}


PAIRS = _pairs()


def face_blob(m):
    b = bytearray(102)
    for k, v in m.arkit.items():
        for i in PAIRS.get(k, ()):
            b[i] = max(b[i], int(round(min(1, max(0, float(v))) * 255)))
    if not m.arkit and m.expr:  # sound-driven lips have no camera strengths behind them
        o, r = m.expr.get('aa', 0) + .7 * m.expr.get('oh', 0) + .4 * m.expr.get('ee', 0) + .25 * m.expr.get('ih', 0), m.expr.get('ou', 0) + .6 * m.expr.get('oh', 0)
        for i in PAIRS['jawOpen']:
            b[i] = int(min(1, o * .8) * 255)
        for i in PAIRS['mouthPucker']:
            b[i] = int(min(1, r) * 255)
    return bytes(b)


def u(p):
    """Metres here to metres in Unity."""
    return [float(-p[0]), float(p[1]), float(p[2])]


# VRChat works out which body part a tracker is from where it is, so any fixed order will do.
PARTS = (('hips', 'hips', 'hips'), ('leftAnkle', 'leftFoot', 'left foot'), ('rightAnkle', 'rightFoot', 'right foot'), ('chest', 'chest', 'chest'),
         ('leftKnee', 'leftLowerLeg', 'left knee'), ('rightKnee', 'rightLowerLeg', 'right knee'), ('leftElbow', 'leftUpperArm', 'left elbow'), ('rightElbow', 'rightUpperArm', 'right elbow'))
FINGER_SIDES = (('left', 'L'), ('right', 'R'))
FINGER_ENABLED = '/avatar/parameters/SA/Fingers/Enabled'


class VrChat:
    name = 'VRChat'

    def __init__(self, cfg):
        self.cfg, self.osc, self.frames, self.walk, self.aligned, self.pressed = cfg, Osc(cfg['host'], cfg['port']), 0, Walker(), 0.0, False
        self.axes = {}
        self._fingers_on = False
        self._finger_floats = {}
        self._finger_bits = {}

    def send(self, m):
        out = []
        if self.cfg['trackers'] and m.joints:
            turns = world_turns(m.bones)
            n = 8 if self.cfg['elbows'] else 6
            there = m.extra.get('covered', ())  # a real tracker already tells VRChat about these
            for i, (joint, bone, _) in enumerate(PARTS[:n], 1):
                if joint in there:
                    continue
                out.append(message(f'/tracking/trackers/{i}/position', *u(m.joints[joint])))
                out.append(message(f'/tracking/trackers/{i}/rotation', *[float(x) for x in Q.unity_euler(Q.unity(turns[bone]))]))
            align, now = self.cfg['align'], time.monotonic()
            if align == 'stream' or (align == 'once' and not self.aligned):
                self.aligned = now
                out.append(message('/tracking/trackers/head/position', *u(m.joints['head'])))
                yaw = Q.twist(turns['head'], (0, 1, 0))[1]
                out.append(message('/tracking/trackers/head/rotation', *[float(x) for x in Q.unity_euler(Q.unity(yaw))]))
        if self.cfg['walk']:
            out += self._walk(m)
        if self.cfg['face'] and (m.arkit or m.expr):
            out.append(message('/tracking/face/v1', face_blob(m)))
        if self.cfg.get('fingers'):
            out += self._fingers(m)
        if out:
            self.osc.bundle(out)
            self.frames += 1

    def param(self, name, value):
        """An avatar parameter, such as a toggle."""
        self.osc.send(message(f'/avatar/parameters/{name}', value))

    def _fingers(self, m):
        covered = m.extra.get('covered', ())
        active = [(side, tag) for side, tag in FINGER_SIDES if m.live.get(f'{side}Fingers', 0) >= 0.5 and f'{side}Wrist' not in covered]
        if not active:
            return []
        out = []
        if not self._fingers_on:
            self._fingers_on = True
            out.append(message(FINGER_ENABLED, True))
        for side, tag in active:
            for f in FINGERS:
                c = float(np.clip(curl(m, side, f), 0.0, 1.0))
                key = (tag, f)
                prev_f = self._finger_floats.get(key)
                if prev_f is None or abs(c - prev_f) > 0.005 or (c in (0.0, 1.0) and prev_f != c):
                    self._finger_floats[key] = c
                    out.append(message(f'/avatar/parameters/SA/F/{tag}/{f}', c))
                q = int(round(c * 7))
                prev_q = self._finger_bits.get(key)
                if prev_q != q:
                    for bit in (1, 2, 4):
                        b = bool(q & bit)
                        if prev_q is None or b != bool(prev_q & bit):
                            out.append(message(f'/avatar/parameters/SA/F/{tag}/{f}/{bit}', b))
                    self._finger_bits[key] = q
        return out

    def _walk(self, m):
        a, jump = self.walk.step(m, time.monotonic())
        if 'walk' in m.extra:
            a = {'Vertical': m.extra['walk'][0], 'Horizontal': 0.0, 'LookHorizontal': m.extra['walk'][1]}
        out = []
        for k, v in a.items():
            if abs(v - self.axes.get(k, 9)) > 0.01 or v == 0 and self.axes.get(k):
                self.axes[k] = v
                out.append(message(f'/input/{k}', float(v)))
        if jump != self.pressed:
            self.pressed = jump
            out.append(message('/input/Jump', int(jump)))
        return out

    def status(self):
        waiting = 'waiting for a whole body' if self.cfg.get('trackers') else 'waiting for tracking'
        return {'output': 'VRChat', 'address': '%s:%d' % self.osc.to, 'state': 'sending' if self.frames else waiting, 'on': True, 'frames': self.frames}

    def stop(self):
        # An axis left at 1 would keep the avatar walking, so let go of everything.
        resets = [*(message(f'/input/{k}', 0.0) for k in ('Vertical', 'Horizontal', 'LookHorizontal')), message('/input/Jump', 0)]
        if self.cfg.get('fingers') or self._fingers_on:
            resets.append(message(FINGER_ENABLED, False))
            self._fingers_on = False
        for _ in range(2):
            self.osc.send(*resets)
        self.osc.close()


class Walker:
    """Walking for desktop play: march on the spot to go forward, lean to sidestep, turn your body to turn, hop to jump."""

    def __init__(self):
        self.steps, self.last_side, self.speed, self.high, self.t, self.base = [], None, 0.0, 0.0, None, None

    def step(self, m, t):
        j, dt = m.joints, 0.033 if self.t is None else min(0.2, t - self.t)
        self.t = t
        if not j or m.live.get('legs', 0) < 0.5:
            self.steps, self.speed = [], 0.0
            return {'Vertical': 0.0, 'Horizontal': 0.0, 'LookHorizontal': 0.0}, False
        lift = j['leftKnee'][1] - j['rightKnee'][1]
        side = 'l' if lift > 0.055 else 'r' if lift < -0.055 else None
        if side and side != self.last_side:
            self.last_side = side
            self.steps = [x for x in self.steps if t - x < 1.6] + [t]
        recent = [x for x in self.steps if t - x < 1.2]
        want = 0.0
        if len(recent) >= 2 and t - recent[-1] < 0.75:
            want = float(np.clip((len(recent) - 1) / max(0.25, recent[-1] - recent[0]) / 3.0, 0.35, 1.0))
        self.speed += (want - self.speed) * (1 - np.exp(-dt / (0.1 if want > self.speed else 0.18)))
        fwd = round(self.speed, 2) if self.speed > 0.08 else 0.0
        torso = world_turns(m.bones)['hips']
        yaw = np.degrees(2 * np.arctan2(torso[1], torso[3]))
        yaw = (yaw + 180) % 360 - 180
        neck = (j['leftShoulder'] + j['rightShoulder']) / 2
        lean = np.degrees(np.arctan2(neck[0] - j['hips'][0], max(0.1, neck[1] - j['hips'][1])))
        dead = lambda v, a, b: float(np.sign(v) * np.clip((abs(v) - a) / (b - a), 0, 1))
        return {'Vertical': fwd, 'Horizontal': round(-dead(lean, 11, 24), 2), 'LookHorizontal': round(-dead(yaw, 18, 50), 2)}, bool(m.extra.get('hop', False))
