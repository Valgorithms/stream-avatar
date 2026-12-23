"""Tracking against a video whose right answer is known. The limits here are a little above what was measured, so a change for the worse shows."""
import os
import time

import numpy as np
import pytest
from conftest import DATA
from test_app import free, make
from truth import run

from streamavatar import quat as Q
from streamavatar.infer import Still


def test_one_camera_accuracy(clip):
    r = run(clip, os.path.join(DATA, 'front.json'))
    assert r['seen_percent']['body'] == 100
    assert r['all_limbs'][0] < 9.5 and r['all_limbs'][1] < 25, r['all_limbs']
    assert r['ms']['bones'] < 12


def test_the_whole_app_on_a_video(until, clip):
    """Video in, movement out to VRChat, SteamVR and other programs at once, and no errors on the way."""
    a = make(free(), free(), avatar='off', sources=[{'input': clip}], outputs={'vmc': {'on': True, 'port': free()}, 'vrchat': {'on': True, 'port': free(), 'walk': True, 'face': True}, 'steamvr': {'on': True, 'port': free(), 'headless': True}},
             osc_in={'on': True, 'port': free()}).start()
    try:
        until(lambda: a.metrics.counts.get('poses', 0) > 60, 20)
        s = a.status()
        assert not [e for e in s['outputs'] if 'waiting' in str(e.get('state')) and e['output'] != 'Raw stream'], s['outputs']
        assert not [e for e in a.metrics.events if e['kind'] != 'info'], list(a.metrics.events)
        assert a.last.live['torso'] > .9 and a.last.joints
        assert s['parts']['legs'] > .5
    finally:
        a.stop()


def test_two_cameras_find_each_other(until, clip):
    """The same performer from the front and the side: one skeleton comes out, and losing a camera does not lose the person."""
    side = os.path.join(DATA, 'side.mp4')
    if not os.path.exists(side):
        pytest.skip('needs the side view')
    a = make(free(), free(), avatar='off', sources=[{'input': clip}, {'input': side}]).start()
    try:
        until(lambda: a.metrics.counts.get('poses', 0) > 100, 30)
        assert len(a.layers) == 1, a.layers.keys()
        one = [t for t in a.sources]
        one[0]._stop = True  # the front camera is unplugged
        n = a.metrics.counts['poses']
        until(lambda: a.metrics.counts['poses'] > n + 20 and a.last.live.get('torso', 0) > .5, 15)
        assert not [e for e in a.metrics.events if e['kind'] == 'error']
    finally:
        a.stop()


def test_a_still_body_stays_still():
    rng, still = np.random.default_rng(1), Still()
    s = lambda w, t: still(w, np.ones(33), t, 2.0)
    base = rng.normal(0, .3, (33, 3))
    out = np.array([s(base + rng.normal(0, .008, (33, 3)), i / 30) for i in range(120)])
    raw = np.abs(np.diff(base + rng.normal(0, .008, (60, 33, 3)), axis=0)).mean()
    assert np.abs(np.diff(out[60:], axis=0)).mean() < raw / 4
    moved = [s(base + (.2 * min(1, i / 10), 0, 0), 4 + i / 30) for i in range(20)]
    assert abs((moved[-1] - out[-1])[:, 0].mean() - .2) < .03  # a real movement comes through whole


def test_quaternions():
    rng = np.random.default_rng(0)
    for _ in range(50):
        a, b, v = Q.unit(rng.normal(size=4)), Q.unit(rng.normal(size=4)), rng.normal(size=3)
        assert np.allclose(Q.rot(Q.mul(a, b), v), Q.rot(a, Q.rot(b, v)))
        assert np.allclose(Q.to_matrix(a) @ v, Q.rot(a, v)) and np.allclose(np.cross(v, a[:3]), Q.cross(v, a[:3]))
        s, t = Q.twist(a, (0, 1, 0))
        assert np.allclose(np.abs(np.dot(Q.mul(s, t), a)), 1)
