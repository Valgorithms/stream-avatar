"""Reads what SteamVR tracks. It joins a SteamVR that is running, never starts one, and leaves when SteamVR closes.

A Quest gets here through Virtual Desktop, Steam Link, Meta Link or ALVR. Places are in SteamVR's raw space, which stays
put when somebody presses "reset view". Devices that Virtual Motion Tracker makes are left out, since those are our own.
"""
import hashlib
import os
import re
import threading
import time

import numpy as np

from .. import quat as Q

FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'steamvr')
ROLES = {'waist': 'hips', 'chest': 'chest', 'left_foot': 'leftFoot', 'right_foot': 'rightFoot', 'left_knee': 'leftKnee', 'right_knee': 'rightKnee', 'left_elbow': 'leftElbow', 'right_elbow': 'rightElbow',
         'left_wrist': 'leftHand', 'right_wrist': 'rightHand', 'left_ankle': 'leftFoot', 'right_ankle': 'rightFoot'}
OWN = re.compile(r'\bvmt\b|^vmt_|virtual ?motion ?tracker', re.I)
# Programs that work legs out from the head and hands. What they send for legs is a guess, however exact it looks.
GUESSERS = re.compile(r'virtual ?desktop|oculus|meta|quest|standable|steam ?link|vrlink|alvr', re.I)


class Raw:
    """One device at one moment. p: metres, q: turn, both in SteamVR's raw space (right-handed, +Y up, forward is -Z)."""
    __slots__ = ('id', 'kind', 'side', 'role', 'name', 'maker', 'p', 'q', 'ok', 'worn', 'battery', 'curls', 'level')

    def __init__(self, id, kind, p=(0, 0, 0), q=Q.ID, side=None, role=None, name='', maker='', ok=True, worn=True, battery=None, curls=None, level=0):
        self.id, self.kind, self.side, self.role, self.name, self.maker = id, kind, side, role, name, maker
        self.p, self.q, self.ok, self.worn, self.battery, self.curls, self.level = np.asarray(p, float), np.asarray(q, float), ok, worn, battery, curls, level


def matrix(m):
    a = np.array([[m[i][j] for j in range(4)] for i in range(3)], float)
    return a[:, 3], Q.from_matrix(a[:, :3])


