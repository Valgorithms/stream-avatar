"""Scripts, saved poses, recordings, and who wins when several people press buttons."""
import asyncio
import json
import time

import numpy as np
import pytest
from test_app import app, call  # noqa: F401

from streamavatar import quat as Q
from streamavatar.hotkeys import Hotkeys, read
from streamavatar.metrics import Metrics
from streamavatar.motion import Motion, relaxed
from streamavatar.moves import HELP, Library, MoveError, Script, parse
from streamavatar.performer import Performer


@pytest.fixture
def p(tmp_path):
    return Performer(Library(str(tmp_path)))


def off(a, b):
    return float(np.degrees(Q.angle(Q.mul(Q.conj(a), b))))


def test_every_documented_command_is_understood():
    for k, line in HELP.items():
        assert parse(line)['do'] == k


@pytest.mark.parametrize('bad,why', [('jump', 'no command'), ('look 900', 'between'), ('look a', 'number'), ('say "x', 'quotation'), ('turn tail 1 2 3', 'no bone'), ('sound ../../secret.wav', 'moves folder'),
                                     ('sound C:\\x.wav', 'moves folder'), ('play ../x', 'name'), ('emotion', 'written like'), ('param a/../b 1', 'parameter'), ('pose x for nan', 'between'), ('', 'no command')])
def test_mistakes_get_a_plain_reason(bad, why):
    with pytest.raises(MoveError, match=why):
        parse(bad)


def test_script_times():
    s = Script('# hi\nloop 2\nend hold\n0 gesture wave\n+0.5 look 10\nemotion happy\n3 wait')
    assert [t for t, _ in s.steps] == [0, .5, .5] and s.loop == 2 and s.end == 'hold' and s.length == 3
    with pytest.raises(MoveError, match='Line 2'):
        Script('1 stop\n0.5 stop')
    with pytest.raises(MoveError, match='at most'):
        Script('stop\n' * 5000)


def test_script_plays_in_order_and_lets_go(p):
    p.lib.save_script('hi', '0 look 20 for 0.1\n0.15 pose t_pose for 2\n0.4 emotion happy for 1\n0.5 wait')
    p.lib.save_script('short', '0 look 20 for 5\n0.2 wait')
    p.run('play hi', 'you')
    seen, t = [], time.monotonic()
    while time.monotonic() - t < .7:
        p.motion(time.monotonic())
        for k in p.moves:
            if k not in seen:
                seen.append(k)
        time.sleep(.01)
    assert seen == ['play', 'look', 'pose', 'emotion']
    assert not [x for x in p.log if 'problem' in x]
    p.clear()
    p.lib.save_script('a', 'play b')
    p.lib.save_script('b', 'play a')
    p.run('play a')
    for _ in range(50):
        p.motion(time.monotonic())
    assert any('circle' in x.get('problem', '') for x in p.log)  # scripts that play each other end


def test_pose_can_be_saved_and_held(p):
    m = Motion()
    m.bones = {'leftUpperArm': Q.axis((0, 0, 1), .3), 'head': Q.axis((0, 1, 0), .2)}
    m.expr = {'happy': .9, 'blinkLeft': 1.0}
    assert p.lib.save_pose('mine', m, ['leftArm', 'face'])['bones'] == 1
    p.run('pose mine for 5 ease 0', 'you')
    g = p.motion(time.monotonic() + .1)
    assert off(g.bones['leftUpperArm'], m.bones['leftUpperArm']) < .1 and g.expr['happy'] == .9 and 'head' not in g.bones
    p.strength = 0
    assert off(p.motion(time.monotonic() + .1).bones['leftUpperArm'], relaxed('leftUpperArm')) < .1
    p.strength = .5
    assert 5 < off(p.motion(time.monotonic() + .1).bones['leftUpperArm'], relaxed('leftUpperArm')) < off(m.bones['leftUpperArm'], relaxed('leftUpperArm')) - 5


