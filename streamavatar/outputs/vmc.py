"""VMC protocol: lets Warudo, VSeeFace, VNyan and other avatar programs use this app's tracking."""
import time

from .. import quat as Q
from ..motion import GROUP_OF
from . import Osc, message

# Rough bone places in metres. Receivers use the turns and take lengths from their own avatar.
REST = {'spine': (0, .1, 0), 'chest': (0, .13, 0), 'neck': (0, .24, 0), 'head': (0, .08, 0), 'Shoulder': (.03, .2, 0), 'UpperArm': (.1, 0, 0), 'LowerArm': (.26, 0, 0), 'Hand': (.24, 0, 0),
        'UpperLeg': (.09, -.04, 0), 'LowerLeg': (0, -.4, 0), 'Foot': (0, -.4, 0)}
FACE0 = {'aa': 'A', 'ih': 'I', 'ou': 'U', 'ee': 'E', 'oh': 'O', 'blinkLeft': 'Blink_L', 'blinkRight': 'Blink_R', 'happy': 'Joy', 'angry': 'Angry', 'sad': 'Sorrow', 'relaxed': 'Fun', 'surprised': 'Surprised'}


def unity_name(b):
    b = b.replace('ThumbProximal', 'ThumbIntermediate').replace('ThumbMetacarpal', 'ThumbProximal')
    return b[0].upper() + b[1:]


def offset(b):
    if b == 'hips':
        return (0, .95, 0)
    s = -1 if b.startswith('left') else 1  # Unity: the avatar's left is -X
    for k, v in REST.items():
        if b == k or b.endswith(k):
            return (v[0] * s, v[1], v[2])
    return (.03 * s, 0, 0)


class Vmc:
    name = 'VMC'

    def __init__(self, cfg):
        self.osc, self.t0, self.frames = Osc(cfg['host'], cfg['port']), time.monotonic(), 0

    def send(self, m):
        out = [message('/VMC/Ext/OK', 1), message('/VMC/Ext/T', float(time.monotonic() - self.t0)), message('/VMC/Ext/Root/Pos', 'root', 0., 0., 0., 0., 0., 0., 1.)]
        for b in GROUP_OF:
            q = Q.unity(m.bones.get(b, Q.ID))
            p = offset(b)
            if b == 'hips' and m.root is not None:
                p = (p[0] - m.root[0] * .95, p[1], p[2] + m.root[2] * .95)
            out.append(message('/VMC/Ext/Bone/Pos', unity_name(b), *[float(x) for x in p], *[float(x) for x in q]))
        for k, v in m.expr.items():
            out.append(message('/VMC/Ext/Blend/Val', FACE0.get(k, k), float(v)))
        for k, v in m.arkit.items():
            out.append(message('/VMC/Ext/Blend/Val', k[0].upper() + k[1:], float(v)))
        out.append(message('/VMC/Ext/Blend/Apply'))
        self.osc.bundle(out)
        self.frames += 1

    def status(self):
        return {'output': 'VMC', 'address': '%s:%d' % self.osc.to, 'state': 'sending', 'on': True, 'frames': self.frames}

    def stop(self):
        self.osc.close()
