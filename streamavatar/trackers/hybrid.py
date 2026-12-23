"""Combines real devices with the cameras, body part by body part, while devices come and go.

Who leads a part, from first to last:
  1. a device that measures it: headset, controller, tracked hand, body tracker
  2. a camera that sees it
  3. a device that only guesses it, such as the legs a Quest works out from your head and hands
  4. the camera's own guess for what it can't see
A device that is asleep, put down, lost, or at odds with everything else hands its part on, and takes it back later.
Every change is eased. Devices that lead nothing still help to line the spaces up (align.py).
"""
import threading
import time
from collections import deque

import numpy as np

from .. import quat as Q
from ..infer import Legs
from ..motion import GROUPS, Motion, relaxed
from ..oscin import curled
from . import body as B
from .align import Align, wrap, yaw_of
from .reader import GUESSERS

PART = {'head': 'head', 'leftHand': 'leftArm', 'rightHand': 'rightArm', 'leftElbow': 'leftArm', 'rightElbow': 'rightArm', 'hips': 'torso', 'chest': 'torso', 'leftFoot': 'legs', 'rightFoot': 'legs', 'leftKnee': 'legs', 'rightKnee': 'legs'}
JOINT = {'head': 'head', 'leftHand': 'leftWrist', 'rightHand': 'rightWrist', 'leftElbow': 'leftElbow', 'rightElbow': 'rightElbow', 'hips': 'hips', 'chest': 'chest', 'leftFoot': 'leftAnkle', 'rightFoot': 'rightAnkle', 'leftKnee': 'leftKnee', 'rightKnee': 'rightKnee'}
BONE = {'head': 'head', 'leftHand': 'leftHand', 'rightHand': 'rightHand', 'leftElbow': 'leftUpperArm', 'rightElbow': 'rightUpperArm', 'hips': 'hips', 'chest': 'chest', 'leftFoot': 'leftFoot', 'rightFoot': 'rightFoot', 'leftKnee': 'leftLowerLeg', 'rightKnee': 'rightLowerLeg'}
PARTS = ('torso', 'head', 'leftArm', 'rightArm', 'legs', 'leftFingers', 'rightFingers')
BACK = Q.axis((0, 1, 0), np.pi)  # devices face -Z, the avatar +Z
GONE = 0.25  # seconds a device may be unseen before its part moves on


def _nominal(kind, side):
    """Where the joint sits as seen from the device, and the bone's turn against it. Trackers are worn any way round, so theirs is learned."""
    if kind == 'headset':
        return np.array([0.0, -0.07, 0.09]), BACK
    if kind == 'controller':
        s = 1.0 if side == 'left' else -1.0
        return np.array([0.0, -0.01, 0.11]), Q.mul(BACK, Q.conj(Q.align((0, 0, 1), (1, 0, 0), (s, 0, 0), (0, 0, -s))))
    return np.zeros(3), None


class Device:
    def __init__(self, raw, now):
        self.id, self.kind, self.name, self.maker, self.first = raw.id, raw.kind, raw.name, raw.maker, now
        self.side, self.role, self.raw, self.seen, self.fine = None, None, raw, now, -1e9
        self.hist, self.w, self.state, self.lead, self.last = deque(maxlen=720), 0.0, 'new', False, None
        self.off_p, self.off_q, self.learned, self.still, self.odd, self.odd_since, self.next_look = np.zeros(3), None, 0, False, None, None, 0.0
        self.away_since, self.away_at = None, 0.0  # a headset far from the head that the camera sees
        self.level, self.curls, self.curls_at, self.finger_w, self.votes = 0, None, -1e9, 0.0, {}

    def take(self, r, now):
        if r.side and r.side != self.side:  # SteamVR may swap which hand a controller is
            self.side, self.w = r.side, 0.0
            self.off_p, self.off_q = _nominal(self.kind, r.side)
            self.role = r.side + 'Hand'
        if self.off_q is None and self.kind == 'headset':
            self.off_p, self.off_q = _nominal('headset', None)
            self.role = 'head'
        if r.role and self.role is None:
            self.role = r.role
        self.raw, self.seen = r, now
        if r.ok:
            if self.hist and now - self.hist[-1][0] < 0.1 and Q.norm(r.p - self.hist[-1][1]) > 0.25 + 12 * (now - self.hist[-1][0]):
                self.w = 0.0  # it jumped: come in again from the start
                self.hist.clear()
            self.fine = now
            self.hist.append((now, r.p, r.q))
        if r.curls is not None:
            self.curls, self.level, self.curls_at = r.curls, r.level, now

    def at(self, t):
        """(place, turn) at an earlier moment."""
        h = self.hist
        if not h or t < h[0][0] - 0.05 or t > h[-1][0] + 0.05:
            return None
        i = len(h) - 1
        while i > 0 and h[i][0] > t:
            i -= 1
        a, b = h[i], h[min(i + 1, len(h) - 1)]
        k = float(np.clip((t - a[0]) / (b[0] - a[0]), 0, 1)) if b[0] > a[0] else 0.0
        return a[1] + (b[1] - a[1]) * k, a[2] if k < 0.5 else b[2]

    def joint(self, p, q):
        return p + Q.rot(q, self.off_p)

    def rest_check(self, now):
        """A device in use always trembles a little; one on a table doesn't."""
        if now < self.next_look:
            return
        self.next_look = now + 0.25
        h = [x for x in list(self.hist)[-200:] if now - x[0] < 2.0]
        if len(h) < 20 or h[-1][0] - h[0][0] < 1.6:
            self.still = False
            return
        p, q = np.array([x[1] for x in h]), np.array([x[2] for x in h])
        q = q * np.sign(q @ q[-1])[:, None]
        self.still = float(np.ptp(p, axis=0).max()) < 0.0025 and float(np.ptp(q, axis=0).max()) < 0.004


