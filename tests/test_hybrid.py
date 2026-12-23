"""Headset, controllers and trackers together with a camera, on a pretend person whose real movement is known."""
import json
import time

import numpy as np
import pytest

from streamavatar import quat as Q
from streamavatar.config import DEFAULTS, ConfigError, merge
from streamavatar.metrics import Metrics
from streamavatar.motion import Motion, relaxed
from streamavatar.trackers.align import fit, spin, turn, wrap
from streamavatar.trackers.reader import SteamVr
from vrsim import Play, Room

QUEST = ['head', 'leftHand', 'rightHand']
FULL = [*QUEST, 'hips', 'leftFoot', 'rightFoot']


def state(p, id):
    return next(d['state'] for d in p.h.status()['devices'] if d['id'] == id)


def leads(p, part):
    return p.h.status()['parts'][part]['from']


@pytest.fixture(scope='module')
def quest():
    """Ten seconds with a camera, then a headset and controllers join for twelve."""
    p = Play(Room())
    p.go(8)
    p.before, p.shaky = p.error(), p.jump(p.t - 5)
    p.at = p.t
    return p.go(12, QUEST)


def test_the_spaces_line_up_by_themselves(quest):
    a, room = quest.h.align, quest.room
    assert abs(np.degrees(wrap(a.now[0] - room.theta))) < 4 and np.abs(a.now[1] - room.shift).max() < 0.12
    s = quest.h.status()['lined_up']
    assert s['done'] and abs(s['camera_behind_ms'] - 90) < 30 and abs(s['camera_size_factor'] - 1 / 0.94) < 0.02


def test_devices_lead_and_the_camera_fills_the_rest(quest):
    e, b = quest.error(), quest.before
    assert e['head'] < 4 and e['leftHand'] < 6 and e['rightHand'] < 6 and b['head'] > e['head'] + 2
    assert e['leftUpperLeg'] < b['leftUpperLeg'] + 3 and e['chest'] < b['chest'] + 2
    assert leads(quest, 'head') == ['headset-head'] and leads(quest, 'leftArm') == ['controller-leftHand'] and leads(quest, 'legs') == ['camera']


def test_joining_is_not_seen(quest):
    turn_, step = quest.jump(quest.at)
    assert turn_ < 1.7 * quest.shaky[0] and step < 1.5 * quest.shaky[1] + 1


def test_trackers_join_and_leave_while_it_runs():
    p = Play(Room())
    p.go(3).go(7, QUEST)
    a = p.t
    p.go(9, FULL)
    e = p.error()
    assert e['hips'] < 2 and e['leftFoot'] < 5 and e['rightFoot'] < 5 and leads(p, 'torso') == ['tracker-hips'] and len(leads(p, 'legs')) == 2
    p.go(3, QUEST)
    assert leads(p, 'legs') == ['camera'] and leads(p, 'torso') == ['camera'] and leads(p, 'head') == ['headset-head']
    p.go(3)
    assert leads(p, 'head') == ['camera'] and p.sent[-1][1] is p.h.cam  # nothing of ours in between any more
    assert p.jump(a)[0] < 14 and p.jump(a)[1] < 9
    p.go(4, QUEST)
    assert leads(p, 'head') == ['headset-head']


def test_a_controller_that_is_put_down_hands_the_arm_to_the_camera():
    p = Play(Room())
    p.go(3).go(7, QUEST)
    a = p.t
    p.go(5, QUEST, frozen={'leftHand': a})
    assert state(p, 'controller-leftHand') == 'put down' and leads(p, 'leftArm') == ['camera'] and leads(p, 'rightArm') == ['controller-rightHand']
    assert p.error(1)['leftUpperArm'] < 20 and p.error(1)['leftHand'] < 25
    p.go(3, QUEST)
    assert state(p, 'controller-leftHand') == 'leading' and p.error(1)['leftHand'] < 8


@pytest.mark.parametrize('role,more,why', [('head', {'worn': False}, 'taken off'), ('rightHand', {'worn': False}, 'asleep'), ('rightHand', {'ok': False}, 'lost')])
def test_asleep_lost_or_taken_off(role, more, why):
    p = Play(Room())
    p.go(3).go(6, QUEST)
    p.go(2, QUEST, more={role: more})
    kind = 'headset' if role == 'head' else 'controller'
    assert state(p, f'{kind}-{role}') == why and leads(p, 'head' if role == 'head' else 'rightArm') == ['camera']
    p.go(2, QUEST)
    assert state(p, f'{kind}-{role}') == 'leading'


