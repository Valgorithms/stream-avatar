"""Puts a body between the places that devices measured: hips, spine, neck, arms and legs of your own size."""
import numpy as np

from .. import quat as Q
from ..motion import _JOINT, _LINK, BONES, PARENT

X, Y, Z = np.eye(3)
SIDE = {'left': 1.0, 'right': -1.0}
MAIN = [b for b in BONES if b in _LINK]
LINKS = {b: np.array(v[1], float) for b, v in _LINK.items()}
ORDER = [b for b in BONES if b in _LINK] + ['leftToe', 'rightToe']


class Body:
    def __init__(self, height=1.7):
        self.height, self.arm, self.leg = height, 1.0, 1.0

    def link(self, b):
        return LINKS[b] * self.height * (self.arm if b.endswith(('LowerArm', 'Hand')) else self.leg if b.endswith(('LowerLeg', 'Foot')) else 1.0)

    def places(self, bones, hips, W=None):
        """Where each bone starts, in metres."""
        W, at = W or turns(bones), {'hips': np.asarray(hips, float)}
        for b in ORDER:
            if b != 'hips':
                p = _LINK[b][0]
                at[b] = at[p] + Q.rot(W[p], self.link(b))
        return at

    def joints(self, bones, hips):
        at = self.places(bones, hips)
        return {j: at[b] for j, b in _JOINT.items()}

    def standing(self):
        """Hip height with straight legs."""
        return -(self.link('leftUpperLeg') + self.link('leftLowerLeg') + self.link('leftFoot'))[1] + 0.035 * self.height


def turn_y(a):
    return Q.axis(Y, a)


def turns(bones):
    """Turns in the room of the body's main bones. Fingers don't matter here, and leaving them out saves most of the work."""
    out = {}
    for b in MAIN:
        q, p = bones.get(b, Q.ID), PARENT.get(b)
        out[b] = Q.mul(out[p], q) if p else q
    return out


def mix(bones, new, k):
    for b, q in new.items():
        bones[b] = Q.slerp(bones.get(b, Q.ID), q, k) if k < 0.999 else q


def bend_back(bones, q_hips, q_chest, k):
    """Share a turn of the chest between the two spine bones."""
    half = Q.scale(Q.mul(Q.conj(q_hips), q_chest), 0.5, 0.9)
    mix(bones, {'spine': half, 'chest': half}, k)


def look(bones, W, q_head, k):
    rel = Q.scale(Q.mul(Q.conj(W['chest']), q_head), 1.0, 1.5)
    neck = Q.scale(rel, 0.4)
    mix(bones, {'neck': neck, 'head': Q.mul(Q.conj(neck), rel)}, k)


class Limb:
    """An arm or a leg between two known ends. Which way the elbow or knee points is carried along smoothly, because a
    straight limb doesn't show it."""

    def __init__(self):
        self.side = self.way = None

    def __call__(self, a, c, l1, l2, hint, axis, trust, dt):
        """a, c: the ends. hint: about where the middle is. axis: what the middle turned about before.
        trust: how many metres aside the hint has to be before it counts more than that.
        Returns (upper part, lower part, axis), each part as a vector."""
        d = c - a
        n = Q.norm(d)
        u = Q.unit(d, -Y)
        n = float(np.clip(n, abs(l1 - l2) + 0.02, (l1 + l2) * 0.9995))
        side = hint - a
        side = side - u * float(side @ u) + trust * Q.unit(Q.cross(u, axis), Z)
        self.side = side if self.side is None else self.side + (side - self.side) * (1 - np.exp(-dt / 0.06))
        s = self.side - u * float(self.side @ u)
        s = Q.unit(s, Q.unit(Q.cross(u, axis), Z))
        if self.way is not None:  # on its way from one side to the other the middle goes round, not through the limb, which would look like a jump
            was = Q.unit(self.way - u * float(self.way @ u), s)
            turn, most = float(np.arctan2(np.cross(was, s) @ u, was @ s)), 9.0 * min(dt, 0.05)
            if abs(turn) > most:
                turn = np.copysign(most, turn)
                s = was * np.cos(turn) + np.cross(u, was) * np.sin(turn)
        self.way = s
        x = (l1 * l1 - l2 * l2 + n * n) / (2 * n)
        up = u * x + s * np.sqrt(max(0.0, l1 * l1 - x * x))
        return up, u * n - up, Q.cross(s, u)


