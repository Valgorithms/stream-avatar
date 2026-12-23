"""Where a camera and a headset would each say the person is. The headset's space is turned and moved against the camera's."""
import numpy as np

from .. import quat as Q
from ..motion import Motion
from ..trackers import hybrid as H
from ..trackers.align import spin, turn
from ..trackers.body import Body, turns
from ..trackers.reader import Raw
from .person import Acted

ax = Q.axis


class Room:
    def __init__(self, person=None, theta=1.1, shift=(0.8, 0.12, -1.9), late=0.09, shrink=0.94, noise=0.012, seed=0):
        self.person, self.theta, self.shift, self.late, self.shrink, self.noise = person or Acted(), theta, np.array(shift, float), late, shrink, noise
        self.rng, self.mount, self.wander = np.random.default_rng(seed), {}, {}
        self.blind = set()  # parts the camera can't see

    def camera(self, t):
        """What tracking a picture stamped t would give, worked out with no picture. It really shows the moment t - late."""
        bones, hips, at, _ = self.person.at(t - self.late)
        m = Motion(t)

        def n(key, size):  # a filtered camera wanders rather than shakes
            x = self.wander[key] = self.wander.get(key, np.zeros(3)) * 0.93 + self.rng.normal(0, size * 0.37, 3)
            return x
        m.bones = {b: Q.mul(q, ax(v, Q.norm(v))) for b, q in bones.items() for v in [n(b, 0.03)]}
        off = n('root', self.noise) * (1, 1, 4)  # depth is a camera's weak side
        m.joints = {j: (p + off * (1, 0, 1) + n('at ' + j, self.noise)) * self.shrink for j, p in at.items()}
        m.root = np.array([hips[0] + off[0], 0, hips[2] + off[2]]) / 0.95
        how = {p: 'inferred' if p in self.blind else 'seen' for p in ('torso', 'head', 'leftArm', 'rightArm', 'legs', 'leftFingers', 'rightFingers')}
        m.extra = {'how': how, 'confidence': {p: 0.2 if p in self.blind else 0.9 for p in ('torso', 'head', 'leftArm', 'rightArm', 'legs')}}
        m.live = {p: 1.0 for p in (*how, 'face')}
        m.expr = {'aa': 0.5}
        return m

    def raw(self, p, q=Q.ID):
        """From the true place to the headset's own space."""
        return spin(-self.theta, np.asarray(p, float) - self.shift), Q.mul(turn(-self.theta), q)

    def back(self, p, q=Q.ID):
        """From the headset's own space to the true place."""
        return spin(self.theta, np.asarray(p, float)) + self.shift, Q.mul(turn(self.theta), q)

    def worn(self, truth, role, kind, shake=0.0007):
        """(place, turn) in the headset's space of a device worn on a body part."""
        side = 'left' if role.startswith('left') else 'right' if role.startswith('right') else None
        off_p, off_q = H._nominal(kind, side)
        if off_q is None:  # a tracker strapped on any way round, a few centimetres from the joint
            if role not in self.mount:
                r = np.random.default_rng(len(self.mount) + 5)
                self.mount[role] = r.normal(0, 0.03, 3), Q.unit(r.normal(size=4))
            off_p, off_q = self.mount[role]
        q = Q.mul(turns(truth.bones)[H.BONE[role]], Q.conj(off_q))
        p = truth.joints[H.JOINT[role]] - Q.rot(q, off_p)
        return self.raw(p + self.rng.normal(0, shake, 3), Q.mul(q, ax(self.rng.normal(size=3), self.rng.normal(0, shake * 2))))

    def device(self, t, role, kind=None, **more):
        """A device as the app's own reader hands it on."""
        kind = kind or {'head': 'headset', 'leftHand': 'controller', 'rightHand': 'controller'}.get(role, 'tracker')
        p, q = self.worn(self.person.at(t), role, kind, more.pop('shake', 0.0007))
        side = {'leftHand': 'left', 'rightHand': 'right'}.get(role) if kind == 'controller' else None
        return Raw(more.pop('id', f'{kind}-{role}'), kind, p, q, side, role if kind == 'tracker' and not more.pop('nameless', False) else None, more.pop('name', kind), more.pop('maker', 'lighthouse'), **more)

    @property
    def floor(self):
        return np.array([0.0, self.shift[1], 0.0]), Q.ID


def guessed_legs(truth, height):
    """Legs as a headset program makes them up: under the hips, nearly straight, whatever the real ones do."""
    b = Body(height)
    face = Q.twist(turns(truth.bones)['hips'], (0, 1, 0))[1]
    bones = {**truth.bones, 'hips': face, **{s + k: Q.ID for s in ('left', 'right') for k in ('UpperLeg', 'LowerLeg', 'Foot')}}
    j = b.joints(bones, truth.joints['hips'])
    low = min(j['leftToe'][1], j['rightToe'][1])
    legs = {k: p - (0, low, 0) for k, p in j.items() if k.endswith(('Knee', 'Ankle', 'Toe'))}
    return truth._replace(bones=bones, joints={**truth.joints, **legs})
