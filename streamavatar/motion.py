"""The one format every motion source speaks: cameras, other computers, OSC, and AI control.

A Motion holds bone turns relative to a T-pose, grouped by body part, so parts from different
sources can be mixed. Turns are quaternions x, y, z, w; +Y up; the avatar faces +Z; its left is +X.
"""
from collections import namedtuple

import numpy as np

from . import quat as Q

FINGERS = ('Thumb', 'Index', 'Middle', 'Ring', 'Little')


def _fingers(s):
    out = [f'{s}ThumbMetacarpal', f'{s}ThumbProximal', f'{s}ThumbDistal']
    return out + [f'{s}{f}{j}' for f in FINGERS[1:] for j in ('Proximal', 'Intermediate', 'Distal')]


GROUPS = {
    'torso': ['hips', 'spine', 'chest'],
    'head': ['neck', 'head'],
    'leftArm': ['leftShoulder', 'leftUpperArm', 'leftLowerArm', 'leftHand'],
    'rightArm': ['rightShoulder', 'rightUpperArm', 'rightLowerArm', 'rightHand'],
    'legs': [f'{s}{b}' for s in ('left', 'right') for b in ('UpperLeg', 'LowerLeg', 'Foot')],
    'leftFingers': _fingers('left'),
    'rightFingers': _fingers('right'),
    'face': [],
}
BONES = [b for g in GROUPS.values() for b in g]
GROUP_OF = {b: g for g, bs in GROUPS.items() for b in bs}
PARENT = {'spine': 'hips', 'chest': 'spine', 'neck': 'chest', 'head': 'neck'}
for _s in ('left', 'right'):
    PARENT.update({f'{_s}Shoulder': 'chest', f'{_s}UpperArm': f'{_s}Shoulder', f'{_s}LowerArm': f'{_s}UpperArm', f'{_s}Hand': f'{_s}LowerArm',
                   f'{_s}UpperLeg': 'hips', f'{_s}LowerLeg': f'{_s}UpperLeg', f'{_s}Foot': f'{_s}LowerLeg'})
    for _f in FINGERS:
        _j = [b for b in _fingers(_s) if _f in b]
        PARENT.update({_j[0]: f'{_s}Hand', _j[1]: _j[0], _j[2]: _j[1]})

# A relaxed standing pose, for parts nobody is driving.
_A = np.radians(68)
RELAXED = {'leftUpperArm': Q.axis((0, 0, 1), -_A), 'rightUpperArm': Q.axis((0, 0, 1), _A),
           'leftLowerArm': Q.axis((0, -1, 0), 0.25), 'rightLowerArm': Q.axis((0, 1, 0), 0.25)}
for _s, _d in (('left', -1), ('right', 1)):
    for _b in _fingers(_s):
        RELAXED[_b] = Q.axis((0, _d, 0), 0.12) if 'Thumb' in _b else Q.axis((0, 0, _d), 0.28)


def relaxed(bone):
    return RELAXED.get(bone, Q.ID)


def curl(m, s, f):
    """How closed a finger is, 0 open to 1 fist."""
    q = [m.bones.get(f'{s}{f}{j}', Q.ID) for j in (('Metacarpal', 'Proximal', 'Distal') if f == 'Thumb' else ('Proximal', 'Intermediate', 'Distal'))]
    return float(np.clip((sum(Q.angle(x) for x in q) - 0.3) / (1.9 if f == 'Thumb' else 3.6), 0, 1))


class Motion:
    __slots__ = ('t', 'bones', 'root', 'expr', 'arkit', 'look', 'live', 'joints', 'extra')

    def __init__(self, t=0.0):
        self.t = t
        self.bones = {}         # bone name -> quaternion
        self.root = None        # hips movement from the start point, in hip heights
        self.expr = {}          # VRM expressions: aa ih ou ee oh blinkLeft blinkRight happy angry sad ...
        self.arkit = {}         # the 52 ARKit face strengths, when the source has them
        self.look = None        # eye direction in degrees: yaw (+ is the avatar's left), pitch (+ is up)
        self.live = {}          # group -> 0..1, how much this source stands behind that part
        self.joints = None      # name -> metres, for trackers (camera sources only)
        self.extra = {}

    def message(self):
        r = lambda a: [round(float(x), 5) for x in a]
        return {'type': 'pose', 't': self.t, 'bones': {k: r(v) for k, v in self.bones.items()}, 'root': r(self.root) if self.root is not None else None,
                'expr': {k: round(float(v), 3) for k, v in self.expr.items()}, 'arkit': {k: round(float(v), 3) for k, v in self.arkit.items() if v > 0.004},
                'look': r(self.look) if self.look is not None else None, 'live': {k: round(float(v), 2) for k, v in self.live.items()}}

    @classmethod
    def parse(cls, d):
        """Read a message from outside. Unknown names and broken numbers are dropped, never passed on."""
        m = cls(_num(d.get('t', 0), 0, 1e12))
        for k, v in (d.get('bones') or {}).items():
            if k in GROUP_OF and isinstance(v, (list, tuple)) and len(v) == 4:
                a = np.array([_num(x, -1.01, 1.01) for x in v])
                if np.linalg.norm(a) > 0.1:
                    m.bones[k] = Q.unit(a)
        if isinstance(d.get('root'), (list, tuple)) and len(d['root']) == 3:
            m.root = np.array([_num(x, -20, 20) for x in d['root']])
        for name in ('expr', 'arkit'):
            for k, v in list((d.get(name) or {}).items())[:120]:
                if isinstance(k, str) and len(k) < 48:
                    getattr(m, name)[k] = _num(v, 0, 1)
        if isinstance(d.get('look'), (list, tuple)) and len(d['look']) == 2:
            m.look = np.array([_num(x, -60, 60) for x in d['look']])
        m.live = {k: _num(v, 0, 1) for k, v in (d.get('live') or {}).items() if k in GROUPS}
        if isinstance(d.get('joints'), dict):
            m.joints = {k: np.array([_num(x, -50, 50) for x in v]) for k, v in list(d['joints'].items())[:40] if isinstance(v, (list, tuple)) and len(v) == 3}
        return m