def halves(W, limb):
    """Which way the two halves of an arm or leg point."""
    way = X * SIDE[limb[:-3]] if limb.endswith('Arm') else -Y
    return Q.rot(W[limb[:-3] + 'Upper' + limb[-3:]], way), Q.rot(W[limb[:-3] + 'Lower' + limb[-3:]], way)


def parts(body, limb):
    """Lengths of the two halves for a person of average build."""
    a, b = (limb[:-3] + 'LowerArm', limb[:-3] + 'Hand') if limb.endswith('Arm') else (limb[:-3] + 'LowerLeg', limb[:-3] + 'Foot')
    i = 0 if limb.endswith('Arm') else 1
    return abs(LINKS[a][i]) * body.height, abs(LINKS[b][i]) * body.height


def elbow_side(s, hand):
    """Which way an elbow points that nobody sees, by where the hand is. hand: from the shoulder, in the chest's own directions,
    in arm lengths. Hanging or reaching low it points back, in front of the chest down, and with the hand near the head outwards."""
    at = np.array([np.interp(hand[1], (-0.7, -0.2, 0.3), v) for v in ((0.3, 0.55, 0.9), (-0.3, -0.75, -0.4), (-0.9, -0.35, -0.2))])
    return at * (SIDE[s], 1, 1)


def reach(body, limb, size, bones, s, W, start, wrist, elbow, trust, q_hand, k, dt):
    """An arm to a measured wrist. start: the shoulder. size: how long the arm is against an average one. q_hand may be None: the hand then keeps its turn against the forearm."""
    sign = SIDE[s]
    rest = X * sign
    up, fore, n = limb(start, wrist, *(x * size for x in parts(body, s + 'Arm')), elbow, Q.rot(W[s + 'UpperArm'], -Y * sign), trust, dt)
    q_up, q_lo = Q.align(rest, -Y * sign, up, n), Q.align(rest, -Y * sign, fore, n)
    new = {s + 'UpperArm': Q.mul(Q.conj(W[s + 'Shoulder']), q_up), s + 'LowerArm': Q.mul(Q.conj(q_up), q_lo)}
    if q_hand is not None:
        rel = Q.mul(Q.conj(q_lo), q_hand)
        swing, tw = Q.twist(rel, X)
        q_lo2 = Q.mul(q_lo, Q.scale(tw, 0.55, 1.4))
        new[s + 'LowerArm'] = Q.mul(Q.conj(q_up), q_lo2)
        new[s + 'Hand'] = Q.mul(Q.conj(q_lo2), Q.mul(Q.mul(q_lo, Q.scale(swing, 1.0, 1.5)), Q.scale(tw, 1.0, 2.6)))
    mix(bones, new, k)


def stand(body, limb, size, bones, s, W, start, ankle, knee, q_foot, k, dt):
    """A leg to a measured ankle."""
    thigh, shin, n = limb(start, ankle, *(x * size for x in parts(body, s + 'Leg')), knee, Q.rot(W['hips'], X), 0.15, dt)
    q_up, q_lo = Q.align(-Y, X, thigh, n), Q.align(-Y, X, shin, n)
    foot = q_foot if q_foot is not None else W[s + 'Foot']
    mix(bones, {s + 'UpperLeg': Q.mul(Q.conj(W['hips']), q_up), s + 'LowerLeg': Q.mul(Q.conj(q_up), q_lo), s + 'Foot': Q.mul(Q.conj(q_lo), foot)}, k)
