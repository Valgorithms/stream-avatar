"""Matching the mouth to an avatar, and lips from sound."""
import json
import os
import struct
import time

import numpy as np
import pytest
from test_app import free, make

from streamavatar import lipfix
from streamavatar.browser import find
from streamavatar.config import DEFAULTS
from streamavatar.lips import RATE, Ear, Lips
from streamavatar.metrics import Metrics
from streamavatar.motion import Motion
from streamavatar.server import ROOT


def shape(moves, mouth=None, eyes=0, opens=None, print_=None):
    return {'moves': moves, 'mouth': moves if mouth is None else mouth, 'eyes': eyes, 'opens': moves / 2 if opens is None else opens, 'print': print_ or str(moves)}


GOOD = {f'vrc.v_{k}': shape(.01 + i / 1000) for i, k in enumerate(('aa', 'ih', 'ou', 'e', 'oh'))}


def test_vrchat_names_are_found():
    g = lipfix.guess({**GOOD, 'Blink_L': shape(.005), 'Blink_R': shape(.005), 'smile': shape(.01)})
    assert g == {'aa': 'vrc.v_aa', 'ih': 'vrc.v_ih', 'ou': 'vrc.v_ou', 'ee': 'vrc.v_e', 'oh': 'vrc.v_oh', 'blinkLeft': 'Blink_L', 'blinkRight': 'Blink_R'}


def text(info, prof=None):
    return ' '.join(p['problem'] for p in lipfix.report(info, prof or {}))


def test_problems_are_named():
    same = {k: shape(.01, print_='x') for k in ('aa', 'ih', 'ou', 'ee', 'oh')}
    assert 'exactly the same' in text({'measured': same, 'shapes': {}})
    assert 'no mouth shapes and no jaw' in text({'measured': {}, 'shapes': {}})
    assert 'jaw bone' in text({'measured': {}, 'shapes': {}, 'jaw': True})
    ok = {k: shape(.01 + i / 1000) for i, k in enumerate(('aa', 'ih', 'ou', 'ee', 'oh', 'blink'))}
    assert text({'measured': ok, 'shapes': {}}) == ''
    assert 'opens the mouth wider' in text({'measured': {**ok, 'ou': shape(.01, opens=.02)}, 'shapes': {}})
    assert 'eyes more than the mouth' in text({'measured': {**ok, 'aa': shape(.01, mouth=.001, eyes=.01)}, 'shapes': {}})


def test_a_match_fixes_what_was_missing():
    info = {'measured': {}, 'shapes': {**GOOD, 'vrc.v_aa': shape(.002)}}
    p = lipfix.propose(info)
    assert p['map']['aa'] == 'vrc.v_aa' and p['gain']['aa'] > 1
    assert 'not connected' in text(info) and 'not connected' not in text(info, p)


def without_mouth(src, dst, rename=None):
    """The sample avatar as a bad export would leave it: the shapes are there, but nothing points to them.
    rename: new names for shape keys, and for the part called Face."""
    b = open(src, 'rb').read()
    n, = struct.unpack_from('<I', b, 12)
    j = json.loads(b[20:20 + n])
    if rename:
        for m in j['meshes']:
            m['extras']['targetNames'] = [rename.get(x.rsplit('_', 1)[-1] if '_MTH_' in x else x, x) for x in m['extras']['targetNames']]
        j['nodes'][1]['name'] = rename['Face']
    e = j['extensions']['VRMC_vrm']['expressions']['preset']
    for k in ('aa', 'ih', 'ou', 'ee', 'oh', 'blink', 'blinkLeft', 'blinkRight'):
        e.pop(k, None)
    t = json.dumps(j, separators=(',', ':')).encode()
    t += b' ' * (-len(t) % 4)
    rest = b[20 + n:]
    with open(dst, 'wb') as f:
        f.write(b[:8] + struct.pack('<I', 20 + len(t) + len(rest)) + struct.pack('<I4s', len(t), b'JSON') + t + rest)


@pytest.mark.skipif(not find(), reason='needs Edge or Chrome')
def test_a_real_avatar_with_a_broken_mouth(until, tmp_path):
    f = str(tmp_path / 'broken.vrm')
    without_mouth(os.path.join(ROOT, 'sample.vrm'), f)
    a = make(free(), free(), avatar=f).start()
    try:
        until(lambda: a.server.stage_info.get('ok'), 30)
        r = a.avatar_report()
        assert any('Mouth shapes not connected' in p['problem'] for p in r['lip_sync_problems']), r['lip_sync_problems']
        d = a.fix_lips()
        assert set(d['profile']['map']) >= {'aa', 'ih', 'ou', 'ee', 'oh'} and len(d['problems_now']) < d['problems_before']
        # Say "aa" and see that the picture around the mouth changes.
        a.change({'framing': 'face', 'idle': False})

        def shot():
            n = a.hub.n
            until(lambda: a.preview.get() and a.hub.n > n + 6, 20, .05)
            return np.frombuffer(a.hub.frame[4], np.uint8).reshape(180, 320, 4).astype(int)
        time.sleep(1)
        x = shot()
        a.performer.say('aaaaaaaaaaaaaaaaaaaaaaaaaaaaaa', 30, by='you')
        time.sleep(1.5)
        y = shot()
        assert (np.abs(x - y).max(2) > 25).sum() > 15
    finally:
        a.stop()