class SteamVr:
    """Calls take(time, devices, floor) up to 90 times a second. floor: raw space to standing space, as (place, turn)."""

    def __init__(self, take, metrics, vr=None, rate=90):
        self.take, self.metrics, self.vr, self.rate = take, metrics, vr, rate
        self.state, self._stop, self.system, self.info, self.hands = 'looking for SteamVR', False, None, {}, None
        self._thread = threading.Thread(target=self._run, name='steamvr in', daemon=True)
        self._thread.start()

    def _run(self):
        if self.vr is None:
            try:
                import openvr
            except ImportError:
                self.state = 'the openvr package is missing; run setup again'
                return
            self.vr = openvr
        while not self._stop:
            try:
                self.system = self.vr.init(self.vr.VRApplication_Background)
            except Exception as e:  # SteamVR isn't installed or isn't running
                self.state = 'SteamVR is not installed' if type(e).__name__ in ('InitError_Init_PathRegistryNotFound', 'InitError_Init_InstallationNotFound') else 'waiting for SteamVR to start'
                self._rest(4)
                continue
            self.state, self.info, self.hands = 'connected', {}, None
            self.metrics.event('info', 'Connected to SteamVR.')
            try:
                self._hands()
                self._read()
            except Exception as e:
                self.metrics.event('warning', f'Reading from SteamVR stopped: {type(e).__name__}: {str(e)[:120]}')
            finally:
                try:
                    self.vr.shutdown()
                except Exception:
                    pass
                self.take(time.monotonic(), [], None)
            self.state = 'waiting for SteamVR to start'
            self._rest(6)

    def _rest(self, s):
        end = time.monotonic() + s
        while time.monotonic() < end and not self._stop:
            time.sleep(0.1)

    def _hands(self):
        """Fingers come through SteamVR's own input system. Without it, everything else still works."""
        vr = self.vr
        try:
            inp = vr.VRInput()
            inp.setActionManifestPath(os.path.join(FOLDER, 'actions.json'))
            sets = (vr.VRActiveActionSet_t * 1)()
            sets[0].ulActionSet = inp.getActionSetHandle('/actions/main')
            self.hands = inp, sets, {s: inp.getActionHandle(f'/actions/main/in/{s}_hand') for s in ('left', 'right')}
        except Exception as e:
            self.metrics.event('info', f'SteamVR gives no fingers here: {type(e).__name__}.')

    def _text(self, i, prop):
        try:
            v = self.system.getStringTrackedDeviceProperty(i, prop)
            return v.decode(errors='replace') if isinstance(v, bytes) else str(v)
        except Exception:
            return ''

    def _about(self, i):
        """What doesn't change about a device. Serial numbers are only used to make a short id."""
        vr = self.vr
        kind = {vr.TrackedDeviceClass_HMD: 'headset', vr.TrackedDeviceClass_Controller: 'controller', vr.TrackedDeviceClass_GenericTracker: 'tracker'}.get(self.system.getTrackedDeviceClass(i))
        if kind is None:
            return None
        serial, model, maker, system, typ = (self._text(i, p) for p in (vr.Prop_SerialNumber_String, vr.Prop_ModelNumber_String, vr.Prop_ManufacturerName_String, vr.Prop_TrackingSystemName_String, vr.Prop_ControllerType_String))
        if any(OWN.search(x) for x in (serial, model, maker, system)):
            return None
        role = next((v for k, v in ROLES.items() if typ.endswith(k)), None) if kind == 'tracker' else None
        return {'id': f'{kind}-{hashlib.sha256(serial.encode()).hexdigest()[:4]}', 'kind': kind, 'role': role, 'name': model or kind, 'maker': f'{maker} {system} {model}'}

    def _read(self):
        vr, S = self.vr, self.system
        poses, ev, slow = (vr.TrackedDevicePose_t * vr.k_unMaxTrackedDeviceCount)(), vr.VREvent_t(), 0.0
        battery, side, floor, due = {}, {}, None, time.monotonic()
        while not self._stop:
            while S.pollNextEvent(ev):
                if ev.eventType == vr.VREvent_Quit:
                    self.metrics.event('info', 'SteamVR closed.')
                    return
                if ev.eventType in (vr.VREvent_TrackedDeviceActivated, vr.VREvent_TrackedDeviceUpdated, vr.VREvent_PropertyChanged, vr.VREvent_TrackedDeviceRoleChanged):
                    self.info.pop(ev.trackedDeviceIndex, None)
                    slow = 0.0
            now = time.monotonic()
            S.getDeviceToAbsoluteTrackingPose(vr.TrackingUniverseRawAndUncalibrated, 0.0, poses)
            look = now >= slow
            if look:  # what changes slowly is asked for twice a second
                slow = now + 0.5
                floor = matrix(S.getRawZeroPoseToStandingAbsoluteTrackingPose().m)
            curls = self._fingers()
            out = []
            for i in range(vr.k_unMaxTrackedDeviceCount):
                x = poses[i]
                if not x.bDeviceIsConnected:
                    self.info.pop(i, None)
                    continue
                if i not in self.info:
                    self.info[i] = self._about(i)
                a = self.info[i]
                if not a:
                    continue
                if look:
                    side[i] = {vr.TrackedControllerRole_LeftHand: 'left', vr.TrackedControllerRole_RightHand: 'right'}.get(S.getControllerRoleForTrackedDeviceIndex(i)) if a['kind'] == 'controller' else None
                    a['worn'] = S.getTrackedDeviceActivityLevel(i) != vr.k_EDeviceActivityLevel_Standby
                    try:
                        battery[i] = round(100 * S.getFloatTrackedDeviceProperty(i, vr.Prop_DeviceBatteryPercentage_Float))
                    except Exception:
                        battery[i] = None
                p, q = matrix(x.mDeviceToAbsoluteTracking.m)
                s = side.get(i)
                c, level = curls.get(s, (None, 0))
                out.append(Raw(a['id'], a['kind'], p, q, s, a['role'], a['name'], a['maker'], bool(x.bPoseIsValid) and x.eTrackingResult == vr.TrackingResult_Running_OK, a.get('worn', True), battery.get(i), c, level))
            self.take(now, out, floor)
            due = max(due + 1 / self.rate, now)
            time.sleep(max(0.001, due - time.monotonic()))

    def _fingers(self):
        if not self.hands:
            return {}
        inp, sets, actions = self.hands
        out = {}
        try:
            inp.updateActionState(sets)
        except Exception:
            return out
        for s, a in actions.items():
            try:
                if inp.getSkeletalActionData(a).bActive:
                    d = inp.getSkeletalSummaryData(a, self.vr.VRSummaryType_FromDevice)
                    out[s] = [float(x) for x in d.flFingerCurl], int(getattr(v := inp.getSkeletalTrackingLevel(a), 'value', v))
            except Exception:
                continue
        return out

    def stop(self):
        self._stop = True
        self._thread.join(2)
