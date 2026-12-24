"""What goes out to VRChat, SteamVR and other avatar programs, read back from the network and checked against known movement."""
import json
import math
import socket

import numpy as np
import pytest
from pythonosc.osc_bundle import OscBundle
from pythonosc.osc_message import OscMessage

from streamavatar import quat as Q
from streamavatar.metrics import Metrics
from streamavatar.motion import BONES, FINGERS, Motion, RELAXED, joints_from
from streamavatar.oscin import OscIn
from streamavatar.outputs import message
from streamavatar.outputs.steamvr import SteamVr, headless_settings
from streamavatar.outputs.vmc import Vmc
from streamavatar.outputs.vrchat import FACE_KEYS, VrChat, Walker


class Ear:
    def __init__(self):
        self.s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.s.bind(('127.0.0.1', 0))
        self.s.settimeout(0.3)
        self.port = self.s.getsockname()[1]

    def all(self):
        out = {}

        def take(m):
            if isinstance(m, OscBundle):
                for x in m:
                    take(x)
            else:
                out.setdefault(m.address, []).append(m.params)
        while True:
            try:
                d = self.s.recv(65536)
            except TimeoutError:
                return out
            assert len(d) <= 1450, 'must fit one network packet'
            take(OscBundle(d) if OscBundle.dgram_is_bundle(d) else OscMessage(d))


@pytest.fixture
def ear():
    e = Ear()
    yield e
    e.s.close()


def body(bones=None, height=1.7):
    m = Motion(1.0)
    m.bones = {b: Q.ID for b in BONES} | (bones or {})
    m.joints = joints_from(m.bones, height)
    m.live = {g: 1.0 for g in ('torso', 'head', 'legs', 'leftArm', 'rightArm', 'face')}
    return m


VR = {'host': '127.0.0.1', 'trackers': True, 'elbows': False, 'align': 'stream', 'walk': False, 'face': False}


def test_vrchat_trackers(ear):
    o = VrChat({**VR, 'port': ear.port})
    o.send(body())
    r = ear.all()
    hips, left, right = (r[f'/tracking/trackers/{i}/position'][0] for i in (1, 2, 3))
    assert 0.8 < hips[1] < 1.05 and 0 < left[1] < 0.2
    assert left[0] < 0 < right[0]  # Unity: facing +Z, the left foot is at -X
    assert r['/tracking/trackers/1/rotation'][0] == pytest.approx([0, 0, 0], abs=1e-3)
    assert 1.4 < r['/tracking/trackers/head/position'][0][1] < 1.7
    assert '/tracking/trackers/7/position' not in r


def test_vrchat_turns(ear):
    o = VrChat({**VR, 'port': ear.port})
    o.send(body({'hips': Q.axis((0, 1, 0), math.radians(40))}))  # a turn to the person's left
    assert ear.all()['/tracking/trackers/1/rotation'][0] == pytest.approx([0, -40, 0], abs=.1)
    o.send(body({'hips': Q.axis((1, 0, 0), math.radians(30))}))  # leaning forward
    assert ear.all()['/tracking/trackers/1/rotation'][0] == pytest.approx([30, 0, 0], abs=.1)


def march(w, seconds, rate=2.2, lift=.6, t0=0.0, **k):
    out = None
    for i in range(int(seconds * 30)):
        t = t0 + i / 30
        p = math.sin(t * rate * math.pi)
        out = w.step(body({'leftUpperLeg': Q.axis((1, 0, 0), -lift * max(0, p)), 'leftLowerLeg': Q.axis((1, 0, 0), lift * max(0, p)),
                           'rightUpperLeg': Q.axis((1, 0, 0), -lift * max(0, -p)), 'rightLowerLeg': Q.axis((1, 0, 0), lift * max(0, -p)), **k}), t)
    return out


def test_walking_on_the_spot():
    w = Walker()
    assert march(w, 2, lift=0)[0]['Vertical'] == 0
    assert march(w, 2.5, t0=2)[0]['Vertical'] > 0.35
    assert march(w, 1.5, lift=0, t0=4.5)[0]['Vertical'] == 0  # stops soon after your feet do
    assert march(Walker(), 1, lift=0, hips=Q.axis((0, 1, 0), math.radians(45)))[0]['LookHorizontal'] < -0.5  # turned left
    assert march(Walker(), 1, lift=0, hips=Q.axis((0, 1, 0), math.radians(10)))[0]['LookHorizontal'] == 0
    assert march(Walker(), 2, lift=.25)[0]['Vertical'] == 0  # shuffling your feet is not walking