def _num(x, lo, hi):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return 0.0
    return min(hi, max(lo, x)) if x == x else 0.0


Held = namedtuple('Held', 'bones expr arkit look root')


class Mixer:
    """Blends sources by body part. Higher priority wins a part; changes of hand are eased, never snapped."""

    def __init__(self, ease=0.25):
        self.ease, self.weight, self.t = ease, {}, None
        self.held = {}  # the last of each part from each source, to ease away from once it is gone

    def mix(self, layers, t):
        """layers: [(name, priority, Motion or None)]. A part nobody drives eases to the relaxed pose."""
        dt = 0.033 if self.t is None else min(0.25, max(0.0, t - self.t))
        self.t = t
        step = 1 - np.exp(-dt / self.ease)
        out = Motion(max((m.t for _, _, m in layers if m), default=t))
        order = sorted((x for x in layers), key=lambda x: x[1])
        live_names = {n for n, _, _ in order}
        for g, bones in GROUPS.items():
            for b in bones:
                out.bones[b] = relaxed(b)
            for name, _, m in order:
                k = (name, g)
                want = m.live.get(g, 0.0) if m else 0.0
                w = self.weight.get(k, 0.0)
                w += (want - w) * step
                self.weight[k] = w = w if w > 0.002 else 0.0
                if w == 0.0:
                    self.held.pop(k, None)
                    continue
                if m:
                    old = self.held.get(k)
                    self.held[k] = Held({b: m.bones.get(b, old.bones.get(b) if old else None) for b in bones} if want < 0.5 else m.bones, m.expr, m.arkit, m.look, m.root)
                h = self.held.get(k)
                if h is None:
                    continue
                for b in bones:
                    q = h.bones.get(b)
                    if q is not None:
                        out.bones[b] = Q.slerp(out.bones[b], q, w) if w < 0.998 else q
                if g == 'face':
                    for src, dst in ((h.expr, out.expr), (h.arkit, out.arkit)):
                        for n in set(src) | set(dst):
                            dst[n] = dst.get(n, 0.0) * (1 - w) + src.get(n, 0.0) * w
                    if h.look is not None:
                        out.look = (out.look if out.look is not None else np.zeros(2)) * (1 - w) + h.look * w
                out.live[g] = max(out.live.get(g, 0.0), w)
                if g == 'torso' and h.root is not None:
                    out.root = (out.root if out.root is not None else np.zeros(3)) * (1 - w) + h.root * w
                if m and m.joints is not None and g == 'torso' and w > 0.5:
                    out.joints, out.extra = m.joints, m.extra
        self.weight = {k: v for k, v in self.weight.items() if k[0] in live_names}
        self.held = {k: v for k, v in self.held.items() if k[0] in live_names}
        return out


def world_turns(bones):
    """Turn of each bone in the room, from the local turns."""
    out = {}
    for b in BONES:
        q = bones.get(b, Q.ID)
        p = PARENT.get(b)
        out[b] = Q.mul(out[p], q) if p else q
    return out


_LINK = {'hips': (None, (0, .53, 0)), 'spine': ('hips', (0, .06, 0)), 'chest': ('spine', (0, .08, 0)), 'neck': ('chest', (0, .15, 0)), 'head': ('neck', (0, .05, 0))}
for _s, _k in (('left', 1), ('right', -1)):
    _LINK.update({f'{_s}Shoulder': ('chest', (_k * .02, .12, 0)), f'{_s}UpperArm': (f'{_s}Shoulder', (_k * .08, 0, 0)), f'{_s}LowerArm': (f'{_s}UpperArm', (_k * .16, 0, 0)), f'{_s}Hand': (f'{_s}LowerArm', (_k * .145, 0, 0)),
                  f'{_s}UpperLeg': ('hips', (_k * .05, -.02, 0)), f'{_s}LowerLeg': (f'{_s}UpperLeg', (0, -.235, 0)), f'{_s}Foot': (f'{_s}LowerLeg', (0, -.235, 0)), f'{_s}Toe': (f'{_s}Foot', (0, -.035, .09))})
_JOINT = {'hips': 'hips', 'chest': 'chest', 'head': 'head', **{f'{s}{a}': f'{s}{b}' for s in ('left', 'right') for a, b in (('Shoulder', 'UpperArm'), ('Elbow', 'LowerArm'), ('Wrist', 'Hand'), ('Hip', 'UpperLeg'), ('Knee', 'LowerLeg'), ('Ankle', 'Foot'), ('Toe', 'Toe'))}}


def joints_from(bones, height=1.7):
    """Joint places in metres for an average body of this height, for motion that has turns only."""
    turns, at = world_turns(bones), {}
    for b, (p, o) in _LINK.items():
        at[b] = np.array(o, float) * height if p is None else at[p] + Q.rot(turns[p], np.array(o, float) * height)
    low = min(at['leftToe'][1], at['rightToe'][1], at['leftFoot'][1] - .035 * height, at['rightFoot'][1] - .035 * height)
    return {j: at[b] - (0, low, 0) for j, b in _JOINT.items()}