class Hybrid:
    def __init__(self, cfg, tracking, send, metrics, reader=None, rate=60, clock=time.monotonic):
        self.clock, self._thread = clock, None
        self.send, self.metrics, self.lock, self.rate = send, metrics, threading.RLock(), rate
        self.devices, self.align, self.body, self.legs = {}, Align(), B.Body(tracking['height']), Legs(tracking['lower_body'])
        self.floor, self.cam, self.cam_at, self.cam_w, self.sees, self.flip = 0.0, None, -1e9, 0.0, {}, {}
        self.bones, self.hips, self.t, self.next, self.active, self.up, self.start_xz = None, None, None, {}, False, None, None
        self.joined = -1e9
        self.camtrack, self._stop, self.yaw = {}, False, None
        self.elbows = {'left': 0.0, 'right': 0.0}  # how far the camera's word on each elbow counts
        self.sizes = {s + p: {'now': 1.0, 'off': 0.0, 'start': np.zeros(3), 'seen': -1e9, 'long': deque(maxlen=300), 'spans': deque(maxlen=60)} for s in ('left', 'right') for p in ('Arm', 'Leg')}
        self.limbs, self.heights, self.lift = {s + p: B.Limb() for s in ('left', 'right') for p in ('Arm', 'Leg')}, {}, 0.0
        self.tall, self.eased = False, None
        self.set(cfg, tracking)
        self.reader = reader(self.take) if reader else None

    def start(self):
        self._thread = threading.Thread(target=self._run, name='hybrid', daemon=True)
        self._thread.start()
        return self

    def set(self, cfg, tracking):
        with self.lock:
            self.cfg = cfg
            if abs(self.body.height - tracking['height']) > 1e-6:
                self.body = B.Body(tracking['height'])
            self.legs.mode = tracking['lower_body']

    # ---- what comes in
    def take(self, now, raws, floor):
        """All devices SteamVR has right now. floor: raw space to standing space."""
        with self.lock:
            if floor is not None:
                y = -float(floor[0][1])
                if abs(y - self.floor) > 1e-4:
                    self.floor = y  # in raw space, the floor is at this height
                    self.align.floor(-y)
            if raws and not any(now - d.seen < 5 for d in self.devices.values()):
                self.joined = now
            for r in raws:
                d = self.devices.get(r.id)
                if d is None:
                    d = self.devices[r.id] = Device(r, now)
                    self.metrics.event('info', f'{self._called(d)} joined.')
                d.take(r, now)

    def around(self):
        """Whether any device is there right now."""
        now = self.clock()
        return any(now - d.seen < 2 for d in list(self.devices.values()))

    def _called(self, d):
        return f'{d.name or d.kind} ({d.id})'

    def camera(self, m):
        """The camera's newest pose, or None when it lost the person. Passed straight on while no device is in use."""
        with self.lock:
            now = self.clock()
            if m is not None:
                self.cam, self.cam_at = m, now
                if self.devices and m.joints:
                    self._learn(m, now)
            else:
                self.cam_at = -1e9
            if self.active:
                return
        self.send(m)

    def eased_camera(self, m):
        """The camera's last pose again, a little further on its way to where a sudden correction put it."""
        with self.lock:
            if self.cam is None or m.t < self.cam.t or self.clock() - self.cam_at > 0.4:
                return
            self.cam = m
            if self.active:
                return
        self.send(m)

    # ---- learning from everything at once
    def _learn(self, m, now):
        A = self.align
        how, conf = m.extra.get('how', {}), m.extra.get('confidence', {})
        late = m.t - A.lag
        W = B.turns(m.bones)
        pairs, dyaw = {}, None
        for d in self.devices.values():
            if not d.role or d.still or now - d.fine > 0.2 or not d.raw.worn:
                continue
            x = d.at(late)
            part = PART[d.role]
            if x is None or not (how.get(part) == 'seen' or d.role == 'head' and how.get('torso') == 'seen'):
                continue
            c = float(conf.get(part, 0.5))
            if c < 0.5 or self._guesses(d):  # a guess is no evidence of where anything is
                continue
            seen = m.joints[JOINT[d.role]] * A.scale
            pairs[d.role] = (seen, d.joint(*x), c)
            h = self.camtrack.setdefault(d.role, deque(maxlen=260))
            h.append((m.t, seen))
            if d.role == 'head':
                A.size(float(m.joints['head'][1]), float(pairs['head'][1][1]) - self.floor)
                if how.get('head') == 'seen':
                    dyaw = wrap(yaw_of(W['head']) - yaw_of(Q.mul(x[1], d.off_q)))
        if pairs and now >= self.next.get('pair', 0):
            self.next['pair'] = now + 0.12
            off = {d.role for d in self.devices.values() if d.away_since}  # a headset in a hand says nothing about where the head is
            A.add({r: v for r, v in pairs.items() if r not in off}, None if 'head' in off else dyaw)
        if A.good and A.now and pairs:
            self._fit_devices(m, W, pairs, late, now)
        self._limbs(W, how, conf, late)
        self._proportions(m, how)

    def _fit_devices(self, m, W, pairs, late, now):
        """Which source is off, and how each device sits on the body."""
        A, off = self.align, {}
        for r, (seen, there, _) in pairs.items():
            off[r] = float(np.linalg.norm((A.room(there) - seen) * (1, 0.6, 1)))
        for limb, x in self.sizes.items():  # does the camera put the hand where its device is? If not, its elbow is wrong too
            r = limb[:-3] + ('Hand' if limb.endswith('Arm') else 'Foot')
            if r in off:
                x['off'] += 0.25 * (off[r] - x['off'])
        for d in self.devices.values():
            if d.role not in off:
                continue
            d.odd = off[d.role] if d.odd is None else d.odd + 0.06 * (off[d.role] - d.odd)
            others = [o.odd for o in self.devices.values() if o is not d and o.role in off and o.odd is not None]
            most = max(0.3, 2.5 * float(np.median(others))) if len(others) >= 2 else 9.0  # it takes two others to say who is wrong
            if d.odd > most:
                d.odd_since = d.odd_since or now
            elif d.odd < 0.6 * most:
                d.odd_since = None
            if d.kind == 'headset':
                others = [v for r, v in off.items() if r != d.role]
                self._head_left(d, 0.0 if others and min(others) > 0.35 else off[d.role], now)  # all of them at once: the space moved
            if d.kind == 'headset' or d.state == 'disagrees':
                continue
            x, part = d.at(late), PART[d.role]
            if x is None:
                continue
            q = A.turned(x[1])
            limit = 0.06 if d.kind == 'controller' else 0.16
            place = Q.rot(Q.conj(q), pairs[d.role][0] - A.room(x[0]))
            base = _nominal(d.kind, d.side)[0]
            place = base + np.clip(place - base, -limit, limit)
            d.off_p = d.off_p + 0.01 * (place - d.off_p)
            if d.kind == 'controller' and not m.live.get(d.side + 'Fingers') or d.role.endswith(('Elbow', 'Knee')):
                continue
            t = Q.mul(Q.conj(q), W[BONE[d.role]])
            if d.off_q is None or d.learned == 0 and d.kind == 'tracker':
                d.off_q = t
            elif d.kind != 'controller' or Q.angle(Q.mul(Q.conj(_nominal(d.kind, d.side)[1]), t)) < 1.0:
                d.off_q = Q.slerp(d.off_q, t, max(0.012, 1 / (d.learned + 1)))
            d.learned += 1

    def _head_left(self, d, off, now):
        """A camera is never half a metre wrong about where a head is, unless the spaces don't match. So a headset that leaves
        the head it was on has been taken off, long before it lies still."""
        if off < 0.2 or now - d.away_at > 1:
            d.away_since = None
        elif off > 0.4 and d.away_since is None:
            d.away_since = now
        d.away_at = now

    def _stood(self, name, y, now):
        """How high (or for feet, how low) something is while you stand up: its best tenth over the last minute of that."""
        h = self.heights.setdefault(name, deque(maxlen=240))
        if self.tall and now >= self.next.get(name, 0):
            self.next[name] = now + 0.25
            h.append(y)
        return float(np.percentile(h, 10 if name.endswith('Foot') else 90)) if len(h) >= 12 else None

    def _upright(self, d, now):
        """Feet stand on the floor and legs are as long as they are. That tells where on the body a tracker sits, up and down."""
        if d.kind != 'tracker' or d.role not in ('hips', 'leftFoot', 'rightFoot') or self.align.now is None:
            return
        q = self.align.turned(d.last[1])
        y = self._stood(d.role, float(self.align.room(d.joint(*d.last))[1]), now)
        if y is not None:
            want = self.body.standing() if d.role == 'hips' else 0.035 * self.body.height
            if abs(want - y) < 0.25:
                d.off_p = d.off_p + Q.rot(Q.conj(q), (0.0, 0.01 * (want - y), 0.0))
                h = self.heights[d.role]
                for i in range(len(h)):
                    h[i] += 0.01 * (want - y)

    def _limbs(self, W, how, conf, late):
        """Devices say where a hand is, and the camera which way both halves of the arm point. Together that tells how long
        the arm is and where on the body it starts. Near a straight arm a few millimetres decide about the elbow, so the
        length is kept up to date all the time."""
        for limb, x in self.sizes.items():
            part, S = 'legs' if limb.endswith('Leg') else limb, x['spans']
            if how.get(part) != 'seen' or conf.get(part, 0.5) < 0.5 or x['off'] > 0.16 or not S or not S[0][0] <= late <= S[-1][0]:
                continue
            _, start, q, end = min(S, key=lambda e: abs(e[0] - late))
            (a, b), (up, low) = B.parts(self.body, limb), B.halves(W, limb)
            arm = up * a + low * b
            open_ = float(arm @ arm) / (a + b) ** 2  # a folded arm says little about its length
            size = float(np.clip(Q.norm(end - start - Q.rot(q, x['start'])) / max(0.02, Q.norm(arm)), 0.75, 1.25))
            off = Q.rot(Q.conj(q), end - arm * x['now'] - start)
            x['start'] = x['start'] + 0.02 * (off * min(1.0, 0.1 / max(1e-6, Q.norm(off))) - x['start'])
            if open_ > 0.6:
                x['long'].append(size)
            if open_ > 0.3:
                x['now'] += 0.3 * open_ * (size - x['now'])
                x['seen'] = self.clock()

    def _limb(self, limb, now, dt, at, q, end):
        """(where an arm or leg starts, how long it is) right now. end: where a device says it ends, or None."""
        x, usual = self.sizes[limb], self.body.leg if limb.endswith('Leg') else self.body.arm
        if end is not None:
            x['spans'].append((now, at, q, end))
        elif x['spans'] and now - x['spans'][-1][0] > 1:
            x['spans'].clear()
        if now - x['seen'] > 0.5:
            x['now'] += (usual - x['now']) * (1 - np.exp(-dt / 1.0))
        x['now'] = float(np.clip(x['now'], usual - 0.12, usual + 0.12))
        return at + Q.rot(q, x['start']), x['now']

    def _proportions(self, m, how):
        """Arm and leg lengths, as the camera sees them over time."""
        j, b = m.joints, self.body
        k = self.align.scale
        for name in ('arm', 'leg'):
            long = [v for s in ('left', 'right') for v in self.sizes[s + name.title()]['long']]
            if len(long) >= 40:
                setattr(b, name, getattr(b, name) + 0.02 * (float(np.median(long)) - getattr(b, name)))
        for name, parts, joints, default in (('arm', ('leftArm', 'rightArm'), ('Shoulder', 'Elbow', 'Wrist'), 0.305), ('leg', ('legs',), ('Hip', 'Knee', 'Ankle'), 0.47)):
            if all(how.get(p) == 'seen' for p in parts) and sum(len(self.sizes[s + name.title()]['long']) for s in ('left', 'right')) < 40:
                L = np.mean([np.linalg.norm(j[s + joints[0]] - j[s + joints[1]]) + np.linalg.norm(j[s + joints[1]] - j[s + joints[2]]) for s in ('left', 'right')]) * k / (default * b.height)
                setattr(b, name, getattr(b, name) + 0.003 * (float(np.clip(L, 0.85, 1.15)) - getattr(b, name)))

    def _roles(self):
        """Find out what a tracker without a named place is worn on: from what the camera sees there, or else from
        where it is on a body that stands up."""
        now = self.clock()
        free = [d for d in self.devices.values() if d.kind == 'tracker' and not d.role and d.hist and now - d.first > 1.0]
        head = self._of('head')
        if not free or head is None or not head.hist or now < self.next.get('roles', 0):
            return
        self.next['roles'] = now + 0.05
        taken = {d.role for d in self.devices.values() if d.role}
        found = {}
        if self.align.good and self.cam is not None and self.cam.joints and now - self.cam_at < 0.4:
            for d in free:
                x = d.at(self.cam.t - self.align.lag)
                if x is not None:
                    at = self.align.room(x[0])
                    far = {r: float(np.linalg.norm(self.cam.joints[JOINT[r]] * self.align.scale - at)) for r in PART if r not in taken and r not in ('head', 'leftHand', 'rightHand')}
                    r = min(far, key=far.get, default=None)
                    if r and far[r] < 0.35:
                        d.votes[r] = d.votes.get(r, 0) + 1
                        if d.votes[r] > 25 and d.votes[r] > 0.7 * sum(d.votes.values()):
                            found.setdefault(r, d)
        else:
            p, q = head.hist[-1][1:]
            eye = p[1] - self.floor
            if eye < 0.85 * self.body.height * 0.93 or now - max(d.first for d in free) < 1.5:
                return  # not standing up, or more of them are still arriving
            left = Q.rot(Q.axis((0, 1, 0), yaw_of(Q.mul(q, BACK))), (1.0, 0.0, 0.0))
            level = {}
            for d in free:
                v = d.hist[-1][1]
                h, side = (v[1] - self.floor) / eye, float((v - p) @ left)
                level.setdefault('Foot' if h < 0.16 else 'Knee' if h < 0.42 else 'hips' if h < 0.68 and abs(side) < 0.25 else 'Elbow' if abs(side) >= 0.17 and h < 0.85 else 'chest' if h < 0.9 else None, []).append((side, d))
            for k, v in level.items():
                v.sort(key=lambda x: -x[0])  # of a pair, the one further to the left is the left one
                if k in ('hips', 'chest'):
                    found.setdefault(k, v[0][1])
                elif k and len(v) >= 2:
                    found['left' + k], found['right' + k] = v[0][1], v[-1][1]
                elif k and abs(v[0][0]) > 0.04:
                    found[('left' if v[0][0] > 0 else 'right') + k] = v[0][1]
        for r, d in found.items():
            if r not in taken and not d.role:
                d.role = r
                self.metrics.event('info', f'{self._called(d)} is taken for the {words(r)}.')

    # ---- who leads
    def _of(self, role):
        return next((d for d in self.devices.values() if d.role == role), None)

    def _user(self, d):
        return self.cfg['devices'].get(d.id) or {}

    def _guesses(self, d):
        """Whether a device only works its place out from others. A Quest's cameras do see your upper body, but not your legs."""
        g = self._user(d).get('guess', 'auto')
        if g != 'auto':
            return g == 'yes'
        return d.kind == 'tracker' and d.role is not None and PART[d.role] == 'legs' and bool(GUESSERS.search(d.maker))

    def _camera_sees(self, now):
        """Which parts a camera really sees, steadied so that one bad picture changes nothing."""
        m, fresh = self.cam, now - self.cam_at < 0.4
        how, conf = (m.extra.get('how', {}), m.extra.get('confidence', {})) if m is not None and fresh else ({}, {})
        for p in PARTS:
            s = how.get(p) == 'seen' and conf.get(p, 1.0) > 0.45
            if s == self.sees.get(p, False):
                self.flip.pop(p, None)
            elif now - self.flip.setdefault(p, now) > (0.5 if s else 0.25):
                self.sees[p] = s
                self.flip.pop(p, None)

    def _judge(self, d, now):
        """(leads, why)"""
        if self._user(d).get('use', 'auto') == 'off':
            return False, 'off'
        want = self._user(d).get('part', 'auto')
        if want != 'auto' and want != d.role and d.kind == 'tracker':
            d.role, d.off_q, d.learned = want, None, 0
        if now - d.seen > GONE:
            return False, 'gone'
        if now - d.fine > GONE:
            return False, 'lost'
        if not d.role:
            return False, 'where is it worn?'
        if not d.raw.worn:
            return False, 'taken off' if d.kind == 'headset' else 'asleep'
        if not self.align.good and self.cam is not None and now - self.cam_at < 0.4 and now - self.joined < 8:
            return False, 'lining up'  # the camera has you, so there is time to find out where things are
        if d.away_since and now - d.away_since > 0.35 and now - d.away_at < 1 and self.sees.get('head'):
            return False, 'taken off'
        d.rest_check(now)
        if d.still and (d.kind != 'tracker' or d.odd is not None and d.odd > 0.3):
            return False, 'put down'
        if d.odd_since and now - d.odd_since > 2.0:
            return False, 'disagrees'
        prefer, sees = self.cfg['prefer'].get(PART[d.role], 'auto'), self.sees.get(PART[d.role], False)
        if prefer == 'camera' and sees or prefer == 'auto' and sees and self._guesses(d):
            return False, 'standing by'
        return True, 'leading'

    # ---- the body, 60 times a second
    def _run(self):
        due = time.monotonic()
        while not self._stop:
            try:
                m, send = self.step(self.clock())
            except Exception as e:
                self.metrics.event('error', f'Combining devices with the camera failed: {type(e).__name__}: {str(e)[:120]}')
                self.metrics.count('hybrid errors')
                send = False
                time.sleep(0.2)
            if send:
                self.send(m)
            due = max(due + 1 / self.rate, time.monotonic())
            time.sleep(max(0.002, due - time.monotonic()) if self.devices else 0.1)

    def step(self, now):
        """(pose, whether to send it). Not sent while the camera alone does everything."""
        with self.lock:
            dt = 0.0 if self.t is None else min(0.1, now - self.t)
            self.t = now
            self._camera_sees(now)
            self._roles()
            busy = False
            for d in list(self.devices.values()):
                lead, why = self._judge(d, now)
                if why != d.state:
                    if d.state not in ('new', 'gone', 'lining up') and {why, d.state} != {'leading', 'standing by'} or why == 'gone':
                        self.metrics.event('info', f"{self._called(d)}: {'the camera or another device takes over, because it ' + {'gone': 'left', 'lost': 'lost its tracking', 'put down': 'lies still'}.get(why, 'is ' + why) if not lead else 'leads again'}.")
                    d.state = why
                d.lead = lead
                k = 1 - np.exp(-dt / (0.14 if lead else 0.1))
                d.w += ((1.0 if lead and d.off_q is not None or lead and d.role.endswith(('Elbow', 'Knee')) else 0.0) - d.w) * k
                d.w = 1.0 if d.w > 0.995 else 0.0 if d.w < 0.004 and not lead else d.w
                if lead:
                    d.last = d.raw.p, d.raw.q
                    self._upright(d, now)
                    if d.off_q is None and d.kind == 'tracker':
                        self._straight(d)
                if d.state == 'gone' and d.w == 0 and now - d.seen > 30:
                    del self.devices[d.id]
                busy |= d.w > 0 or lead
            if now >= self.next.get('solve', 0):
                self.next['solve'] = now + 1
                self._line_up(now)
            head = self._of('head')
            if self.align.want is None and head and head.lead:
                self.align.start(head.last[0], Q.mul(head.last[1], BACK), -self.floor)
            if not busy or self.align.want is None:
                was, self.active = self.active, False
                self.eased = None  # when devices come back, it goes on from where the camera is by then
                self.cam_w = 1.0 if now - self.cam_at < 0.4 else 0.0
                if was:
                    return (self.cam if now - self.cam_at < 0.4 else None), True
                return None, False
            about = (head or max(self.devices.values(), key=lambda d: d.w)).raw.p
            self.align.step(dt, about, not self.active)
            m = self._pose(now, dt)
            self.active = True
            return m, True

    def _line_up(self, now):
        A = self.align
        if A.solve(-self.floor) and not self.next.get('told'):
            self.next['told'] = True
            self.metrics.event('info', 'The headset\'s space and the camera\'s are lined up.')
        tracks = []
        for r, h in self.camtrack.items():
            d = self._of(r)
            if d and len(h) > 25 and len(d.hist) > 25:
                x = list(d.hist)
                tracks.append((np.array([a for a, _ in h]), np.array([b for _, b in h]), np.array([a[0] for a in x]), np.array([a[1] for a in x])))
        if tracks and int(now) % 2 == 0:
            A.late(tracks)
        while A.pairs and len(A.pairs) > 150:
            A.pairs.popleft()

    def _straight(self, d):
        """With no camera to tell how a tracker sits, you are taken to stand straight and look ahead at that moment."""
        head = self._of('head')
        if d.role.endswith(('Elbow', 'Knee')) or self.align.now is None or head is None or not head.last:
            return
        up = B.turn_y(yaw_of(Q.mul(self.align.turned(head.last[1]), BACK)))
        d.off_q = Q.mul(Q.conj(self.align.turned(d.raw.q)), up)

    def recenter(self):
        """Stand straight and look ahead: trackers learn anew how they sit on you."""
        with self.lock:
            for d in self.devices.values():
                if d.kind == 'tracker' and d.last:
                    d.off_q, d.learned = None, 0
                    self._straight(d)
            self.start_xz = None

    def _target(self, role):
        """(weight, place of the joint, turn of the bone) in the room."""
        d = self._of(role)
        if d is None or d.w <= 0 or d.last is None:
            return 0.0, None, None
        p, q = d.last
        return d.w, self.align.room(d.joint(p, q)), self.align.turned(Q.mul(q, d.off_q)) if d.off_q is not None else None

    def _pose(self, now, dt):
        body, cam = self.body, self.cam
        fresh = now - self.cam_at < 0.4 and cam is not None and cam.joints is not None
        self.cam_w += ((1.0 if fresh else 0.0) - self.cam_w) * (1 - np.exp(-dt / 0.2))
        self.cam_w = 1.0 if self.cam_w > 0.995 else 0.0 if self.cam_w < 0.005 else self.cam_w
        T = {r: self._target(r) for r in PART}
        wh, ph, qh = T['head']

        # How high the head is when you stand. It comes down slowly, but never to where only somebody who sits would be.
        if ph is not None:
            self.up = max((self.up or 0.0) - 0.01 * dt, float(ph[1]), 0.87 * body.height)
            self.tall = ph[1] > self.up - 0.06

        # What there is without any device: the camera's body, or a calm one that faces where the head faces.
        yaw = yaw_of(qh) if qh is not None else yaw_of(B.turns(cam.bones)['hips']) if cam is not None else 0.0
        self.yaw = yaw if self.yaw is None else self.yaw + float(np.clip(wrap(yaw - self.yaw), -9, 9)) * (1 - np.exp(-dt / 0.35))
        calm = {b: relaxed(b) for g in GROUPS.values() for b in g}
        calm['hips'] = B.turn_y(self.yaw)
        kc = self.cam_w if cam is not None else 0.0
        seen_bones = self._smooth(cam.bones, dt) if cam is not None else {}
        bones = dict(calm)
        for b, (q, there) in seen_bones.items() if kc else ():
            if b in calm:
                bones[b] = q if kc * there == 1 else Q.slerp(calm[b], q, kc * there)
        k = self.align.scale
        stand = body.standing()
        cam_hips = cam.joints['hips'] * k if cam is not None and cam.joints is not None else np.array([0.0, stand, 0.0])
        hips = cam_hips * kc + (self.hips if self.hips is not None and kc < 1 else cam_hips) * (1 - kc)

        # Torso
        w, p, q = T['hips']
        W = B.turns(bones)
        if w and q is not None:
            chest = W['chest']
            bones['hips'] = Q.slerp(bones['hips'], q, w)
            W = B.turns(bones)
            if self.sees.get('torso') or T['chest'][0]:
                B.bend_back(bones, bones['hips'], chest, w)
                W = B.turns(bones)
        wc, _, qc = T['chest']
        if wc and qc is not None:
            B.bend_back(bones, bones['hips'], Q.slerp(W['chest'], qc, wc), 1.0)
            W = B.turns(bones)
        if w:
            hips = hips + (p - hips) * w
        if wh:
            # Without a tracker on the hips they hang under the head. With one, the back bends to reach it.
            at = body.places(bones, hips, W)
            to = ph - at['head'] + (0, self.lift, 0)
            if not w:  # hanging from the headset, the hips are as high as straight legs when you stand
                y = self._stood('hanging', float(hips[1] + to[1]) - self.lift, now)
                if y is not None:
                    self.lift += (float(np.clip(stand - y, -0.1, 0.1)) - self.lift) * (1 - np.exp(-dt / 2))
            if w < 1:
                hips = hips + to * wh * (1 - w)
            if w and not wc:
                bend = Q.scale(Q.between(at['head'] - hips, ph - hips), w * wh, 0.9)
                B.bend_back(bones, bones['hips'], Q.mul(bend, W['chest']), 1.0)
                W = B.turns(bones)
            if qh is not None:
                B.look(bones, W, qh, wh)
        W = B.turns(bones)
        at = body.places(bones, hips, W)

        # Arms
        for s in ('left', 'right'):
            wa, pa, qa = T[s + 'Hand']
            we, pe, _ = T[s + 'Elbow']
            if wa or we:
                wrist, elbow = pa if wa else at[s + 'Hand'], at[s + 'LowerArm']
                if we:
                    elbow = elbow + (pe - elbow) * we
                    if not wa:
                        wrist = elbow + Q.rot(W[s + 'LowerArm'], body.link(s + 'Hand'))
                else:  # where nobody sees the elbow, it goes where elbows usually are
                    sure_ = float(np.clip((0.24 - self.sizes[s + 'Arm']['off']) / 0.12, 0, 1)) if self.sees.get(s + 'Arm') else 0.0
                    self.elbows[s] += (sure_ - self.elbows[s]) * (1 - np.exp(-dt / 0.15))
                    elbow = elbow * self.elbows[s] + ((at[s + 'UpperArm'] + wrist) / 2 + 0.25 * Q.rot(W['chest'], B.elbow_side(s, Q.rot(Q.conj(W['chest']), wrist - at[s + 'UpperArm']) / (0.305 * body.height)))) * (1 - self.elbows[s])
                start, size = self._limb(s + 'Arm', now, dt, at[s + 'UpperArm'], W['chest'], wrist if wa > 0.9 else None)
                B.reach(body, self.limbs[s + 'Arm'], size, bones, s, W, start, wrist, elbow, 0.03 + 0.12 * self.elbows[s], qa if wa else None, max(wa, we), dt)

        # Legs
        lead = max(T['leftFoot'][0], T['rightFoot'][0], T['leftKnee'][0], T['rightKnee'][0])
        sure = max(w, wh)
        seen = self.sees.get('legs') and kc > 0.5
        if not seen and sure and lead < 1:
            drop = (self.up - ph[1]) / 0.95 if ph is not None and self.up else 0.0
            xz = (hips / max(0.5, stand))[[0, 2]]
            for b, x in self.legs(bones, xz, float(np.clip(drop, 0, 0.6)), now).items():
                bones[b] = Q.slerp(bones[b], x, sure)
        W = B.turns(bones)
        at = body.places(bones, hips, W)
        for s in ('left', 'right'):
            wf, pf, qf = T[s + 'Foot']
            wk, pk, _ = T[s + 'Knee']
            if wf or wk:
                ankle, knee = pf if wf else at[s + 'Foot'], at[s + 'LowerLeg']
                if wk:
                    knee = knee + (pk - knee) * wk
                    if not wf:
                        ankle = knee + Q.rot(W[s + 'LowerLeg'], body.link(s + 'Foot'))
                elif not seen:
                    knee = (at[s + 'UpperLeg'] + ankle) / 2 + Q.rot(W['hips'], (0, 0, 0.4))
                start, size = self._limb(s + 'Leg', now, dt, at[s + 'UpperLeg'], W['hips'], ankle if wf > 0.9 else None)
                B.stand(body, self.limbs[s + 'Leg'], size, bones, s, W, start, ankle, knee, qf if wf else None, max(wf, wk), dt)

        m = Motion(now)
        m.bones, self.hips = bones, hips
        how = dict(cam.extra.get('how', {})) if cam is not None and kc > 0.5 else {p: 'inferred' for p in ('torso', 'legs')}
        for r, (x, _, _) in T.items():
            if x > 0.5:
                how[PART[r]] = 'device'
        self._fingers(m, now, dt, kc, cam, how)
        for g in ('torso', 'head', 'leftArm', 'rightArm', 'legs'):
            device = max(x for r, (x, _, _) in T.items() if PART[r] == g)
            m.live[g] = max(device, cam.live.get(g, 0.0) * kc if cam is not None else 0.0, sure if g in ('torso', 'legs') else 0.0)
        if cam is not None and kc:
            m.expr, m.arkit, m.look = cam.expr, cam.arkit, cam.look
            m.live['face'] = cam.live.get('face', 0.0) * kc
            m.extra = dict(cam.extra)
        self._root(m, hips, stand, sure, kc, cam)
        m.joints = body.joints(bones, hips)
        if not lead:  # the hips come from a device and the legs from a camera, so for trackers the feet are put back on the floor
            low = min(m.joints[j][1] for j in ('leftToe', 'rightToe')) - (min(cam.joints[j][1] for j in ('leftToe', 'rightToe')) * k if seen else 0.0)
            part = [j for j in m.joints if j.endswith(('Toe', 'Ankle', 'Knee'))] if sure else list(m.joints)
            m.joints.update({j: m.joints[j] - (0, low * (0.5 if sure and j.endswith('Knee') else 1.0), 0) for j in part})
        m.extra['how'] = how
        m.extra['covered'] = {JOINT[d.role] for d in self.devices.values() if d.role and now - d.seen < 2}
        m.extra['to_vr'] = self.align.raw
        return m

    def _smooth(self, bones, dt):
        """The camera's newest pose, eased in over about one of its pictures. Devices are much quicker, and next to them its steps would show."""
        names = tuple(dict.fromkeys((*(self.eased[0] if self.eased else ()), *bones)))
        old = dict(zip(self.eased[0], zip(self.eased[1], self.eased[2]))) if self.eased else {}
        there = np.array([b in bones for b in names], float)
        # A part that the camera loses or finds again changes over within about a quarter of a second.
        w = np.array([old[b][1] if b in old else 1.0 if not old else 0.0 for b in names])
        w += (there - w) * (1 - np.exp(-dt / 0.08))
        w = np.where(np.abs(there - w) < 0.004, there, w)
        was = np.array([old[b][0] if b in old and old[b][1] > 0.01 else bones.get(b, old[b][0] if b in old else Q.ID) for b in names])
        new = np.array([bones[b] if b in bones else x for b, x in zip(names, was)])
        new = np.where((new * was).sum(1, keepdims=True) < 0, -new, new)
        now = was + (new - was) * (1 - np.exp(-dt / 0.025))
        now /= np.linalg.norm(now, axis=1, keepdims=True)
        self.eased = names, now, w
        return {b: (q, float(x)) for b, q, x in zip(names, now, w)}

    def _root(self, m, hips, stand, sure, kc, cam):
        """Moving about, in hip heights from where you started."""
        here = hips[[0, 2]] / max(0.5, stand)
        there = cam.root[[0, 2]] if cam is not None and cam.root is not None and kc else None
        if self.start_xz is None:
            self.start_xz = here - (there if there is not None else 0.0)
        if there is not None and kc == 1:  # drift between the two is let go slowly, so handing over never jumps
            self.start_xz = self.start_xz + 0.004 * (here - there - self.start_xz)
        xz = here - self.start_xz
        if there is not None:
            xz = there + (xz - there) * sure
        m.root = np.array([xz[0], 0.0, xz[1]])

    def _fingers(self, m, now, dt, kc, cam, how):
        for s in ('left', 'right'):
            g, d = s + 'Fingers', self._of(s + 'Hand')
            seen = self.sees.get(g, False)
            prefer = self.cfg['prefer'].get(g, 'auto')
            on = d is not None and d.lead and d.curls is not None and now - d.curls_at < 0.3
            on = on and (prefer == 'devices' or not seen or prefer == 'auto' and d.level >= 1)
            live = cam.live.get(g, 0.0) * kc if cam is not None else 0.0
            if d is not None:
                d.finger_w += ((1.0 if on else 0.0) - d.finger_w) * (1 - np.exp(-dt / 0.12))
                if d.finger_w > 0.004 and d.curls is not None:
                    for b, q in curled(s, d.curls).items():
                        m.bones[b] = Q.slerp(m.bones[b], q, d.finger_w)
                    live = max(live, d.finger_w)
                    if d.finger_w > 0.5:
                        how[g] = 'device'
            m.live[g] = live

    # ---- what others may know
    def status(self):
        with self.lock:
            now, A, ds = self.clock(), self.align, []
            for d in sorted(self.devices.values(), key=lambda d: d.first):
                ds.append({'id': d.id, 'kind': d.kind, 'name': d.name, 'worn_on': words(d.role) if d.role else None, 'part': d.role, 'state': d.state, 'share': round(d.w, 2), 'guess': self._guesses(d),
                           'battery_percent': d.raw.battery, 'fingers': ('from buttons', 'partly measured', 'measured')[min(2, d.level)] if d.curls is not None else None, 'off_from_camera_cm': round(100 * d.odd, 1) if d.odd is not None else None})
            parts = {}
            for p in PARTS:
                role = [d for d in self.devices.values() if d.role and d.w > 0.5 and PART[d.role] == p]
                if p.endswith('Fingers'):
                    role = [d for d in self.devices.values() if d.side and p.startswith(d.side) and d.finger_w > 0.5]
                parts[p] = {'from': [d.id for d in role] or (['camera'] if self.sees.get(p) else ['guess']), 'prefer': self.cfg['prefer'].get(p, 'auto')}
            return {'steamvr': self.reader.state if self.reader else 'not used', 'devices': ds, 'parts': parts,
                    'lined_up': {'done': A.good, 'usual_distance_cm': round(100 * A.usual, 1) if A.usual is not None else None, 'turned_degrees': round(float(np.degrees(A.now[0]))) if A.now else None,
                                 'camera_behind_ms': round(1000 * A.lag) if A.lag_sure else None, 'camera_size_factor': round(A.scale, 3), 'arm_factor': round(self.body.arm, 3), 'leg_factor': round(self.body.leg, 3)}}

    def stop(self):
        self._stop = True
        if self.reader:
            self.reader.stop()
        if self._thread:
            self._thread.join(2)


def words(role):
    return ''.join(' ' + c.lower() if c.isupper() else c for c in role)
