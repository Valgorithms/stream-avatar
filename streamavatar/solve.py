"""Turns tracked points into bone turns, face strengths and a position in the room."""
import numpy as np

from . import quat as Q
from .detect import FACE_NAMES
from .filters import Gate, OneEuro
from .infer import Legs, Still
from .motion import FINGERS, Motion, joints_from, relaxed

X, Y, Z = np.eye(3)
NARROW = (0.55, 0.85)  # hips, shoulders
LEGS = (('thigh', ((23, 25, (25, 27, 29, 31)), (24, 26, (26, 28, 30, 32)))), ('shin', ((25, 27, (27, 29, 31)), (26, 28, (28, 30, 32)))))
FLIP = np.array([1.0, -1.0, -1.0])  # camera space (x right, y down, z away) to ours (y up, z towards the camera)
SIDES = {'left': dict(sh=11, el=13, wr=15, pk=17, ix=19, hip=23, kn=25, an=27, heel=29, toe=31, sign=1.0),
         'right': dict(sh=12, el=14, wr=16, pk=18, ix=20, hip=24, kn=26, an=28, heel=30, toe=32, sign=-1.0)}
FINGER_HOLD = 0.45       # seconds to hold & gently decay fingers on brief occlusion
FINGER_HOLD_FLAT = 0.08  # brief flat hold before decaying toward relaxed
FINGER_DECAY_TAU = 0.30  # exponential decay time constant toward relaxed pose
DIP_PIP_RATIO = 0.67     # anatomical DIP/PIP flexion coupling ratio
_IX = {n: i for i, n in enumerate(FACE_NAMES)}


def smooth(x, lo, hi):
    x = np.clip((x - lo) / (hi - lo), 0, 1)
    return x * x * (3 - 2 * x)


