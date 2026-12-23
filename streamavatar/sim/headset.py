"""A pretend SteamVR with a headset, controllers, tracked hands and trackers, worn by the pretend person.

It has the calls and structures of the openvr package, so the app reads it with the same code as the real one.
"""
import threading
import time

import numpy as np

from .. import quat as Q
from .room import guessed_legs

KIND = {'head': 'headset', 'leftHand': 'controller', 'rightHand': 'controller'}
TYPES = {'hips': 'waist', 'chest': 'chest', 'leftFoot': 'left_foot', 'rightFoot': 'right_foot', 'leftKnee': 'left_knee', 'rightKnee': 'right_knee', 'leftElbow': 'left_elbow', 'rightElbow': 'right_elbow'}
ROLES = (*KIND, *TYPES)
WHAT = ('join', 'leave', 'put_down', 'pick_up', 'sleep', 'wake', 'lose', 'find', 'slip', 'drift', 'no_drift', 'shake', 'battery', 'hands', 'controllers')


class Thing:
    def __init__(self, role, maker, **more):
        self.role, self.maker, self.kind = role, maker, KIND.get(role, 'tracker')
        self.here = self.tracked = True
        self.asleep, self.hand, self.battery, self.lying, self.left, self.shake = False, False, 0.8, None, None, 0.0007
        self.drift, self.drifting, self.slipped, self.since = np.zeros(3), 0.0, None, 0.0
        self.pose = np.array([0.0, 1.0, 0.0]), Q.ID
        for k, v in more.items():
            setattr(self, k, v)

    @property
    def guess(self):
        return self.maker != 'vive' and self.role.endswith(('Foot', 'Knee'))

    def label(self):
        """What the device calls itself, as (model, maker, tracking system, type)."""
        if self.kind == 'tracker':
            return ('Vive Tracker 3.0', 'HTC', 'lighthouse', 'vive_tracker_' + TYPES[self.role]) if self.maker == 'vive' else ('Virtual Desktop tracker', 'Virtual Desktop', 'virtualdesktop', 'vive_tracker_' + TYPES[self.role])
        side = 'Left' if self.role == 'leftHand' else 'Right'
        return ('Quest 3', 'Meta', 'virtualdesktop', 'quest3') if self.kind == 'headset' else (f'Quest 3 ({side} Controller)', 'Meta', 'virtualdesktop', 'oculus_touch')


