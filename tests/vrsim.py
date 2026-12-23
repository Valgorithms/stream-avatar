"""Runs hybrid mode in pretend time, against a person whose movement is known. The pretend room itself is part of the app: streamavatar/sim."""
import numpy as np

from streamavatar import quat as Q
from streamavatar.motion import world_turns
from streamavatar.sim.person import Acted
from streamavatar.sim.room import Room
from streamavatar.trackers import hybrid as H


class Play:
    """Runs a Hybrid in pretend time: camera 30 times a second, devices and the avatar 60 times."""

    def __init__(self, room, **cfg):
        from streamavatar.config import DEFAULTS
        from streamavatar.metrics import Metrics
        self.room, self.t, self.sent, self.metrics = room, 100.0, [], Metrics()
        tracking = {**DEFAULTS['tracking'], 'height': 1.75}
        self.h = H.Hybrid({**DEFAULTS['hybrid'], **cfg}, tracking, lambda m: self.sent.append((self.t, m)), self.metrics, clock=lambda: self.t)
        self.n = 0

    def go(self, seconds, roles=(), camera=True, more=None, frozen=None):
        """frozen: {role: moment} for a device that lies still since then."""
        for _ in range(int(seconds * 60)):
            self.t += 1 / 60
            self.n += 1
            if camera and self.n % 2 == 0:
                self.h.camera(self.room.camera(self.t))
            raws = [self.room.device((frozen or {}).get(r, self.t), r, **({'shake': 0.00002} if r in (frozen or {}) else {}), **((more or {}).get(r) or {})) for r in roles]
            self.h.take(self.t, raws, self.room.floor)
            m, send = self.h.step(self.t)
            if send:
                self.sent.append((self.t, m))
        return self

    def error(self, seconds=3, parts=None):
        """Middle error of the last seconds: {bone: degrees}, turns taken in the room."""
        out = {}
        for t, m in [x for x in self.sent if x[0] > self.t - seconds and x[1] is not None][::3]:
            a, b = world_turns(self.room.person.at(t).bones), world_turns(m.bones)
            for k in parts or ('hips', 'chest', 'head', 'leftUpperArm', 'rightUpperArm', 'leftLowerArm', 'rightLowerArm', 'leftHand', 'rightHand', 'leftUpperLeg', 'leftLowerLeg', 'leftFoot', 'rightUpperLeg', 'rightLowerLeg', 'rightFoot'):
                out.setdefault(k, []).append(np.degrees(Q.angle(Q.mul(Q.conj(a[k]), b[k]))))
        return {k: round(float(np.median(v)), 1) for k, v in out.items()}

    def jump(self, since):
        """Biggest turn of a bone, and biggest step of the body in cm, from one picture to the next."""
        s = [x for x in self.sent if x[0] >= since and x[1] is not None]
        turn_, step = 0.0, 0.0
        for (_, a), (_, b) in zip(s, s[1:]):
            A, B = world_turns(a.bones), world_turns(b.bones)
            turn_ = max(turn_, max(float(np.degrees(Q.angle(Q.mul(Q.conj(A[k]), B[k])))) for k in ('hips', 'chest', 'head', 'leftUpperArm', 'leftLowerArm', 'rightUpperArm', 'rightLowerArm', 'leftUpperLeg', 'leftLowerLeg')))
            step = max(step, 100 * float(np.linalg.norm(a.root - b.root)))
        return round(turn_, 1), round(step, 1)