class Solver:
    def __init__(self, fov=60.0, tilt=None, height=1.7, smoothing=1.0, deadzone=None, lower_body='auto'):
        self.fov, self.tilt, self.height = fov, tilt, height
        k = max(0.05, smoothing)
        self.f_body, self.f_vis = OneEuro(1.6 / k, 1.6), OneEuro(1.5, 0.0)
        self.f_root = OneEuro(0.8 / k, 0.8)
        self.f_hand = {s: OneEuro(2.2 / k, 6.0) for s in SIDES}
        self.f_face, self.f_head = OneEuro(5.0 / k, 2.0), OneEuro(1.8 / k, 1.5)
        self.gates = {n: Gate() for n in ('legs', 'leftArm', 'rightArm', 'hips')}
        self.gates.update(left=Gate(0.7, 0.4, 0.2), right=Gate(0.7, 0.4, 0.2))
        self.last_fingers, self.normals = {}, {}
        self.neutral = {'head': Q.ID, 'root': None, 'shapes': None}
        self._level, self._levels, self.long = 0.0, [], {}
        self._recenter = False
        self._from_hips, self._recenter = True, False
        self.still, self.legs, self._high = Still(deadzone), Legs(lower_body), None
        self._stand, self.frame = None, None  # frame: turn from this camera's view to the first camera's

    def recenter(self):
        """The next good frame becomes 'standing in the middle, looking ahead, face at rest'."""
        self._recenter = True

    # ---- body
    def solve(self, t, size, body, hands=None, face=None):
        m = Motion(t)
        if body is None:
            return m
        w = body.world * FLIP
        vis = np.clip(self.f_vis(body.vis[:, None], t)[:, 0], 0, 1)
        T, f = self._place(size, body)
        w = self._lengths(w, body, vis, T, f)
        w = self._levelled(w, vis)
        if self.frame is not None:
            w = w @ self.frame.T
        w = self.still(w, vis, t, T[2] if T is not None else 2.0)
        w = self.f_body(w, t, vis * np.clip(0.008 / np.maximum(self.still.noise, 1e-4), 0.12, 1))
        # The model marks hips and shoulders near the skin; the joints that turn sit further in.
        w = w.copy()
        for a, b, k in ((23, 24, NARROW[0]), (11, 12, NARROW[1])):
            c, h = (w[a] + w[b]) / 2, (w[a] - w[b]) / 2
            w[a], w[b] = c + h * k, c - h * k
        P = lambda i: w[i]
        mid = lambda a, b: (w[a] + w[b]) / 2
        hips_ok = self.gates['hips'](min(vis[23], vis[24]), t)
        shoulders = P(11) - P(12)
        spine = mid(11, 12) - mid(23, 24) if hips_ok else Y
        legs_ok = self.gates['legs'](min(vis[25], vis[26], max(vis[27], vis[28])), t) and hips_ok

        # Torso
        if hips_ok:
            across = Q.unit(P(23) - P(24)) * 0.65 + Q.unit(shoulders) * 0.35
            up = Q.unit(Q.unit(spine) + Y)
        else:
            across, up = Q.unit(shoulders) * (1, 0.25, 1), Y
        q_hips = Q.align(X, Y, across, up)
        q_chest = Q.align(Y, X, spine if hips_ok else Y + 0.35 * Q.cross(Q.unit(shoulders), Q.unit(across)), shoulders)
        rel = Q.mul(Q.conj(q_hips), q_chest)
        half = Q.scale(rel, 0.5, 0.9)
        m.bones.update(hips=q_hips, spine=half, chest=half)
        q_chest = Q.mul(Q.mul(q_hips, half), half)
        m.live['torso'] = 1.0

        # Head
        q_head = self._head(t, w, vis, face)
        if q_head is not None:
            rel = Q.scale(Q.mul(Q.conj(q_chest), q_head), 1.0, 1.35)
            neck = Q.scale(rel, 0.4)
            m.bones.update(neck=neck, head=Q.mul(Q.conj(neck), rel))
            m.live['head'] = 1.0

        # Arms and hands
        for s, i in SIDES.items():
            hand = (hands or {}).get(s)
            if not self.gates[s + 'Arm'](min(vis[i['sh']], vis[i['el']]), t):
                self.normals.pop(s + 'A', None)
                continue
            hand_w = self._arm(m, t, s, i, w, vis, q_chest, hand)
            m.live[s + 'Arm'] = 1.0
            self._fingers(m, t, s, hand, hand_w)

        # Legs
        if legs_ok:
            for s, i in SIDES.items():
                self._leg(m, s, i, w, q_hips)
            m.live['legs'] = 1.0

        how = {'torso': 'seen' if hips_ok else 'inferred', 'legs': 'seen' if legs_ok else 'inferred', 'head': 'seen' if q_head is not None else 'resting', 'face': 'seen' if face is not None else 'resting'}
        how.update({s + 'Arm': 'seen' if m.live.get(s + 'Arm') else 'resting' for s in SIDES})
        how.update({s + 'Fingers': 'seen' if m.live.get(s + 'Fingers') else 'resting' for s in SIDES})
        self._root(m, t, T, w, hips_ok)
        if face is not None:
            self._face(m, t, face)
        m.joints = self._joints(w, m, hips_ok, legs_ok)
        if not legs_ok:
            m.bones.update(self.legs(m.bones, m.root[[0, 2]] if m.root is not None else (0.0, 0.0), m.extra.get('drop', 0.0), t))
            m.live['legs'] = 1.0
            m.joints = joints_from(m.bones, self.height)
            if m.root is not None:
                m.joints = {k: v + m.root * 0.53 * self.height for k, v in m.joints.items()}
        else:
            # Seen from the front, a squat hides in depth. How far the hips sank is plain to see, so it decides the bend.
            k = float(smooth(m.extra.get('drop', 0.0), 0.07, 0.17)) * 0.8
            if k > 0 and abs(w[27][1] - w[28][1]) < 0.1:
                g = self.legs(m.bones, m.root[[0, 2]] if m.root is not None else (0.0, 0.0), m.extra['drop'], t)
                for b, q in g.items():
                    m.bones[b] = Q.slerp(m.bones[b], q, k)
            else:
                self.legs.feet, self.legs.step = None, None
        conf = {'torso': vis[[11, 12, 23, 24]], 'head': vis[:11], 'leftArm': vis[[11, 13, 15]], 'rightArm': vis[[12, 14, 16]], 'legs': vis[23:33]}
        m.extra['how'] = how
        m.extra['confidence'] = {k: round(float(v.mean()), 2) for k, v in conf.items()}
        self._recenter = False
        return m

    def _place(self, size, body):
        """Where the body is from the camera, in metres: the spot that makes the 3D points land on the 2D ones."""
        f = 0.5 * max(size) / np.tan(np.radians(self.fov) / 2)
        use = body.vis > 0.5
        n = int(use.sum())
        if n < 8:
            return None, f
        p, uv = body.world[use], (body.pix[use, :2] - np.array(size) / 2) / f
        A, b = np.zeros((2 * n, 3)), np.empty(2 * n)
        A[0::2, 0], A[0::2, 2], A[1::2, 1], A[1::2, 2] = 1, -uv[:, 0], 1, -uv[:, 1]
        b[0::2], b[1::2] = uv[:, 0] * p[:, 2] - p[:, 0], uv[:, 1] * p[:, 2] - p[:, 1]
        k = np.repeat(body.vis[use], 2)
        T, *_ = np.linalg.lstsq(A * k[:, None], b * k, rcond=None)
        return (T if 0.2 < T[2] < 20 else None), f

    def _lengths(self, w, body, vis, T, f):
        """A thigh that points at the camera looks short, and the model under-reads that depth. Legs don't
        shrink, so length missing from the picture is put back as depth. Lengths are learned as you move."""
        if T is None:
            return w
        out, pix = w.copy(), body.pix[:, :2]
        for name, chains in LEGS:
            known, flat = self.long.setdefault(name, []), {}
            for a, b, _ in chains:
                flat[a] = float(np.hypot(*(pix[b] - pix[a]))) * T[2] / f
                if min(vis[a], vis[b]) > 0.7:
                    known.append(flat[a])
            del known[:-600]
            if len(known) < 12:
                continue
            L = float(np.percentile(known, 92))
            for a, b, moved in chains:
                if min(vis[a], vis[b]) < 0.5:
                    continue
                d, r = out[b] - out[a], min(1.0, flat[a] / L)
                deep, k = L * np.sqrt(1 - r * r), 1 - smooth(r, 0.85, 1.0)
                side = np.sign(d[2]) if abs(d[2]) > 0.02 or name == 'shin' else 1.0
                z = d[2] + (side * deep - d[2]) * k if abs(d[2]) < deep else d[2]
                z *= 1 - 0.5 * smooth(r, 0.85, 1.0)  # and a leg seen at full length is flat to the camera
                g = (min(1.3, flat[a] / max(0.05, float(np.hypot(d[0], d[1])))) - 1) * k
                out[list(moved)] += (d[0] * g, d[1] * g, z - d[2])
        return out

    def _levelled(self, w, vis):
        """Undo a camera that looks up or down, so standing straight is straight."""
        if self.tilt is not None:
            a = np.radians(self.tilt)
        else:
            if vis[[11, 12, 23, 24, 25, 26, 27, 28]].min() > 0.7:
                legs, back = (w[23] + w[24] - w[27] - w[28]) / 2, (w[11] + w[12] - w[23] - w[24]) / 2
                straight = min(Q.unit(w[23] - w[25]) @ Q.unit(w[25] - w[27]), Q.unit(w[24] - w[26]) @ Q.unit(w[26] - w[28]))
                line = legs + back
                if straight > 0.93 and Q.unit(legs) @ Q.unit(back) > 0.9 and abs(line[0]) < 0.25 * line[1]:
                    self._levels = (self._levels + [np.arctan2(line[2], line[1])])[-90:]
                    if len(self._levels) >= 10:
                        self._level += (np.clip(np.median(self._levels), -0.7, 0.7) - self._level) * 0.05 if self._level else np.clip(np.median(self._levels), -0.7, 0.7)
            a = self._level
        return w if abs(a) < 1e-4 else w @ Q.to_matrix(Q.axis(X, self._tilt_now())).T

    def _head(self, t, w, vis, face):
        if face is not None:
            p = face.pix * FLIP
            across = (p[263] - p[33]) + (p[454] - p[234]) * 0.5
            up = p[10] - p[152]
            q = Q.align(X, Y, across, up)
            a = self._tilt_now()
            q = Q.mul(Q.axis(X, a), q)
            if self.frame is not None:
                q = Q.mul(Q.from_matrix(self.frame), q)
        elif vis[[0, 7, 8]].min() > 0.5:
            ears = w[7] - w[8]
            fwd = w[0] - (w[7] + w[8]) / 2
            q = Q.align(X, Z, ears, fwd)
            q = Q.mul(q, Q.axis(X, -0.32))  # the nose sits below the ears
        else:
            return None
        if self._recenter:
            sw, tw = Q.twist(q, Y)
            self.neutral['head'] = Q.conj(q)
        q = Q.mul(q, self.neutral['head'])
        if self.f_head.x is not None and q @ self.f_head.x[0] < 0:
            q = -q  # the same turn, written the way the filter last saw it
        clear = np.clip(face.size / 60, 0.08, 1) if face is not None else 0.4  # a tiny face shakes
        return Q.unit(self.f_head(q[None], t, np.array([clear]))[0])

    def _tilt_now(self):
        return -(np.radians(self.tilt) if self.tilt is not None else self._level)

    def _arm(self, m, t, s, i, w, vis, q_chest, hand):
        rest, sign = X * i['sign'], i['sign']
        up, fore = w[i['el']] - w[i['sh']], w[i['wr']] - w[i['el']]
        wrist_ok = vis[i['wr']] > 0.35
        if not wrist_ok:
            fore = Q.unit(up) + 0.35 * Z
        shoulder = Q.ID
        lift = float(Q.unit(Q.rot(Q.conj(q_chest), Q.unit(up)))[1])
        if lift > 0.1:  # collar bones rise when an arm goes up
            shoulder = Q.axis((0, 0, sign), (lift - 0.1) * 0.35)
        q_sh = Q.mul(q_chest, shoulder)
        # Bend direction of the elbow; when the arm is straight it can't be seen, so the last one is carried along.
        n = Q.cross(Q.unit(up), Q.unit(fore))
        bend = Q.norm(n)
        carry = Q.rot(Q.mul(Q.between(Q.rot(q_sh, rest), up), q_sh), -Y * sign)
        k = smooth(bend, 0.12, 0.4)
        n = Q.unit(Q.unit(n) * k + Q.unit(carry) * (1 - k) if k < 1 else n)
        if n @ carry < -0.2 and bend < 0.6:
            n = carry
        q_up = Q.align(rest, -Y * sign, up, n)
        q_lo = Q.align(rest, -Y * sign, fore, n)
        q_hand = q_lo
        hand_ok = self.gates[s](hand.score if hand is not None else 0.0, t)
        if hand is not None and hand_ok:
            h = hand.world * FLIP
            h = h @ self._level_matrix().T
            q_hand = _palm(h[9] - h[0], h[5] - h[0], h[17] - h[0], rest, sign)
        elif vis[[i['pk'], i['ix']]].min() > 0.6 and wrist_ok:
            a, b = w[i['ix']] - w[i['wr']], w[i['pk']] - w[i['wr']]
            if Q.norm(Q.cross(a, b)) > 5e-4:
                q_hand = Q.slerp(q_lo, _palm(a + b, a, b, rest, sign), 0.6)
        rel = Q.mul(Q.conj(q_lo), q_hand)
        swing, tw = Q.twist(rel, X)
        swing = Q.scale(swing, 1.0, 1.3)
        q_lo2 = Q.mul(q_lo, Q.scale(tw, 0.55, 1.4))
        q_h = Q.mul(Q.mul(q_lo, swing), Q.scale(tw, 1.0, 2.4))
        m.bones[s + 'Shoulder'] = shoulder
        m.bones[s + 'UpperArm'] = Q.mul(Q.conj(q_sh), q_up)
        m.bones[s + 'LowerArm'] = Q.mul(Q.conj(q_up), q_lo2)
        m.bones[s + 'Hand'] = Q.mul(Q.conj(q_lo2), q_h)
        return q_h

    def _level_matrix(self):
        """From this camera's view to the room: level, and turned to the first camera."""
        R = Q.to_matrix(Q.axis(X, self._tilt_now()))
        return R if self.frame is None else self.frame @ R

    def _fingers(self, m, t, s, hand, _):
        ok = hand is not None and self.gates[s].state
        if not ok:
            held = self.last_fingers.get(s)
            if held is None:
                return
            last_t, last_bones = held
            age = t - last_t
            if age < 0 or age > FINGER_HOLD:
                self.last_fingers.pop(s, None)
                return
            alpha = float(1.0 - np.exp(-max(0.0, age - FINGER_HOLD_FLAT) / FINGER_DECAY_TAU))
            for b, q_held in last_bones.items():
                m.bones[b] = Q.slerp(q_held, relaxed(b), alpha) if alpha > 0.001 else q_held
            m.live[s + 'Fingers'] = float(1.0 - 0.5 * (age / FINGER_HOLD))
            return
        conf = float(smooth(hand.score, 0.45, 0.92))
        trust = np.full(21, 0.25 + 0.75 * conf)
        h = self.f_hand[s](hand.world * FLIP, t, trust)  # only the hand's own shape matters here
        sign = SIDES[s]['sign']
        q = _palm(h[9] - h[0], h[5] - h[0], h[17] - h[0], X * sign, sign)
        inv = Q.to_matrix(Q.conj(q))
        p = (h - h[0]) @ inv.T  # hand flat, palm down, fingers along +-X
        bones = {}
        for f, name in enumerate(FINGERS):
            j = [1 + 4 * f + k for k in range(4)]
            seg = [Q.unit(p[b] - p[a]) for a, b in zip([j[0], j[1], j[2]], [j[1], j[2], j[3]])]
            if name == 'Thumb':
                base = Q.unit(np.array([sign * 0.70, -0.30, 0.65]))
                q0 = Q.scale(Q.between(base, seg[0]), 0.8, 0.8)
                bends = [Q.axis((0, -sign, 0), np.clip(_ang(seg[0], seg[1]), 0, 1.0)), Q.axis((0, -sign, 0), np.clip(_ang(seg[1], seg[2]), 0, 1.3))]
                for b, v in zip(('Metacarpal', 'Proximal', 'Distal'), [q0] + bends):
                    key = f'{s}Thumb{b}'
                    m.bones[key] = bones[key] = v
                continue
            d = seg[0] * (sign, 1, 1)
            curl = np.arctan2(-d[1], d[0])
            curl = float(np.clip(curl if curl > -1.2 else np.pi, -0.35, 1.75))
            spread = float(np.clip(np.arctan2(d[2], max(0.25, np.hypot(d[0], d[1]))), -0.35, 0.35)) * (1 - smooth(curl, 0.6, 1.3))
            pip = float(np.clip(_ang(seg[0], seg[1]), 0.0, 1.9))
            raw_dip = float(np.clip(_ang(seg[1], seg[2]), 0.0, 1.4))
            coupled_dip = float(np.clip(DIP_PIP_RATIO * pip, 0.0, 1.4))
            w_conf = 0.55 * (1.0 - conf)
            w_err = 0.45 * float(smooth(abs(raw_dip - coupled_dip), 0.35, 0.85))
            w = min(0.75, w_conf + (1.0 - w_conf) * w_err)
            dip = raw_dip * (1.0 - w) + coupled_dip * w
            kp, ki, kd = f'{s}{name}Proximal', f'{s}{name}Intermediate', f'{s}{name}Distal'
            m.bones[kp] = bones[kp] = Q.mul(Q.axis((0, -sign, 0), spread), Q.axis((0, 0, -sign), curl))
            m.bones[ki] = bones[ki] = Q.axis((0, 0, -sign), pip)
            m.bones[kd] = bones[kd] = Q.axis((0, 0, -sign), dip)
        self.last_fingers[s] = (t, bones)
        m.live[s + 'Fingers'] = 1.0

    def _leg(self, m, s, i, w, q_hips):
        thigh, shin, foot = w[i['kn']] - w[i['hip']], w[i['an']] - w[i['kn']], w[i['toe']] - w[i['heel']]
        low = min(w[SIDES[q]['an']][1] for q in SIDES)
        if w[i['an']][1] - low < 0.06:  # the foot stands on the floor, so it is nearly flat
            foot = foot * (1, 0.25, 1)
        n = Q.cross(Q.unit(thigh), Q.unit(shin))
        bend = Q.norm(n)
        side = Q.rot(q_hips, X)
        toe_side = Q.cross(Y, Q.unit(foot * (1, 0.2, 1)))  # a planted foot shows where a straight leg faces
        carry = Q.unit(Q.unit(side) + (Q.unit(toe_side) if toe_side @ side > 0.2 else side))
        k = smooth(bend, 0.2, 0.55) if n @ carry > 0 else 0.0
        n = Q.unit(Q.unit(n) * k + carry * (1 - k))
        q_up, q_lo = Q.align(-Y, X, thigh, n), Q.align(-Y, X, shin, n)
        q_foot = Q.align(Z, Y, foot, -shin)
        m.bones[s + 'UpperLeg'] = Q.mul(Q.conj(q_hips), q_up)
        m.bones[s + 'LowerLeg'] = Q.mul(Q.conj(q_up), q_lo)
        m.bones[s + 'Foot'] = Q.scale(Q.mul(Q.conj(q_lo), q_foot), 1.0, 0.9)

    # ---- where the person is
    def _root(self, m, t, T, w, hips_ok):
        """Moving around the room, from how large and where the body looks in the picture. With only the upper
        body in view the shoulders stand in for the hips."""
        if T is None:
            return
        r = (T * FLIP) @ self._level_matrix().T
        if not hips_ok:
            r = r + (w[11] + w[12]) / 2 - (0, 0.5, 0)
        if self.neutral['root'] is None or self._recenter or self._from_hips != hips_ok:
            keep = self.f_root.x[0].copy() if self.f_root.x is not None and not self._recenter and self.neutral['root'] is not None else np.zeros(3)
            self.neutral['root'], self._from_hips = r - keep, hips_ok  # the other reference point: carry on from the same place
            self._stand = self._high = None
        y = -T[1] + (0 if hips_ok else (w[11][1] + w[12][1]) / 2 - 0.5)  # as the camera sees it, before levelling
        self._stand = y if self._stand is None else self._stand + 0.03 * (y - self._stand)
        m.extra['hop'] = 0.10 < y - self._stand < 0.9
        self._high = y if self._high is None else max(y, self._high - 0.0004)
        m.extra['drop'] = max(0.0, (self._high - y - 0.04) / 0.95)
        r = self.f_root((r - self.neutral['root'])[None], t)[0]
        m.extra['camera'] = T
        m.root = np.clip(r / 0.95, -4, 4)
        m.root[1] = 0.0  # the avatar's feet decide its height

    def _joints(self, w, m, hips_ok, legs_ok):
        """Joint places in metres, scaled to the person's real height, for full body trackers."""
        if not (hips_ok and legs_ok):
            return None
        tall = np.linalg.norm((w[11] + w[12]) / 2 - (w[23] + w[24]) / 2) + 0.5 * sum(np.linalg.norm(w[a] - w[b]) for a, b in ((23, 25), (25, 27), (24, 26), (26, 28)))
        k = float(np.clip(self.height * 0.74 / max(0.3, tall), 0.6, 1.7))
        floor = min(w[i][1] for i in (27, 28, 29, 30, 31, 32))
        off = np.array([0, -floor, 0]) + (m.root * 0.95 if m.root is not None else 0)
        g = {n: (w[i] + off) * k for n, i in dict(leftShoulder=11, rightShoulder=12, leftElbow=13, rightElbow=14, leftWrist=15, rightWrist=16, leftHip=23, rightHip=24, leftKnee=25, rightKnee=26, leftAnkle=27, rightAnkle=28, leftToe=31, rightToe=32).items()}
        g['hips'] = (g['leftHip'] + g['rightHip']) / 2
        g['chest'] = g['hips'] * 0.3 + (g['leftShoulder'] + g['rightShoulder']) * 0.35
        neck = (g['leftShoulder'] + g['rightShoulder']) / 2
        ears = ((w[7] + w[8]) / 2 + off) * k
        g['head'] = neck * 0.35 + ears * 0.65
        return g

    # ---- face
    def _face(self, m, t, face):
        v = self.f_face(face.shapes[None].T, t)[:, 0]
        if self._recenter:
            self.neutral['shapes'] = np.minimum(v, 0.6)
        n = self.neutral['shapes']
        if n is not None:
            v = np.clip((v - n) / (1 - n), 0, 1)
        g = lambda k: float(np.clip(v[_IX[k]], 0, 1))
        m.arkit = {k: float(np.clip(v[i], 0, 1)) for k, i in _IX.items() if i}
        m.expr = visemes(g)
        for s in ('Left', 'Right'):
            m.expr['blink' + s] = float(smooth(g('eyeBlink' + s), 0.18, 0.62))
        # Both lids read low when looking down or at a slant; near-equal eyes are treated as one blink.
        if abs(m.expr['blinkLeft'] - m.expr['blinkRight']) < 0.45:
            m.expr['blinkLeft'] = m.expr['blinkRight'] = max(m.expr['blinkLeft'], m.expr['blinkRight']) if max(m.expr['blinkLeft'], m.expr['blinkRight']) > 0.5 else (m.expr['blinkLeft'] + m.expr['blinkRight']) / 2
        m.expr['happy'] = float(smooth((g('mouthSmileLeft') + g('mouthSmileRight')) / 2, 0.35, 0.95)) * 0.7
        m.expr['angry'] = float(smooth((g('browDownLeft') + g('browDownRight')) / 2, 0.5, 1.0)) * 0.6
        m.expr['surprised'] = float(smooth(g('browInnerUp'), 0.6, 1.0)) * 0.5
        yaw = (g('eyeLookOutLeft') - g('eyeLookInLeft') + g('eyeLookInRight') - g('eyeLookOutRight')) / 2
        pitch = (g('eyeLookUpLeft') + g('eyeLookUpRight') - g('eyeLookDownLeft') - g('eyeLookDownRight')) / 2
        m.look = np.array([yaw * 35, pitch * 28])
        m.live['face'] = 1.0


