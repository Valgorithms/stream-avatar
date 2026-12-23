"""The pretend hardware, and the whole app played through it. GitHub plays every scene in a job of its own; see .github/workflows/tests.yml."""
import json
import os
import time

import numpy as np
import pytest

from streamavatar import api, quat as Q, sim
from streamavatar.config import Config
from streamavatar.engine import App
from streamavatar.filters import Settle
from streamavatar.motion import GROUPS, Mixer, Motion, relaxed
from streamavatar.sim import headset, webcam
from streamavatar.sim.person import Filmed
from streamavatar.sim.room import Room
from streamavatar.sim.scenes import SCENES
from streamavatar.sim.score import NAMES, apart, ways


@pytest.fixture
def app(tmp_path, port):
    c = Config(str(tmp_path / 'settings.json'))
    c.change({'avatar': 'off', 'port': port, 'auto_setup': False, 'outputs': {'vrchat': {'on': True, 'host': '127.0.0.1', 'port': 29999}, 'raw': {'on': False}, 'spout': {'on': False}}}, save=True)
    a = App(c).start()
    yield a
    a.stop()
    assert sim.WORLD is None


# ---- the pretend person and room
def test_the_film_never_jumps():
    p = Filmed()
    end = (p.n - 1) / p.fps
    for t in np.concatenate([np.arange(-0.2, 0.2, 0.01), np.arange(end - 0.2, end + 0.2, 0.01), np.arange(2 * end - 0.2, 2 * end + 0.2, 0.01)]):
        a, b = p.at(t), p.at(t + 0.01)
        assert apart(ways(a.bones), ways(b.bones)).max() < 8 and np.linalg.norm(a.hips - b.hips) < 0.03


def test_the_headsets_space_and_back():
    r = Room()
    p, q = r.raw((0.3, 1.2, -0.4), Q.axis((0, 1, 0), 0.7))
    p, q = r.back(p, q)
    assert np.allclose(p, (0.3, 1.2, -0.4)) and Q.angle(Q.mul(Q.conj(q), Q.axis((0, 1, 0), 0.7))) < 1e-6


def test_the_webcam_shows_what_it_is_told():
    class World:
        person, camera, t0 = Filmed(), dict(webcam.GOOD), 0.0
    cam = webcam.Webcam(World)
    good = cam.look(3.3)
    assert good.shape == (480, 640, 3)
    World.camera = webcam.faults({'light': 0.2, 'width': 160, 'noise': 5})
    dark = cam.look(3.3)
    assert dark.shape == (120, 160, 3) and dark.mean() < 0.6 * good.mean()
    World.camera = webcam.faults({'hide': ['legs']})
    hidden = cam.look(3.3)
    y = int(cam.lens(World.person.at(3.3).joints['leftKnee'])[1])
    assert np.ptp(hidden[y].reshape(-1, 3), axis=0).max() == 0 and np.array_equal(hidden[:150], good[:150])
    World.camera = webcam.faults({'hide': ['person']})
    x, y = (int(v) for v in cam.lens(World.person.at(3.3).joints['chest']))
    assert np.abs(cam.look(3.3)[y, x].astype(int) - good[y, x]).max() > 40
    for bad in ({'light': 9}, {'colour': 1}, {'hide': ['tail']}, {'fps': True}, []):
        with pytest.raises(ValueError):
            webcam.faults(bad)


def test_every_scene_makes_sense():
    for name, s in SCENES.items():
        webcam.faults(s['camera'])
        assert all(r in headset.ROLES for r in s['devices'] or {}), name
        assert all(t < s['seconds'] for t, *_ in s['timeline']) and s['settle'] < s['seconds'] and s['expect'], name