def test_recording_plays_back_the_same(p):
    p.record('dance')
    for i in range(60):
        m = Motion()
        m.bones, m.live, m.root = {'head': Q.axis((0, 1, 0), i / 60)}, {'head': 1.0}, np.array([0, i / 100, 0])
        p.recorder.add(m, i / 30)
    assert p.record_stop()['pictures'] == 60
    p.run('play dance', 'you')
    t = p.moves['play']['t']
    for at in (.3, 1.05, 1.7):
        g = p.motion(t + at)
        assert off(g.bones['head'], Q.axis((0, 1, 0), at / 2)) < .3 and g.root[1] == pytest.approx(at * .3, abs=.01)
    assert p.motion(t + 2.5) is None
    with pytest.raises(ValueError):
        p.record_stop()


def test_who_wins(p):
    p.run('pose t_pose for 60', 'you')
    for who in ('ai', 'chat'):
        with pytest.raises(ValueError, match='more important'):
            p.run('pose arms_up', who)
        p.run('stop', who)
        assert 'pose' in p.moves  # nobody else can stop what you started
    p.run('look 20 for 60', 'chat')
    p.run('look -20 for 60', 'ai')
    assert p.moves['look']['yaw'] == -20
    p.halt()
    with pytest.raises(ValueError, match='stopped'):
        p.run('gesture wave', 'ai')
    p.run('gesture wave', 'you')  # your own buttons keep working


def test_toggle_and_hold(p):
    p.run('pose t_pose', 'you', 'toggle')
    assert p.moves['pose']['seconds'] == 3600
    p.run('pose t_pose', 'you', 'toggle')
    assert 'pose' not in p.moves
    p.run('hand left fist', 'you', 'hold')
    p.release('hand left fist', 'you')
    assert not p.moves


def test_hotkeys():
    assert read('Ctrl + Alt + 1') == (3, 0x31) and read('f13') == (0, 0x7C)
    for bad in ('a', 'ctrl', 'ctrl+a+b', 'ctrl+ö'):
        with pytest.raises(ValueError):
            read(bad)
    got = []
    h = Hotkeys({'f13': 'toggle pose t_pose', 'f14': 'stop'}, lambda *a: got.append(a), Metrics())
    h.press('f13')
    h.press('f14')
    assert got == [('pose t_pose', 'toggle'), ('stop', 'once')]


def test_buttons_over_the_network(app):  # noqa: F811
    """What the Stream Deck plugin and simple web buttons use."""
    import aiohttp
    app.change({'control': {'on': False}})
    app.action({'do': 'allow_control'})
    base, key = app.server.address, app.keys.keys['deck']

    async def go():
        out = []
        async with aiohttp.ClientSession() as s:
            for k, code in ((key, 200), ('nope', 403), (app.keys.keys['read'], 403)):
                async with s.get(f'{base}/deck/do', params={'key': k, 'command': 'gesture wave'}) as r:
                    assert r.status == code, await r.text()
            async with s.get(f'{base}/deck/do', params={'key': key, 'command': 'fly'}) as r:
                assert r.status == 400 and 'no command' in (await r.json())['error']
            async with s.ws_connect(f'{base}/ws/deck?key=bad') as w:
                assert (await w.receive()).type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED)
            async with s.ws_connect(f'{base}/ws/deck?key={key}', headers={'Origin': 'null'}) as w:
                await w.send_json({'id': 1, 'command': 'pose t_pose', 'mode': 'toggle'})
                t = time.monotonic()
                while time.monotonic() - t < 2:
                    out.append(json.loads((await w.receive(timeout=2)).data))
                    if out[-1].get('playing') and 'pose t_pose' in out[-1]['playing']:
                        break
                await w.send_json({'id': 2, 'ask': 'moves'})
                while out[-1].get('id') != 2:
                    out.append(json.loads((await w.receive(timeout=2)).data))
                await w.send_json({'id': 3, 'command': 'fly'})
                while out[-1].get('id') != 3:
                    out.append(json.loads((await w.receive(timeout=2)).data))
        return out
    out = asyncio.run(go())
    assert {'type': 'answer', 'id': 1, 'ok': True} in out and out[-1]['ok'] is False
    assert any('wave' in (x.get('moves') or {}).get('gestures', []) for x in out)
    app.performer.clear()
    assert call(app, 'do', {'command': 'gesture wave'}, 'deck')[0] == 200  # your button works with programs shut out
    assert call(app, 'do', {'command': 'gesture wave'}, 'control')[0] == 400