def visemes(g):
    """The five mouth shapes from the lip and jaw strengths."""
    o = float(np.clip((g('jawOpen') - g('mouthClose') * 0.8 - 0.04) * 1.6, 0, 1))
    r = float(np.clip(g('mouthPucker') * 0.9 + g('mouthFunnel') * 1.1 - 0.12, 0, 1))
    w = float(np.clip((g('mouthStretchLeft') + g('mouthStretchRight')) * 0.6 + (g('mouthSmileLeft') + g('mouthSmileRight')) * 0.35, 0, 1))
    out = {'aa': o * (1 - r) * (1 - 0.6 * w), 'oh': o * r, 'ou': r * (1 - o), 'ee': o * w * (1 - r) * 0.8, 'ih': w * (1 - r) * smooth(o, 0.03, 0.2) * (1 - o) * 0.6}
    s = sum(out.values())
    return {k: float(np.clip(x / max(1.0, s), 0, 1)) for k, x in out.items()}


def _palm(mid, index, little, rest, sign):
    return Q.align(rest, Y, mid, Q.cross(index, little) * sign)


def _ang(a, b):
    return float(np.arccos(np.clip(a @ b, -1, 1)))


def _flip_name(n):
    return 'right' + n[4:] if n.startswith('left') else 'left' + n[5:] if n.startswith('right') else n


def _flip_tail(n):
    return n[:-4] + 'Right' if n.endswith('Left') else n[:-5] + 'Left' if n.endswith('Right') else n


def mirrored(m):
    """The avatar as a mirror image: your right hand moves the hand on the same side of the picture."""
    o = Motion(m.t)
    o.bones = {_flip_name(k): np.array([q[0], -q[1], -q[2], q[3]]) for k, q in m.bones.items()}
    o.live = {_flip_name(k): v for k, v in m.live.items()}
    o.root = m.root * (-1, 1, 1) if m.root is not None else None
    o.look = m.look * (-1, 1) if m.look is not None else None
    o.expr, o.arkit = ({_flip_tail(k): v for k, v in d.items()} for d in (m.expr, m.arkit))
    o.joints, o.extra = m.joints, m.extra
    return o