# ---- what the simulations found
def test_a_snap_is_eased_and_ordinary_movement_is_not_touched():
    s, out = Settle(), []
    for i in range(60):
        m = Motion(i / 24)
        m.bones = {b: relaxed(b) for g in GROUPS.values() for b in g}
        m.bones['leftUpperArm'] = Q.axis((0, 0, 1), -1.2 + 0.4 * np.sin(i / 8))
        want = ways(m.bones)
        if i >= 30:  # the elbow bends the other way: only a turn about itself for the upper arm, a big one for the forearm
            m.bones['leftUpperArm'] = Q.mul(m.bones['leftUpperArm'], Q.axis((1, 0, 0), 2.5))
            m.bones['leftLowerArm'] = Q.axis((0, 1, 0), -1.0)
            want = ways(m.bones)
        got = ways(s(m).bones)
        out.append(got)
        if i < 30 or i > 48:
            assert apart(got, want).max() < 1.5, i
        if i >= 30:
            assert apart(got, want)[NAMES.index('left upper arm')] < 12
    assert max(apart(a, b).max() for a, b in zip(out, out[1:])) < 24


def test_a_late_picture_does_not_undo_the_easing():
    s, out, t = Settle(), [], 0.0
    for i in range(40):
        t += 0.12 if i == 21 else 1 / 30  # the picture right after the sudden change comes late
        a = np.radians(0 if i < 20 else 170) / 2
        m = Motion(t)
        m.bones = {'leftUpperArm': np.array([0, 0, np.sin(a), np.cos(a)])}
        q = s(m).bones['leftUpperArm']
        out.append(np.degrees(2 * np.arctan2(abs(q[2]), q[3])))
    assert max(np.diff(out)) < 40 and out[-1] > 165


def test_a_slow_camera_is_eased_at_the_avatars_own_rate():
    s, out = Settle(), []
    for i in range(120):  # 60 a second, and a camera picture every tenth of a second only
        if i % 6 == 0:
            a = np.radians(0 if i < 60 else 170) / 2
            m = Motion(i / 60)
            m.bones = {'leftUpperArm': np.array([0, 0, np.sin(a), np.cos(a)])}
            m = s(m, i / 60)
        else:
            m = s.more(i / 60) or m
        q = m.bones['leftUpperArm']
        out.append(np.degrees(2 * np.arctan2(abs(q[2]), q[3])))
    assert max(np.diff(out)) < 18 and out[84] > 160 and not s.busy and s.more(3.0) is None


def test_shaky_pictures_are_not_taken_for_speed():
    s, out, r = Settle(), [], np.random.default_rng(3)
    for i in range(400):  # an arm that seems to be somewhere else in every picture
        a = np.radians(r.uniform(-80, 80)) / 2
        m = Motion(i / 25)
        m.bones = {'leftUpperArm': np.array([0, 0, np.sin(a), np.cos(a)])}
        q = s(m).bones['leftUpperArm']
        out.append(np.degrees(2 * np.arctan2(q[2], q[3])))
    assert np.abs(np.diff(out)).max() < 60  # 150 degrees apart at times


def test_a_part_that_leaves_eases_away():
    mix, out = Mixer(), []
    for i in range(60):
        m = Motion(i / 30)
        m.bones = {b: relaxed(b) for g in GROUPS.values() for b in g}
        m.live = {g: 1.0 for g in GROUPS}
        m.bones['rightUpperArm'] = Q.axis((0, 0, 1), -1.0)
        if i >= 30:  # out of the picture: its bones are gone at once
            m.live.pop('rightArm')
            m.bones = {b: q for b, q in m.bones.items() if b not in GROUPS['rightArm']}
        out.append(ways(mix.mix([('camera', 10, m if i < 45 else None)], i / 30).bones))
    steps = [apart(a, b).max() for a, b in zip(out[20:], out[21:])]
    assert max(steps) < 18 and apart(out[-1], out[20]).max() > 30


