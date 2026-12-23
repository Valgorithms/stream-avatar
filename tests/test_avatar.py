"""Reading a Unity project, changing textures, and keeping personas apart."""
import os
import subprocess
import sys
import time

import numpy as np
import pytest
from test_app import free, make

from streamavatar import unitycheck
from streamavatar.browser import find
from streamavatar.models import home

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')


def project(d):
    def w(p, t, guid=None):
        p = d / p
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(t, encoding='utf-8')
        if guid:
            (p.parent / (p.name + '.meta')).write_text(f'fileFormatVersion: 2\nguid: {guid}\n')
    y = '%YAML 1.1\n%TAG !u! tag:unity3d.com,2011:\n'
    w('Packages/jp.lilxyzw.liltoon/Shader/lts.shader', 'Shader "lilToon"\n{}', 'aaaa1')
    w('Assets/Shaders/Weird.shader', 'Shader "My/Weird"\n{}', 'aaaa2')
    w('Packages/nadena.dev.modular-avatar/Runtime/MergeArmature.cs', 'class X {}', 'aaaa3')
    w('Assets/Skin.mat', y + '--- !u!21 &1\nMaterial:\n  m_Shader: {fileID: 4800000, guid: aaaa1, type: 3}\n')
    w('Assets/Eyes.mat', y + '--- !u!21 &1\nMaterial:\n  m_Shader: {fileID: 4800000, guid: aaaa2, type: 3}\n')
    w('Assets/FX/Night skin.anim', y + '--- !u!74 &1\nAnimationClip:\n  m_PPtrCurves:\n  - attribute: m_Materials.Array.data[0]\n')
    w('Assets/FX/Kimono off.anim', y + '--- !u!74 &1\nAnimationClip:\n  - attribute: m_IsActive\n')
    b = lambda n, body: f'--- !u!114 &{n}\nMonoBehaviour:\n  m_Script: {{fileID: 1, guid: ffff, type: 3}}\n{body}'
    w('Assets/Me.unity', y + b(1, '  lipSync: 3\n  baseAnimationLayers:\n  - x: 1\n') + b(2, '  integrationType: 0\n  pull: 0.2\n  allowGrabbing: 1\n  colliders:\n  - {fileID: 5}\n') + b(3, '  integrationType: 0\n  pull: 0.2\n  allowGrabbing: 1\n  colliders: []\n')
      + b(5, '  shapeType: 1\n  insideBounds: 0\n  bonesAsSpheres: 0\n') + '--- !u!114 &6\nMonoBehaviour:\n  m_Script: {fileID: 1, guid: aaaa3, type: 3}\n' + '--- !u!198 &7\nParticleSystem:\n  x: 1\n--- !u!137 &8\nSkinnedMeshRenderer:\n  x: 1\n')
    (d / 'Assets' / 'Old.unity').write_bytes(b'\x00\x01binary')


def test_project_checker(tmp_path):
    project(tmp_path)
    before = {p: (p.stat().st_mtime_ns, p.stat().st_size) for p in tmp_path.rglob('*')}
    r = unitycheck.scan(str(tmp_path))
    assert r['parts']['PhysBone'] == 2 and r['parts']['PhysBone with colliders'] == 1 and r['parts']['PhysBone collider'] == 1 and r['unreadable'] == 1
    t = {a: ' '.join(x for lv, x in unitycheck.report(r) if lv == a) for a in ('ok', 'look', 'no')}
    assert 'Me.unity' in t['ok'] and 'My/Weird (Eyes)' in t['no'] and 'Night skin' in t['no'] and '1 particle systems' in t['no'] and 'Kimono off' in t['look'] and 'MergeArmature' in t['look'] and 'lilToon' in t['look']
    assert before == {p: (p.stat().st_mtime_ns, p.stat().st_size) for p in tmp_path.rglob('*')}, 'the checker must change nothing'
    with pytest.raises(ValueError):
        unitycheck.scan(str(tmp_path / 'Assets'))


def test_personas_share_nothing_but_models(tmp_path):
    code = 'import sys; sys.argv = ["x", "--persona", sys.argv[1], "docs"]\nimport streamavatar.__main__ as m\nm.COMMANDS["docs"] = lambda a: None\nm.main()\nfrom streamavatar.models import home, root\nfrom streamavatar.api import Keys\nfrom streamavatar.moves import Library\nfrom streamavatar.chat.twitch import STORE\nprint(home(), root(), Keys().keys["deck"], Library().dir, STORE, sep="|")'
    run = lambda n: subprocess.run([sys.executable, '-c', code, n], cwd=ROOT, env={**os.environ, 'STREAMAVATAR_HOME': str(tmp_path)}, capture_output=True, text=True)
    a, b = run('Mika').stdout.strip().split('|'), run('me').stdout.strip().split('|')
    assert a[1] == b[1] and all(x != y for x, y in zip(a[:1] + a[2:], b[:1] + b[2:]))
    assert run('../x').returncode != 0


@pytest.mark.skipif(not find(), reason='needs Edge or Chrome')
def test_a_skin_changes_the_picture_and_goes_back(until):
    import cv2
    a = make(free(), free()).start()
    try:
        until(lambda: a.server.stage_info.get('ok'), 30)
        assert a.server.stage_info['triangles'] > 5000
        a.change({'framing': 'half', 'idle': False})
        d = os.path.join(home(), 'skins', 'red')
        os.makedirs(d, exist_ok=True)
        for m in a.server.stage_info['materials']:
            cv2.imwrite(os.path.join(d, m + '.png'), np.full((64, 64, 3), (0, 0, 255), np.uint8))

        def reds():
            n = a.hub.n
            until(lambda: a.preview.get() and a.hub.n > n + 3, 20, .05)
            p = np.frombuffer(a.hub.frame[4], np.uint8).reshape(180, 320, 4).astype(int)
            return ((p[:, :, 3] > 200) & (p[:, :, 2] > p[:, :, 1] + 60) & (p[:, :, 2] > p[:, :, 0] + 60)).sum() / max(1, (p[:, :, 3] > 200).sum())
        before = reds()
        a.performer.run('skin red', 'you')
        until(lambda: reds() > .8, 20)
        a.performer.run('skin off', 'you')
        until(lambda: abs(reds() - before) < .05, 20)
        with pytest.raises(ValueError, match='no skin'):
            a.performer.run('skin blue', 'you')
        time.sleep(0)
    finally:
        a.stop()