def test_standing_still_is_not_put_down():
    room = Room()
    p = Play(room)
    p.go(3).go(6, QUEST)
    room.person.still = True
    p.go(6, QUEST)
    assert all(d['state'] == 'leading' for d in p.h.status()['devices'])


def test_guessed_legs_come_after_a_camera_that_sees_them():
    vd = {r: {'maker': 'Virtual Desktop'} for r in ('leftFoot', 'rightFoot', 'hips')}
    room = Room()
    p = Play(room)
    p.go(3).go(9, FULL, more=vd)
    assert state(p, 'tracker-leftFoot') == 'standing by' and leads(p, 'legs') == ['camera'] and leads(p, 'torso') == ['tracker-hips']
    room.blind = {'legs'}  # the camera sees no legs any more: a guess is better than none
    p.go(3, FULL, more=vd)
    assert state(p, 'tracker-leftFoot') == 'leading' and len(leads(p, 'legs')) == 2
    room.blind = set()
    p.go(2, FULL, more=vd)
    assert leads(p, 'legs') == ['camera']
    p.h.set({**p.h.cfg, 'devices': {'tracker-leftFoot': {'guess': 'no'}, 'tracker-rightFoot': {'guess': 'no'}}}, {**DEFAULTS['tracking'], 'height': 1.75})
    p.go(1, FULL, more=vd)
    assert len(leads(p, 'legs')) == 2


def test_you_decide_for_each_part_and_device():
    p = Play(Room(), prefer={**DEFAULTS['hybrid']['prefer'], 'leftArm': 'camera'}, devices={'controller-rightHand': {'use': 'off'}})
    p.go(3).go(6, QUEST)
    assert leads(p, 'leftArm') == ['camera'] and state(p, 'controller-leftHand') == 'standing by' and leads(p, 'rightArm') == ['camera'] and state(p, 'controller-rightHand') == 'off'
    assert p.h.align.good and 'leftHand' in p.h.align.off  # it leads nothing, and still helps to line things up


def test_one_bad_source_is_left_out_and_pulls_nobody_along():
    room = Room()
    p = Play(room)
    p.go(3).go(8, FULL)
    good = p.h.align.now[0]
    room.mount['hips'] = (room.mount['hips'][0] + (0.5, 0.0, 0.4), room.mount['hips'][1])  # the belt slips a long way
    p.go(8, FULL)
    assert state(p, 'tracker-hips') == 'disagrees' and leads(p, 'torso') == ['camera'] and state(p, 'headset-head') == state(p, 'tracker-leftFoot') == 'leading'
    assert abs(np.degrees(wrap(p.h.align.now[0] - good))) < 3 and p.error(2)['hips'] < 6
    from streamavatar.diagnose import findings
    f = findings({'cameras': [], 'timings_ms': {}, 'outputs': [], 'renderer': {'connected': True}, 'trackers': p.h.status()}, DEFAULTS)
    assert any('left out for now' in x['problem'] for x in f)


@pytest.mark.parametrize('camera', [True, False])
def test_finds_out_where_nameless_trackers_are_worn(camera):
    p = Play(Room())
    nameless = {r: {'nameless': True} for r in ('hips', 'leftFoot', 'rightFoot')}
    p.room.person.still = not camera  # without a camera you have to stand up straight for a moment
    p.go(3, camera=camera).go(8, FULL, camera=camera, more=nameless)
    worn = {d['id']: d['part'] for d in p.h.status()['devices']}
    assert worn['tracker-hips'] == 'hips' and worn['tracker-leftFoot'] == 'leftFoot' and worn['tracker-rightFoot'] == 'rightFoot'


def test_works_with_no_camera_at_all():
    p = Play(Room())
    p.room.person.still = True
    p.go(2, FULL, camera=False)
    p.room.person.still = False
    p.go(6, FULL, camera=False)
    e = p.error()
    # Turns against where you looked at the start, since no camera says where the front is.
    m = p.sent[-1][1]
    assert m.live['torso'] == m.live['legs'] == 1 and m.joints and p.jump(p.t - 5.5)[0] < 14 and e['rightLowerLeg'] < 90
    assert abs(m.joints['leftAnkle'][1] - p.room.person.at(p.t).joints['leftAnkle'][1]) < 0.08


def test_a_moved_headset_space_is_followed_without_a_jump():
    """The headset loses its room and starts a new one, a metre away and turned."""
    room = Room()
    p = Play(room)
    p.go(3).go(8, QUEST)
    a = p.t
    room.theta, room.shift = room.theta + 0.5, room.shift + (0.6, 0, 0.5)
    p.go(25, QUEST)
    assert abs(np.degrees(wrap(p.h.align.now[0] - room.theta))) < 6 and p.jump(a)[0] < 25 and p.error()['head'] < 7