class Vr:
    """Stands in for the openvr module. devices: {role: maker}, maker being vive or virtual desktop."""
    LATE = 0.012  # seconds from the movement to SteamVR

    def __init__(self, world, devices):
        import openvr
        self._vr, self.world, self.things, self.running, self._quit, self._lock, self._new = openvr, world, [], True, False, threading.Lock(), []
        self.ours = {}  # trackers that the app itself added: number -> (kind, place, turn, moment)
        for role, maker in devices.items():
            self.add(role, maker)

    def __getattr__(self, k):
        return getattr(self._vr, k)

    # ---- what happens to it
    def add(self, role, maker='vive', **more):
        if role not in ROLES:
            raise ValueError(f'A device is worn on one of: {", ".join(ROLES)}.')
        t = Thing(role, maker, **more)
        self.things.append(t)
        self._new.append(len(self.things) - 1)
        return t

    def get(self, role):
        for t in self.things:
            if t.role == role:
                return t
        raise ValueError(f'There is no pretend device on "{role}". There are: {", ".join(t.role for t in self.things) or "none"}.')

    def do(self, what, role, value=None):
        """One of WHAT, to one device."""
        if what == 'join' and role not in [t.role for t in self.things]:
            return self.add(role, value or ('virtual desktop' if role in KIND else 'vive'))
        t = self.get(role)
        if what in ('join', 'leave'):
            t.here = what == 'join'
            self._new.append(self.things.index(t))
        elif what in ('put_down', 'pick_up'):  # onto a table beside the person, where it goes to sleep after a while
            t.asleep, t.since, t.left = False, time.monotonic(), t.pose
            side = {'leftHand': 0.3, 'rightHand': -0.3}.get(role, 0.0)
            hips = self.world.person.at(self.world.time(t.since)).hips * (1, 0, 1)
            t.arc = self.world.room.raw(hips + (side * 0.6, 0, 0.25))[0] - self.world.room.raw(hips)[0]
            t.lying = (self.world.room.raw(hips + (side, 0.75, 0.45))[0], Q.unit((0.1, 0.3, 0.7, 0.6))) if what == 'put_down' else None
        elif what in ('sleep', 'wake'):
            t.asleep = what == 'sleep'
        elif what in ('lose', 'find'):
            t.tracked = what == 'find'
        elif what == 'slip':  # the strap slides: value metres down, and it turns
            t.slipped = float(value or 0.25), Q.axis((0, 0, 1), 1.0)
        elif what in ('drift', 'no_drift'):  # value: metres a minute
            t.drifting = float(value or 0.6) / 60 if what == 'drift' else 0.0
            t.since = time.monotonic()
        elif what == 'shake':
            t.shake = float(value or 0.01)
        elif what == 'battery':
            t.battery = float(value if value is not None else 0.1)
        elif what in ('hands', 'controllers'):  # tracked hands arrive as controllers with measured fingers
            t.hand = what == 'hands'
        else:
            raise ValueError(f'What can happen to a device: {", ".join(WHAT)}.')

    def quit(self):
        self._quit = True

    def back(self):
        self.running = True

    def _at(self, t, now):
        W = self.world
        truth = W.person.at(W.time(now) - self.LATE)
        if t.guess:
            truth = guessed_legs(truth, W.person.height)
        p, q = W.room.worn(truth, t.role, t.kind, t.shake)
        if t.slipped:
            p, q = p - (0, t.slipped[0], 0), Q.mul(q, t.slipped[1])
        if t.drifting:
            t.drift = t.drift + np.array([0.8, 0, 0.6]) * t.drifting * min(0.1, now - t.since)
            t.since = now
        return p + t.drift, q

    # ---- the calls of openvr that the app uses
    def init(self, kind):
        if kind != self._vr.VRApplication_Background:
            raise RuntimeError('the app must never start SteamVR by itself')
        if not self.running:
            raise RuntimeError('SteamVR is not running')
        self._quit = False
        return self

    def shutdown(self):
        pass

    def pollNextEvent(self, ev):
        if self._quit:
            self._quit, self.running = False, False
            ev.eventType = self._vr.VREvent_Quit
            return True
        if self._new:
            ev.eventType, ev.trackedDeviceIndex = self._vr.VREvent_TrackedDeviceActivated, self._new.pop()
            return True
        return False

    def getDeviceToAbsoluteTrackingPose(self, space, ahead, poses):
        now = time.monotonic()
        for i in range(self._vr.k_unMaxTrackedDeviceCount):
            poses[i].bDeviceIsConnected = False
        for i, t in enumerate(self.things):
            x = poses[i]
            x.bDeviceIsConnected = t.here
            if not t.here:
                continue
            ok = t.tracked and not (t.lying and now - t.since > 5)
            if t.lying or ok:
                t.pose = t.lying or self._at(t, now)
            if t.left:  # a hand carries it there and back
                k = (now - t.since) / 1.2
                k = k * k * (3 - 2 * k)
                if now - t.since < 1.2:
                    t.pose = t.left[0] + (t.pose[0] - t.left[0]) * k + t.arc * np.sin(np.pi * k), Q.slerp(t.left[1], t.pose[1], k)
                else:
                    t.left = None
            x.bPoseIsValid = ok
            x.eTrackingResult = self._vr.TrackingResult_Running_OK if ok else self._vr.TrackingResult_Running_OutOfRange
            self._fill(x, *t.pose)
        for n, (kind, p, q, at) in list(self.ours.items()):
            x = poses[32 + n]
            x.bDeviceIsConnected = x.bPoseIsValid = bool(kind)
            x.eTrackingResult = self._vr.TrackingResult_Running_OK
            self._fill(x, p, q)

    @staticmethod
    def _fill(x, p, q):
        m = Q.to_matrix(q)
        for r in range(3):
            for c in range(3):
                x.mDeviceToAbsoluteTracking.m[r][c] = m[r][c]
            x.mDeviceToAbsoluteTracking.m[r][3] = p[r]

    def getRawZeroPoseToStandingAbsoluteTrackingPose(self):
        m = self._vr.HmdMatrix34_t()
        for r in range(3):
            m.m[r][r] = 1.0
        m.m[1][3] = self.world.room.shift[1]
        return m

    def getTrackedDeviceClass(self, i):
        v = self._vr
        kind = self.things[i].kind if i < len(self.things) else 'tracker'
        return {'headset': v.TrackedDeviceClass_HMD, 'controller': v.TrackedDeviceClass_Controller}.get(kind, v.TrackedDeviceClass_GenericTracker)

    def getStringTrackedDeviceProperty(self, i, p):
        v = self._vr
        if i >= 32:
            model, maker, system, typ, serial = 'VMT', 'VirtualMotionTracker', 'vmt', 'vive_tracker', f'VMT_{i - 32}'
        else:
            (model, maker, system, typ), serial = self.things[i].label(), f'PRETEND-{self.things[i].role}'
        return {v.Prop_SerialNumber_String: serial, v.Prop_ModelNumber_String: model, v.Prop_ManufacturerName_String: maker, v.Prop_TrackingSystemName_String: system, v.Prop_ControllerType_String: typ}[p]

    def getFloatTrackedDeviceProperty(self, i, p):
        return self.things[i].battery

    def getControllerRoleForTrackedDeviceIndex(self, i):
        return {'leftHand': self._vr.TrackedControllerRole_LeftHand, 'rightHand': self._vr.TrackedControllerRole_RightHand}.get(self.things[i].role, 0)

    def getTrackedDeviceActivityLevel(self, i):
        t = self.things[i]
        return self._vr.k_EDeviceActivityLevel_Standby if t.asleep or t.lying and time.monotonic() - t.since > 5 else self._vr.k_EDeviceActivityLevel_UserInteraction

    # ---- fingers
    def VRInput(self):
        return self

    def setActionManifestPath(self, p):
        with open(p, encoding='utf-8'):
            pass

    def getActionSetHandle(self, n):
        return 7

    def getActionHandle(self, n):
        return 1 if 'left' in n else 2

    def updateActionState(self, sets):
        pass

    def _hand(self, a):
        return next((t for t in self.things if t.role == ('leftHand' if a == 1 else 'rightHand')), None)

    def getSkeletalActionData(self, a):
        d, t = self._vr.InputSkeletalActionData_t(), self._hand(a)
        d.bActive = bool(t and t.here and t.tracked and not t.lying)
        return d

    def getSkeletalSummaryData(self, a, kind):
        d, W = self._vr.VRSkeletalSummaryData_t(), self.world
        curl = W.person.at(W.time(time.monotonic()) - self.LATE).curl if self._hand(a).hand else 0.0  # buttons know nothing here
        for i in range(5):
            d.flFingerCurl[i] = curl
        return d

    def getSkeletalTrackingLevel(self, a):
        return self._vr.EVRSkeletalTrackingLevel(2 if self._hand(a).hand else 0)