def test_lean_side_is_right():
    # Tipping toward the person's own left (+X here) must step to their left, which VRChat calls -1.
    q = Q.axis((0, 0, 1), math.radians(-20))
    assert Q.rot(q, np.array([0, 1.0, 0]))[0] > 0
    assert march(Walker(), 1, lift=0, hips=q)[0]['Horizontal'] < -0.3


def test_axes_are_let_go_at_the_end(ear):
    o = VrChat({**VR, 'port': ear.port, 'trackers': False, 'walk': True})
    m = body()
    m.extra = {'walk': (1.0, 0.0)}
    o.send(m)
    assert ear.all()['/input/Vertical'] == [[1.0]]
    o.stop()
    r = ear.all()
    assert r['/input/Vertical'][-1] == [0.0] and r['/input/Jump'][-1] == [0]


def test_face_blob(ear):
    o = VrChat({**VR, 'port': ear.port, 'trackers': False, 'face': True})
    m = body()
    m.arkit = {'jawOpen': .5, 'eyeBlinkLeft': 1.0}
    o.send(m)
    b = ear.all()['/tracking/face/v1'][0][0]
    assert len(b) == 102 == len(FACE_KEYS)
    assert b[FACE_KEYS.index('JawOpen')] in (127, 128) and b[FACE_KEYS.index('EyeClosedLeft')] == 255 and b[FACE_KEYS.index('EyeClosedRight')] == 0


def test_vrchat_fingers_off_by_default(ear):
    o = VrChat({**VR, 'port': ear.port, 'trackers': False})
    m = body({f'leftIndex{j}': Q.axis((0, 0, -1), 1.4) for j in ('Proximal', 'Intermediate', 'Distal')})
    m.live.update(leftFingers=1.0, rightFingers=1.0)
    o.send(m)
    o.stop()
    r = ear.all()
    assert not [a for a in r if a.startswith('/avatar/parameters/SA/')]


def test_vrchat_fingers_osc_contract(ear):
    o = VrChat({**VR, 'port': ear.port, 'trackers': False, 'fingers': True})
    bones = {f'left{f}{j}': Q.axis((0, 0, -1), 1.4) for f in ('Middle', 'Ring', 'Little') for j in ('Proximal', 'Intermediate', 'Distal')}
    bones |= {f'leftIndex{j}': Q.axis((0, 0, -1), (0.3 + 3.6 * 3 / 7) / 3) for j in ('Proximal', 'Intermediate', 'Distal')}
    bones |= {f'leftThumb{j}': Q.axis((0, -1, 0), (0.3 + 1.9 * 5 / 7) / 3) for j in ('Metacarpal', 'Proximal', 'Distal')}
    m = body(bones)
    m.live.update(leftFingers=1.0, rightFingers=1.0)
    o.send(m)
    r = ear.all()
    assert r['/avatar/parameters/SA/Fingers/Enabled'] == [[True]]
    assert type(r['/avatar/parameters/SA/Fingers/Enabled'][0][0]) is bool
    expected_q = {'L': {'Thumb': 5, 'Index': 3, 'Middle': 7, 'Ring': 7, 'Little': 7},
                  'R': {f: 0 for f in FINGERS}}
    for tag in ('L', 'R'):
        for f in FINGERS:
            fv = r[f'/avatar/parameters/SA/F/{tag}/{f}'][0][0]
            assert type(fv) is float and 0.0 <= fv <= 1.0
            q = int(round(fv * 7))
            assert q == expected_q[tag][f]
            for bit in (1, 2, 4):
                bv = r[f'/avatar/parameters/SA/F/{tag}/{f}/{bit}'][0][0]
                assert type(bv) is bool and bv is bool(q & bit)
    assert len([a for a in r if a.startswith('/avatar/parameters/SA/F/')]) == 40
    o.stop()
    after = ear.all()
    assert after['/avatar/parameters/SA/Fingers/Enabled'][-1] == [False]
    assert type(after['/avatar/parameters/SA/Fingers/Enabled'][-1][0]) is bool


