"""A pretend person in a pretend room: what a camera and a headset with trackers would each say about the same movement.
The camera is late, shaky, turned against the headset's space, and thinks the person is a little shorter."""
import numpy as np

from streamavatar import quat as Q
from streamavatar.motion import GROUPS, Motion, relaxed, world_turns
from streamavatar.trackers import hybrid as H
from streamavatar.trackers.align import spin, turn
from streamavatar.trackers.body import Body
from streamavatar.trackers.reader import Raw

ax = Q.axis


def moving(t, still=False, squat=0.0):
    """(bones, hips place) of the real person."""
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


class Room:
    def __init__(self, theta=1.1, shift=(0.8, 0.12, -1.9), late=0.09, height=1.75, shrink=0.94, noise=0.012, seed=0):
        self.theta, self.shift, self.late, self.shrink, self.noise = theta, np.array(shift, float), late, shrink, noise
        self.body, self.rng, self.mount, self.still = Body(height), np.random.default_rng(seed), {}, False
        self.wander, self.squat = {}, 0.0
        self.blind = set()  # parts the camera can't see

    def truth(self, t):
        bones, xz = moving(t, self.still, self.squat)
        at = self.body.joints(bones, (xz[0], 0, xz[2]))
        low = min(at[k][1] for k in ('leftToe', 'rightToe'))
        hips = np.array([xz[0], -low, xz[2]])
        return bones, hips, self.body.joints(bones, hips)

    def camera(self, t):
        """The pose from a picture stamped t, which really shows the moment t - late."""
        bones, hips, at = self.truth(t - self.late)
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

    def raw(self, p, q):
        return spin(-self.theta, p - self.shift), Q.mul(turn(-self.theta), q)

    def device(self, t, role, kind=None, **more):
        """A device worn at a joint, in SteamVR's raw space."""
        kind = kind or {'head': 'headset', 'leftHand': 'controller', 'rightHand': 'controller'}.get(role, 'tracker')
        bones, _, at = self.truth(t)
        W, side = world_turns(bones), 'left' if role.startswith('left') else 'right' if role.startswith('right') else None
        off_p, off_q = H._nominal(kind, side)
        if off_q is None:  # a tracker strapped on any way round, a few centimetres from the joint
            if role not in self.mount:
                r = np.random.default_rng(len(self.mount) + 5)
                self.mount[role] = r.normal(0, 0.03, 3), Q.unit(r.normal(size=4))
            off_p, off_q = self.mount[role]
        q = Q.mul(W[H.BONE[role]], Q.conj(off_q))
        p = at[H.JOINT[role]] - Q.rot(q, off_p)
        shake = more.pop('shake', 0.0007)
        p, q = self.raw(p + self.rng.normal(0, shake, 3), Q.mul(q, ax(self.rng.normal(size=3), self.rng.normal(0, shake * 2))))
        return Raw(more.pop('id', f'{kind}-{role}'), kind, p, q, side if kind == 'controller' else None, role if kind == 'tracker' and not more.pop('nameless', False) else None, more.pop('name', kind), more.pop('maker', 'lighthouse'), **more)

    @property
    def floor(self):
        return np.array([0.0, self.shift[1], 0.0]), Q.ID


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
            a, b = world_turns(self.room.truth(t)[0]), world_turns(m.bones)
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
