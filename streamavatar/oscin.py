"""Hands, face and controls from other programs over OSC (gloves, phone apps, Leap Motion bridges, stream decks).

Own addresses, everything 0 to 1 unless noted:
  /avatar/hand/left/curl      5 floats: thumb, index, middle, ring, little (0 open, 1 closed)
  /avatar/hand/left/turn      4 floats: the hand bone's turn against the forearm, as a quaternion x y z w
  /avatar/face/<name>         1 float: a face strength, such as aa, blinkLeft, happy or jawOpen
  /avatar/control/<name>      1 float: move_x, move_y, turn, jump, menu (for SteamVR without a headset)
VMC protocol messages for fingers, hands and face (/VMC/Ext/Bone/Pos, /VMC/Ext/Blend/Val) are understood too.
"""
import math
import socket
import threading
import time

import numpy as np
from pythonosc.osc_bundle import OscBundle
from pythonosc.osc_message import OscMessage

from . import quat as Q
from .detect import FACE_NAMES
from .motion import GROUP_OF, Motion
from .outputs.vmc import FACE0, unity_name

HOLD = 0.6
_BONES = {unity_name(b): b for b in GROUP_OF}
_FACES = {v: k for k, v in FACE0.items()}
_ARKIT = {n.lower(): n for n in FACE_NAMES}
CONTROLS = ('move_x', 'move_y', 'turn', 'jump', 'menu')


def curled(side, curls):
    """Finger bones from five strengths: thumb to little finger, 0 open to 1 closed."""
    d, out = -1 if side == 'left' else 1, {}
    for f, c in zip(('Thumb', 'Index', 'Middle', 'Ring', 'Little'), curls):
        c = min(1, max(0, c))
        for j, k in ((('Metacarpal', .35), ('Proximal', .6), ('Distal', .7)) if f == 'Thumb' else (('Proximal', 1.35), ('Intermediate', 1.6), ('Distal', 1.0))):
            out[f'{side}{f}{j}'] = Q.axis((0, d, 0) if f == 'Thumb' else (0, 0, d), c * k)
    return out


class OscIn:
    def __init__(self, port, metrics, host='127.0.0.1'):
        self.s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.s.bind((host, port))
        self.s.settimeout(0.5)
        self.port, self.metrics, self.got, self._stop, self.controls = port, metrics, {}, False, {}
        self.messages = 0
        threading.Thread(target=self._run, name='osc in', daemon=True).start()

    def _run(self):
        while not self._stop:
            try:
                d, _ = self.s.recvfrom(65536)
            except TimeoutError:
                continue
            except OSError:
                return
            try:
                self.take(d)
            except Exception:  # anything can arrive on a network port
                self.metrics.count('unreadable osc messages')

    def take(self, d):
        if OscBundle.dgram_is_bundle(d):
            self._bundle(OscBundle(d))
        else:
            self._one(OscMessage(d))

    def _bundle(self, b):
        for x in b:
            self._bundle(x) if isinstance(x, OscBundle) else self._one(x)

    def _one(self, m):
        now, a, p = time.monotonic(), m.address.split('/')[1:], list(m.params)
        num = lambda v: float(v) if isinstance(v, (int, float)) and math.isfinite(v) else 0.0
        part = lambda k: self.got.setdefault(k, {'bones': {}, 'expr': {}, 'arkit': {}, 't': now})
        self.messages += 1
        if a[0] == 'avatar' and len(a) == 4 and a[1] == 'hand' and a[2] in ('left', 'right'):
            s = a[2]
            if a[3] == 'curl' and len(p) >= 5:
                g = part(s + 'Fingers')
                g['bones'].update(curled(s, [num(c) for c in p[:5]]))
                g['t'] = now
            elif a[3] == 'turn' and len(p) >= 4:
                q = np.array([num(x) for x in p[:4]])
                if np.linalg.norm(q) > .1:
                    part(s + 'Hand')['bones'][s + 'Hand'] = Q.unit(q)
                    self.got[s + 'Hand']['t'] = now
        elif a[0] == 'avatar' and len(a) == 3 and a[1] == 'face' and p:
            self._face(part('face'), a[2], num(p[0]), now)
        elif a[0] == 'avatar' and len(a) == 3 and a[1] == 'control' and a[2] in CONTROLS and p:
            self.controls[a[2]] = (now, min(1, max(-1, num(p[0]))))
        elif a[:3] == ['VMC', 'Ext', 'Bone'] and len(p) >= 8 and p[0] in _BONES:
            b = _BONES[p[0]]
            key = b[:4] if b.startswith('left') else 'right'
            if not GROUP_OF[b].endswith('Fingers') and b not in ('leftHand', 'rightHand'):
                return
            q = np.array([num(x) for x in p[4:8]])
            if np.linalg.norm(q) > .1:
                g = part(b if b.endswith('Hand') else ('left' if key == 'left' else 'right') + 'Fingers')
                g['bones'][b], g['t'] = Q.unity(Q.unit(q)), now
        elif a[:3] == ['VMC', 'Ext', 'Blend'] and a[-1] == 'Val' and len(p) >= 2:
            n = str(p[0])
            self._face(part('face'), _FACES.get(n, n), num(p[1]), now)

    def _face(self, g, name, v, now):
        v = min(1, max(0, v))
        if name.lower() in _ARKIT:
            g['arkit'][_ARKIT[name.lower()]] = v
        elif len(name) < 48 and len(g['expr']) < 80:
            g['expr'][name] = v
        g['t'] = now

    def motion(self, now):
        m = Motion(now)
        for k, g in list(self.got.items()):
            if now - g['t'] > HOLD:
                continue
            m.bones.update(g['bones'])
            m.expr.update(g['expr'])
            m.arkit.update(g['arkit'])
            if k in GROUP_OF:
                m.extra.setdefault('hands', {})[k] = g['bones'][k]
                del m.bones[k]
            else:
                m.live[k] = 1.0
        return m if m.live or m.extra else None

    def control(self, now):
        return {k: v for k, (t, v) in self.controls.items() if now - t < HOLD}

    def status(self):
        now = time.monotonic()
        return {'port': self.port, 'messages': self.messages, 'receiving': [k for k, g in self.got.items() if now - g['t'] < HOLD]}

    def stop(self):
        self._stop = True
        self.s.close()