def test_vrchat_fingers_dedupe_and_gating(ear):
    o = VrChat({**VR, 'port': ear.port, 'trackers': False, 'fingers': True})
    q3_bones = {f'leftIndex{j}': Q.axis((0, 0, -1), (0.3 + 3.6 * 3 / 7) / 3) for j in ('Proximal', 'Intermediate', 'Distal')}
    m = body(dict(RELAXED) | q3_bones)
    m.live.update(leftFingers=1.0, rightFingers=1.0)
    o.send(m)
    ear.all()  # drain initial burst
    # Identical frame sends nothing
    o.send(m)
    assert ear.all() == {}
    # Changing only bit 1 (q=3 -> q=2) emits only the float and /1 bit
    m2 = body(dict(RELAXED) | {f'leftIndex{j}': Q.axis((0, 0, -1), (0.3 + 3.6 * 2 / 7) / 3) for j in ('Proximal', 'Intermediate', 'Distal')})
    m2.live.update(leftFingers=1.0, rightFingers=1.0)
    o.send(m2)
    diff = ear.all()
    assert set(diff) == {'/avatar/parameters/SA/F/L/Index', '/avatar/parameters/SA/F/L/Index/1'}
    assert diff['/avatar/parameters/SA/F/L/Index/1'] == [[False]]
    # Untracked left hand (RELAXED bones) and covered right hand emit nothing
    o2 = VrChat({**VR, 'port': ear.port, 'trackers': False, 'fingers': True})
    m3 = body(dict(RELAXED))
    m3.live.update(leftFingers=0.0, rightFingers=1.0)
    m3.extra = {'covered': ('rightWrist',)}
    o2.send(m3)
    assert ear.all() == {}
    o2.stop()
    assert ear.all()['/avatar/parameters/SA/Fingers/Enabled'][-1] == [False]


def test_vmc_and_back(ear):
    """Fingers sent as VMC and read by our own VMC input come back the same."""
    curl = Q.axis((0, 0, -1), 1.1)
    o = Vmc({'host': '127.0.0.1', 'port': ear.port})
    m = body({'leftIndexProximal': curl, 'head': Q.axis((0, 1, 0), .4)})
    m.expr, m.arkit = {'aa': .7, 'happy': 1.0}, {'jawOpen': .4}
    o.send(m)
    r = ear.all()
    assert len(r['/VMC/Ext/Bone/Pos']) == len(BONES) and ['A', pytest.approx(.7)] in r['/VMC/Ext/Blend/Val'] and ['Joy', pytest.approx(1.0)] in r['/VMC/Ext/Blend/Val']
    names = {p[0] for p in r['/VMC/Ext/Bone/Pos']}
    assert {'Hips', 'LeftUpperArm', 'LeftIndexProximal', 'LeftThumbProximal', 'LeftThumbIntermediate', 'LeftThumbDistal'} <= names
    q = OscIn(0, Metrics())
    try:
        for a, ps in r.items():
            for p in ps:
                q.take(message(a, *p).dgram)
        import time
        g = q.motion(time.monotonic())
        assert np.degrees(Q.angle(Q.mul(Q.conj(g.bones['leftIndexProximal']), curl))) < .1
        assert g.expr['aa'] == pytest.approx(.7) and g.arkit['jawOpen'] == pytest.approx(.4)
        assert 'head' not in g.bones  # only hands and face are taken from outside
    finally:
        q.stop()


def test_osc_hands_over_the_network(until):
    q, s = OscIn(0, Metrics()), socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    to = q.s.getsockname()
    import time
    for d in (b'\x00garbage', b'#bundle\x00', message('/avatar/hand/left/curl', 'a', 'b').dgram, message('/avatar/hand/right/curl', float('nan'), 1.0, 9.0, -4.0, 0.5).dgram, message('/avatar/face/aa', 0.8).dgram, message('/avatar/control/move_y', 1.0).dgram):
        s.sendto(d, to)
    m = until(lambda: (lambda x: x if x and 'aa' in x.expr and q.controls else None)(q.motion(time.monotonic())), 3)
    assert all(np.isfinite(v).all() for v in m.bones.values())
    assert Q.angle(m.bones['rightIndexProximal']) == pytest.approx(1.35, abs=.01) and Q.angle(m.bones['rightRingProximal']) < .01
    assert q.control(time.monotonic()) == {'move_y': 1.0}
    until(lambda: q.motion(time.monotonic()) is None, 2)  # a glove that stops sending lets go
    q.stop()


def test_steamvr_without_a_headset(ear):
    o = SteamVr({'host': '127.0.0.1', 'port': ear.port, 'headless': True, 'hands': 'auto'})
    fist = {f'left{f}{j}': Q.axis((0, 0, -1), 1.4) for f in ('Index', 'Middle', 'Ring', 'Little') for j in ('Proximal', 'Intermediate', 'Distal')}
    o.send(body(fist))
    r = ear.all()
    dev = {p[0]: p for p in r['/VMT/Room/Unity']}
    assert set(dev) == {1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 12}
    assert dev[9][1] == 1 and dev[9][4] > 1.4 and dev[11][1] == 5 and dev[12][1] == 6
    assert dev[11][3] < 0 < dev[12][3]  # left hand at -X
    sk = {(p[0], p[1]): p[2] for p in r['/VMT/Skeleton/Scalar']}
    assert sk[(11, 1)] != sk[(12, 1)] or sk[(11, 2)] != sk[(12, 2)]
    grip = [p for p in r['/VMT/Input/Trigger'] if p[:2] == [11, 1]][0][3]
    assert grip == 1.0 and [p for p in r['/VMT/Input/Trigger'] if p[:2] == [12, 1]][0][3] == 0.0