def test_sitting_for_a_while_teaches_nothing_wrong():
    room = Room()
    p = Play(room)
    p.go(3).go(8, FULL)
    before = p.h.devices['tracker-hips'].off_p.copy()
    room.person.squat = 0.75  # hips 23 cm lower, as on a high chair
    p.go(12, FULL)
    assert np.linalg.norm(p.h.devices['tracker-hips'].off_p - before) < 0.06 and p.error()['hips'] < 4
    room.blind = {'legs'}
    p.go(4, QUEST)
    knee = np.degrees(Q.angle(p.sent[-1][1].bones['leftLowerLeg']))
    assert knee > 45  # with nobody seeing the legs, the headset's height still bends the knees


def test_fit_ignores_a_liar():
    r = np.random.default_rng(0)
    b, th, T = r.normal(size=(300, 3)), 0.7, np.array([1.0, 0.2, -2.0])
    who = np.arange(300) % 4
    a = spin(th, b) + T + r.normal(0, 0.02, (300, 3))
    a[who == 2] += (0.7, 0, 0.3)
    got = fit(a, b, np.ones(300), who)
    assert abs(got[0] - th) < 0.02 and np.abs(got[1] - T).max() < 0.02 and got[2][2] > 0.5 and got[3] < 0.1
    assert fit(a[:4] * 0, b[:4] * 0, np.ones(4), who[:4]) is None


# ---- what goes out
def test_no_second_tracker_where_a_real_one_is(monkeypatch):
    from streamavatar.outputs import steamvr, vrchat
    p = Play(Room())
    p.go(3).go(8, FULL)
    m = p.sent[-1][1]
    out = []
    for mod in (steamvr, vrchat):
        monkeypatch.setattr(mod, 'message', lambda a, *v: (a, *v))
    v = vrchat.VrChat({**DEFAULTS['outputs']['vrchat'], 'elbows': True})
    v.osc.bundle = out.extend
    v.send(m)
    sent = {int(x[0].split('/')[3]) for x in out if '/position' in x[0] and 'head' not in x[0]}
    assert sent == {4, 5, 6, 7, 8}  # chest, knees and elbows; hips and feet are real
    s, out = steamvr.SteamVr({**DEFAULTS['outputs']['steamvr'], 'headless': True}), []
    s.osc.bundle = out.extend
    s.send(m)
    on = {x[1]: x for x in out if x[0] == '/VMT/Raw/Driver'}
    assert [on[i][2] for i in (1, 2, 3)] == [0, 0, 0] and on[4][2] == 7 and steamvr.HEAD not in on and on[steamvr.LEFT][2] == 0
    # The knee we make is where the real knee is in SteamVR's own space.
    knee, _ = p.room.raw(p.room.person.at(p.t).joints['leftKnee'], Q.ID)
    assert np.linalg.norm(np.array(on[5][4:7]) - knee) < 0.12