@pytest.mark.skipif(not find(), reason='needs Edge or Chrome')
def test_an_avatar_with_the_tracking_shapes(until, tmp_path):
    f = str(tmp_path / 'full.vrm')
    without_mouth(os.path.join(ROOT, 'sample.vrm'), f, {'A': 'jawOpen', 'U': 'mouthFunnel', 'O': 'mouthPucker', 'Surprised': 'vrc.v_aa', 'Face': 'J_Bip_C_Head'})
    a = make(free(), free(), avatar=f).start()
    try:
        until(lambda: a.server.stage_info.get('ok'), 30)
        assert 'J_Bip_C_Head' in a.server.stage_info['parts']  # shares its name with a bone, and still goes by it
        a.change({'framing': 'face', 'idle': False})

        def shot(pictures=6, **face):
            n, end = a.hub.n, time.monotonic() + 20
            while a.hub.n < n + pictures and time.monotonic() < end:  # keeps sending, as tracking does
                a.performer.pose_raw({'bones': {'head': [0, 0, 0, 1]}, 'live': {'head': 1, 'face': 1}, **{**face, 'expr': {'blinkLeft': 0, 'blinkRight': 0, **face.get('expr', {})}}}, 'you')
                a.preview.get()
                time.sleep(.03)
            return np.frombuffer(a.hub.frame[4], np.uint8).reshape(180, 320, 4).astype(int)[95:135, 140:180]  # around the mouth, clear of the hair
        differ = lambda x, y: int((np.abs(x - y).max(2) > 25).sum())

        def becomes(want, **face):
            """On a slow computer, pictures drawn earlier may still be on their way. The right one has to come, and to stay."""
            until(lambda: differ(want, shot(**face)) < 10, 15)
            assert differ(want, shot(**face)) < 10
        shot(20)  # everything settles
        shut = shot()
        wide = shot(arkit={'jawOpen': 1})
        assert differ(shut, wide) > 80
        becomes(shut)
        becomes(wide, arkit={'jawOpen': 1}, expr={'aa': 1})  # the vowel does not open it a second time
        until(lambda: differ(shut, shot(expr={'aa': 1})) > 60, 15)  # and works by itself, as for a say command
        shot(arkit={'jawOpen': 1})
        becomes(shut)  # nothing sent any more: the mouth must not stay open
        a.performer.run('hide J_Bip_C_Head', 'you')
        until(lambda: differ(shut, shot()) > 100, 10)
    finally:
        a.stop()


def tone(f0=120, formants=((700, 1), (1100, .6), (2600, .2)), s=1.0):
    t = np.arange(int(RATE * s)) / RATE
    return .3 * sum(sum(np.exp(-((f0 * k - f) / 120) ** 2) * w for f, w in formants) * np.sin(2 * np.pi * f0 * k * t) for k in range(1, 40)).astype(np.float32)


def test_silence_closes_the_mouth_and_sound_opens_it():
    e = Ear()
    t = time.monotonic()
    e.feed(np.random.default_rng(0).normal(0, 1e-4, RATE).astype(np.float32), t)
    assert max(e.shape.values()) < .05
    e.feed(tone(), t + 1)
    assert max(e.shape.values()) > .3


def test_camera_wins_when_it_sees_the_face_and_sound_when_it_does_not():
    li = Lips({**DEFAULTS['audio'], 'input': 'stream'}, Metrics())
    li.ear.feed(tone(), time.monotonic())
    for face, live, sound in ((120, 1.0, False), (20, 1.0, True), (0, 0.0, True)):
        for _ in range(80):
            m = Motion(time.monotonic())
            m.live, m.expr = {'face': live}, {'aa': 0.0}
            li.apply(m, face)
        assert (li.weight > .9) == sound


def test_teaching_needs_a_steady_loud_vowel():
    li = Lips({**DEFAULTS['audio'], 'input': 'off'}, Metrics())
    with pytest.raises(ValueError, match='microphone'):
        li.teach('aa')
    with pytest.raises(ValueError, match='vowels are'):
        li.teach('zz')