def test_steamvr_with_a_headset_leaves_hands_alone(ear):
    o = SteamVr({'host': '127.0.0.1', 'port': ear.port, 'headless': False, 'hands': 'auto'})
    o.send(body())
    r = ear.all()
    assert {p[0] for p in r['/VMT/Room/Unity']} == set(range(1, 9)) and '/VMT/Input/Trigger' not in r


def test_steamvr_skeleton_bones_31_transforms(ear):
    o = SteamVr({'host': '127.0.0.1', 'port': ear.port, 'headless': True, 'hands': 'auto', 'skeleton': 'bones'})
    fist = {f'left{f}{j}': Q.axis((0, 0, -1), 1.4) for f in ('Index', 'Middle', 'Ring', 'Little') for j in ('Proximal', 'Intermediate', 'Distal')}
    o.send(body(fist))
    r = ear.all()
    assert '/VMT/Skeleton/Scalar' not in r
    bones = {(p[0], p[1]): p for p in r['/VMT/Skeleton/Unity']}
    assert len(bones) == 62
    assert {(11, i) for i in range(31)} <= set(bones) and {(12, i) for i in range(31)} <= set(bones)
    assert sorted(p[0] for p in r['/VMT/Skeleton/Apply']) == [11, 12]
    for p in bones.values():
        assert len(p) == 9 and type(p[0]) is int and type(p[1]) is int
        assert all(type(x) is float and math.isfinite(x) for x in p[2:])
        assert np.linalg.norm(p[5:9]) == pytest.approx(1.0, abs=1e-4)
    # Left Index proximal (bone 7) should reflect fist curl while right Index proximal is identity
    assert not np.allclose(bones[(11, 7)][5:9], bones[(12, 7)][5:9], atol=0.1)
    assert np.allclose(bones[(12, 7)][5:9], [0.0, 0.0, 0.0, 1.0], atol=1e-4)


def test_steamvr_fingers_only_hybrid_mode(ear):
    o = SteamVr({'host': '127.0.0.1', 'port': ear.port, 'headless': False, 'hands': 'fingers', 'skeleton': 'bones'})
    m = body({f'leftIndex{j}': Q.axis((0, 0, -1), 1.2) for j in ('Proximal', 'Intermediate', 'Distal')})
    m.extra = {'covered': ('leftWrist', 'rightWrist')}
    m.live.update(leftFingers=1.0, rightFingers=0.0)
    o.send(m)
    r = ear.all()
    assert {p[0] for p in r['/VMT/Room/Unity']} == set(range(1, 9))
    assert '/VMT/Input/Trigger' not in r and '/VMT/Input/Joystick' not in r and '/VMT/Input/Button' not in r
    bones = {(p[0], p[1]) for p in r['/VMT/Skeleton/Unity']}
    assert bones == {(11, i) for i in range(31)}
    assert [p[0] for p in r['/VMT/Skeleton/Apply']] == [11]


def test_steamvr_config_validation():
    from streamavatar.config import ConfigError, DEFAULTS, merge
    ok = merge(DEFAULTS, {'outputs': {'steamvr': {'hands': 'fingers', 'skeleton': 'bones'}}})
    assert ok['outputs']['steamvr']['hands'] == 'fingers' and ok['outputs']['steamvr']['skeleton'] == 'bones'
    with pytest.raises(ConfigError):
        merge(DEFAULTS, {'outputs': {'steamvr': {'hands': 'invalid'}}})
    with pytest.raises(ConfigError):
        merge(DEFAULTS, {'outputs': {'steamvr': {'skeleton': 'invalid'}}})


def test_steamvr_settings_go_back(tmp_path):
    p = tmp_path / 'steamvr.vrsettings'
    before = {'steamvr': {'supersampleScale': 1.5}, 'other': {'a': 1}}
    p.write_text(json.dumps(before))
    headless_settings(str(p))
    headless_settings(str(p))  # twice must not lose the first copy
    d = json.loads(p.read_text())
    assert d['steamvr']['requireHmd'] is False and d['steamvr']['supersampleScale'] == 1.5 and d['TrackingOverrides']['/devices/vmt/VMT_9'] == '/user/head'
    headless_settings(str(p), False)
    assert json.loads(p.read_text()) == before
    with pytest.raises(ValueError):
        headless_settings(str(p), False)