# ---- reading SteamVR
class Pretend:
    """The parts of the openvr package that are used, with its real structures."""

    def __init__(self):
        import openvr as vr
        self.vr, self.up, self.quit, self.calls = vr, True, False, 0
        self.things = {0: ('hmd', vr.TrackedDeviceClass_HMD, 'Quest 3', 'oculus'), 1: ('L1', vr.TrackedDeviceClass_Controller, 'Touch', 'oculus_touch'), 2: ('R1', vr.TrackedDeviceClass_Controller, 'Touch', 'oculus_touch'),
                       3: ('LHR-1', vr.TrackedDeviceClass_GenericTracker, 'Vive Tracker', 'vive_tracker_waist'), 4: ('VMT_2', vr.TrackedDeviceClass_GenericTracker, 'VMT', 'vive_tracker_left_foot'), 5: ('LHB', vr.TrackedDeviceClass_TrackingReference, 'Base', '')}

    def __getattr__(self, k):
        return getattr(self.vr, k)

    def init(self, kind):
        assert kind == self.vr.VRApplication_Background  # never starts SteamVR by itself
        self.calls += 1
        if not self.up:
            raise RuntimeError('not running')
        self.quit = False
        return self

    def shutdown(self):
        self.calls += 100

    def pollNextEvent(self, ev):
        if self.quit and self.up:
            self.up, ev.eventType = False, self.vr.VREvent_Quit
            return True
        return False

    def getDeviceToAbsoluteTrackingPose(self, space, ahead, poses):
        assert space == self.vr.TrackingUniverseRawAndUncalibrated
        for i in self.things:
            poses[i].bDeviceIsConnected = poses[i].bPoseIsValid = True
            poses[i].eTrackingResult = self.vr.TrackingResult_Running_OK
            for r in range(3):
                poses[i].mDeviceToAbsoluteTracking.m[r][r] = 1.0
                poses[i].mDeviceToAbsoluteTracking.m[r][3] = i + r / 10

    def getRawZeroPoseToStandingAbsoluteTrackingPose(self):
        m = self.vr.HmdMatrix34_t()
        for r in range(3):
            m.m[r][r] = 1.0
        m.m[1][3] = 0.4
        return m

    def getTrackedDeviceClass(self, i):
        return self.things[i][1]

    def getStringTrackedDeviceProperty(self, i, p):
        v = self.vr
        return {v.Prop_SerialNumber_String: self.things[i][0], v.Prop_ModelNumber_String: self.things[i][2], v.Prop_ControllerType_String: self.things[i][3], v.Prop_ManufacturerName_String: 'Maker', v.Prop_TrackingSystemName_String: 'system'}[p]

    def getFloatTrackedDeviceProperty(self, i, p):
        return 0.8

    def getControllerRoleForTrackedDeviceIndex(self, i):
        return {1: self.vr.TrackedControllerRole_LeftHand, 2: self.vr.TrackedControllerRole_RightHand}.get(i, 0)

    def getTrackedDeviceActivityLevel(self, i):
        return self.vr.k_EDeviceActivityLevel_Standby if i == 2 else self.vr.k_EDeviceActivityLevel_UserInteraction

    def VRInput(self):
        return self

    def setActionManifestPath(self, p):
        with open(p, encoding='utf-8') as f:
            d = json.load(f)
        import os
        for b in d['default_bindings']:
            with open(os.path.join(os.path.dirname(p), b['binding_url']), encoding='utf-8') as f:
                assert json.load(f)['controller_type'] == b['controller_type']

    def getActionSetHandle(self, n):
        return 7

    def getActionHandle(self, n):
        return 1 if 'left' in n else 2

    def updateActionState(self, sets):
        assert sets[0].ulActionSet == 7

    def getSkeletalActionData(self, a):
        d = self.vr.InputSkeletalActionData_t()
        d.bActive = a == 1
        return d

    def getSkeletalSummaryData(self, a, kind):
        d = self.vr.VRSkeletalSummaryData_t()
        d.flFingerCurl[1] = 0.75
        return d

    def getSkeletalTrackingLevel(self, a):
        return self.vr.EVRSkeletalTrackingLevel(2)


def test_reads_steamvr_and_never_our_own_trackers(until, monkeypatch):
    vr, got = Pretend(), []
    monkeypatch.setattr(SteamVr, '_rest', lambda self, s: time.sleep(0.05))
    r = SteamVr(lambda t, d, f: got.append((t, d, f)), Metrics(), vr)
    try:
        assert until(lambda: len(got) > 20, 10)
        ds, floor = got[-1][1:]
        assert [(d.kind, d.side, d.role) for d in ds] == [('headset', None, None), ('controller', 'left', None), ('controller', 'right', None), ('tracker', None, 'hips')]
        assert np.allclose(ds[1].p, (1, 1.1, 1.2)) and np.allclose(ds[1].q, Q.ID) and floor[0][1] == pytest.approx(0.4)
        assert ds[1].curls[1] == 0.75 and ds[1].level == 2 and ds[2].curls is None and not ds[2].worn and ds[0].battery == 80
        assert not any('LHR' in d.id or 'hmd' in d.id for d in ds)
        rate = (len(got) - 1) / (got[-1][0] - got[0][0])
        assert rate < 100
        vr.quit = True  # SteamVR closes: let go at once, then wait for it to come back
        assert until(lambda: r.state.startswith('waiting'), 5) and vr.calls >= 101
        assert until(lambda: got[-1][1] == [], 5)
        vr.up = True
        n = len(got)
        assert until(lambda: len(got) > n + 5 and r.state == 'connected', 5)
    finally:
        r.stop()


# ---- in the app
def test_settings_are_checked():
    ok = merge(DEFAULTS, {'hybrid': {'devices': {'tracker-1a2b': {'part': 'hips'}}}})
    ok = merge(ok, {'hybrid': {'devices': {'tracker-1a2b': {'use': 'off'}}, 'prefer': {'legs': 'camera'}}})
    assert ok['hybrid']['devices'] == {'tracker-1a2b': {'part': 'hips', 'use': 'off'}}
    assert merge(ok, {'hybrid': {'devices': {'tracker-1a2b': None}}})['hybrid']['devices'] == {}
    for bad in ({'devices': {'x y': {}}}, {'devices': {'tracker-1': {'part': 'tail'}}}, {'devices': {'tracker-1': {'colour': 'red'}}}, {'prefer': {'legs': 'magic'}}, {'prefer': {'tail': 'auto'}}, {'devices': []}):
        with pytest.raises(ConfigError):
            merge(DEFAULTS, {'hybrid': bad})