# ---- the whole app
def test_settings_come_back_and_nothing_real_is_reached(app, until):
    real, file = app.cfg.data, open(app.cfg.path, encoding='utf-8').read()
    with pytest.raises(PermissionError):
        api.call(app, 'simulate', {'scene': 'webcam'}, 1)
    with pytest.raises(ValueError):
        api.call(app, 'simulate_event', {'what': 'unplug'}, 2)
    r = api.call(app, 'simulate', {'scene': 'vrchat', 'seconds': 0, 'devices': {'head': 'meta', 'leftHand': 'meta'}}, 2)
    assert r['running'] and r['now']['simulated'] and 'nothing about real hardware' in r['now']['note']
    o = app.cfg['outputs']
    assert o['vrchat']['port'] == app.simulation.chat.port and o['steamvr']['host'] == '127.0.0.1' and not app.cfg['link']['on']
    app.change({'tracking': {'smoothing': 1.4}}, 'you')  # lasts as long as the simulation
    with pytest.raises(ValueError, match='already'):
        api.call(app, 'simulate', {'scene': 'webcam'}, 2)
    until(lambda: app.simulation.score.n > 10, 20)
    until(lambda: len(app.hybrid.devices) == 2, 10)
    assert any('simulation is running' in f['problem'] for f in app.diagnose()['findings'])
    api.call(app, 'simulate_event', {'what': 'leave', 'who': 'leftHand'}, 2)
    api.call(app, 'simulate_event', {'what': 'join', 'who': 'hips'}, 2)
    api.call(app, 'simulate_event', {'what': 'battery', 'who': 'hips', 'value': '0.05'}, 2)
    api.call(app, 'simulate_event', {'what': 'camera', 'camera': {'light': 0.5}}, 2)
    until(lambda: any(d['battery_percent'] == 5 for d in app.hybrid.status()['devices']), 5)
    for bad in ({'what': 'slip', 'who': 'chest'}, {'what': 'slip', 'who': 'hips', 'value': 'far'}, {'what': 'laptop', 'value': 'sleep'}):
        with pytest.raises(ValueError):
            api.call(app, 'simulate_event', bad, 2)
    last = api.call(app, 'simulate_stop', {}, 2)['last']
    json.dumps(last, default=float)
    assert last['passed'] is None and not last['errors'] and last['devices_read'] == 3
    assert app.cfg.data is real and open(app.cfg.path, encoding='utf-8').read() == file and app.simulation is None and app.hybrid is None
    assert app.outputs['vrchat'].osc.to[1] == 29999 and api.call(app, 'simulation', {}, 0)['last'] == last
    with pytest.raises(ValueError):
        api.call(app, 'simulate_stop', {}, 2)


def test_a_pretend_camera_needs_a_simulation(app, until):
    app.change({'sources': [{'input': 'sim:front'}]}, 'you')
    until(lambda: 'only during a simulation' in app.sources[0].detail, 5)


@pytest.mark.parametrize('name', ['quest', 'vrchat'])
def test_scene(app, name):
    s = app.simulate(name)
    assert s.ended.wait(s.seconds + 30)
    assert s.report['passed'], [c for c in s.report['checks'] if not c['ok']]


def test_from_the_command_line(tmp_path):
    import subprocess
    import sys
    from streamavatar import models
    root = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
    out = tmp_path / 'r.json'
    env = {**os.environ, 'STREAMAVATAR_HOME': str(tmp_path), 'STREAMAVATAR_MODELS': os.path.join(models.root(), 'models')}
    t = time.monotonic()
    p = subprocess.run([sys.executable, '-m', 'streamavatar', 'simulate', 'no_camera', '--seconds', '11', '--json', str(out)], cwd=root, env=env, capture_output=True, text=True, timeout=90)
    assert p.returncode == 0, p.stdout + p.stderr
    assert 'no_camera' in p.stdout and time.monotonic() - t < 80 and json.loads(out.read_text())['no_camera']['result']['poses'] > 30
    assert not (tmp_path / 'settings.json').exists()
    p = subprocess.run([sys.executable, '-m', 'streamavatar', 'simulate', 'nowhere'], cwd=root, env=env, capture_output=True, text=True, timeout=60)
    assert p.returncode and 'There is no scene' in p.stderr