def test_in_the_whole_app(monkeypatch, tmp_path, clip, until):
    from pair import main_app
    from streamavatar import api
    from streamavatar.trackers import reader
    room = Room()

    class Vr:
        state = 'connected'

        def __init__(self, take, metrics, vr=None):
            import threading
            self.on = True
            self.t0 = time.monotonic()

            def run():
                while self.on:
                    now = time.monotonic()
                    take(now, [room.device(now, r) for r in QUEST], room.floor)
                    time.sleep(0.02)
            threading.Thread(target=run, daemon=True).start()

        def stop(self):
            self.on = False
    monkeypatch.setattr(reader, 'SteamVr', Vr)
    import socket
    with socket.create_server(('127.0.0.1', 0)) as s:
        port = s.getsockname()[1]
    a = main_app(str(tmp_path), port, clip, link={'on': False}, tracking={'track_fps': 12})
    try:
        assert until(lambda: a.metrics.counts.get('poses', 0) > 5, 20)
        assert api.call(a, 'trackers', {}, 0, 'ai')['devices'] == []
        a.change({'hybrid': {'on': True}}, 'you')
        assert until(lambda: a.hybrid.active, 20)
        s = api.call(a, 'trackers', {}, 0, 'ai')
        assert len(s['devices']) == 3 and s['steamvr'] == 'connected' and set(s['parts']) == set(DEFAULTS['hybrid']['prefer'])
        api.call(a, 'tracker', {'id': 'controller-leftHand', 'use': 'off'}, 2, 'ai')
        assert until(lambda: any(d['state'] == 'off' for d in a.status()['trackers']['devices']), 5)
        api.call(a, 'prefer', {'part': 'legs', 'source': 'camera'}, 2, 'ai')
        assert a.cfg['hybrid']['prefer']['legs'] == 'camera' and a.hybrid.cfg['prefer']['legs'] == 'camera'
        a.action({'do': 'recenter'})
        json.dumps(a.status(), default=float)
        a.change({'hybrid': {'on': False}}, 'you')
        n = len(a.seen)
        assert a.hybrid is None and until(lambda: len(a.seen) > n + 5, 10) and not a.metrics.counts.get('hybrid errors') and not a.metrics.counts.get('mixing errors')
    finally:
        a.stop()


def test_fingers_from_a_tracked_hand():
    p = Play(Room())
    p.room.blind = {'leftFingers'}
    p.go(3).go(5, QUEST, more={'leftHand': {'curls': [0, 1, 1, 1, 1], 'level': 2}, 'rightHand': {'curls': [0, 1, 1, 1, 1], 'level': 0}})
    m = p.sent[-1][1]
    bend = lambda s: np.degrees(Q.angle(m.bones[s + 'IndexProximal']))
    assert bend('left') > 60 and leads(p, 'leftFingers') == ['controller-leftHand']
    assert leads(p, 'rightFingers') == ['camera'] and bend('right') < 40  # buttons only guess at fingers, and the camera sees them
    assert np.allclose(relaxed('leftIndexProximal'), Motion().bones.get('x', relaxed('leftIndexProximal'))) and turn(0)[3] == 1


def test_an_elbow_goes_round_and_not_through_the_arm():
    from streamavatar.trackers.body import Limb
    arm, a, c, ups = Limb(), np.zeros(3), np.array([0.35, -0.3, 0.1]), []
    for i in range(120):  # what is known of the elbow changes to the very opposite side
        hint = c / 2 + np.array([0.0, 0.1, 0.3]) * (1 if i < 40 else -1)
        up, fore, _ = arm(a, c, 0.28, 0.25, hint, np.array([0.0, 0.0, 1.0]), 0.001, 1 / 60)
        assert abs(np.linalg.norm(up) - 0.28) < 1e-6 and np.linalg.norm(up + fore - c) < 1e-6
        ups.append(up)
    turns = [np.degrees(np.arccos(np.clip(x @ y / 0.28 ** 2, -1, 1))) for x, y in zip(ups, ups[1:])]
    assert max(turns) < 9 and np.degrees(np.arccos(ups[39] @ ups[-1] / 0.28 ** 2)) > 30
