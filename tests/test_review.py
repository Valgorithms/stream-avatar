"""Faults found by reading the code with bad intentions, each kept from coming back."""
import asyncio
import json
import os
import re
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

import pytest
from pythonosc.udp_client import SimpleUDPClient

from streamavatar.api import call
from streamavatar.config import DEFAULTS, Config, ConfigError, merge
from streamavatar.engine import App
from streamavatar.metrics import Metrics
from streamavatar.moves import Library
from streamavatar.performer import Performer
from streamavatar.sources import Source, opens_port, redact

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')


@pytest.fixture
def app(tmp_path, port):
    c = Config(str(tmp_path / 's.json'))
    c.change({'avatar': 'off', 'port': port, 'auto_setup': False, 'outputs': {'spout': {'on': False}, 'raw': {'on': False}}}, save=False)
    a = App(c)
    a.performer.lib = Library(str(tmp_path / 'moves'))
    a.start()
    yield a
    a.stop()


def as_program(app, op, **d):
    return call(app, op, d, 2, 'ai')


# ---- settings
def test_settings_survive_a_restart(tmp_path):
    p = str(tmp_path / 's.json')
    Config(p).change({'fps': 24, 'tracking': {'height': 1.82}, 'subtitles': {'block': ['my street']}})
    c = Config(p)
    assert not c.problem and c['fps'] == 24 and c['tracking']['height'] == 1.82 and c['subtitles']['block'] == ['my street']
    assert merge(DEFAULTS, json.loads(json.dumps(DEFAULTS))) == DEFAULTS  # every default passes its own check


def test_a_damaged_file_loses_only_what_is_damaged(tmp_path):
    p = tmp_path / 's.json'
    p.write_text(json.dumps({'fps': 24, 'zoom': 'near', 'old_setting': 1}), encoding='utf-8-sig')
    c = Config(str(p))
    assert c['fps'] == 24 and c['zoom'] == 1.0 and 'zoom' in c.problem
    c.change({'yaw': 5})
    assert json.loads((tmp_path / 's.json.bad').read_text(encoding='utf-8-sig'))['zoom'] == 'near'
    p.write_text('{ not json')
    assert Config(str(p)).problem and (tmp_path / 's.json.bad').read_text() == '{ not json'


@pytest.mark.parametrize('x', ['rstp://camera/1', {'input': '0', 'delay_ms': 'late'}, {'input': '0', 'tilt': [1]}, {'input': '0', 'name': 5}, {'input': '0', 'fov': 'wide'}])
def test_bad_sources_are_refused_before_they_are_saved(tmp_path, x):
    c = Config(str(tmp_path / 's.json'))
    with pytest.raises(ConfigError):
        c.change({'sources': [x]})
    assert not os.path.exists(c.path)


# ---- who may do what
def test_the_page_holds_no_key(app):
    for path in ('/', '/stage', '/control.js', '/subtitles'):
        t = urllib.request.urlopen(app.server.address + path).read().decode()
        assert app.server.token not in t and not any(k in t for k in app.keys.keys.values())
    assert app.server.page.endswith('#' + app.server.token)


def test_programs_cannot_open_the_door_to_others(app):
    for x in ('listen:tcp:5601', 'udp://0.0.0.0:5600', 'tcp://0.0.0.0:5601?listen=1', 'srt://:9000?mode=listener', 'rtp://0.0.0.0:5004'):
        assert opens_port(x), x
        with pytest.raises(ValueError, match='Only the person'):
            as_program(app, 'change_settings', changes={'sources': [{'input': x}]})
        with pytest.raises(ValueError, match='Only the person'):
            as_program(app, 'change_settings', changes={'audio': {'input': x}})
    assert not any(opens_port(x) for x in ('0', 'rtsp://camera/1', 'https://youtube.com/watch?v=abc', 'C:/video.mp4', 'srt://host:9000'))


def test_programs_cannot_replace_your_moves(app):
    lib = app.performer.lib
    lib.save_script('Mine', 'gesture wave')
    with pytest.raises(ValueError, match='exists'):
        as_program(app, 'save_script', name='mine', script='gesture nod')
    with pytest.raises(ValueError, match='exists'):
        as_program(app, 'record', name='Mine')
    assert as_program(app, 'save_script', name='other', script='gesture nod')['steps'] == 1
    call(app, 'record', {'name': 'dance'}, 2, 'you')
    with pytest.raises(ValueError, match='person'):
        as_program(app, 'record_stop')
    call(app, 'record_stop', {}, 2, 'you')
    app.performer.halt()
    with pytest.raises(ValueError, match='stopped'):
        as_program(app, 'save_script', name='third', script='gesture nod')


def test_subtitles_stay_off_once_you_say_so(tmp_path):
    p = Performer(Library(str(tmp_path)))
    got = []
    p.on_subtitles = got.append
    with pytest.raises(ValueError, match='Only you'):
        p.run('subtitles on', 'ai')
    p.run('subtitles off', 'ai')
    p.run('subtitles on', 'you')
    p.lib.save_script('sly', '0 subtitles on\n0 strength 0')
    for by in ('chat', 'you'):
        p.run('play sly', by)
        p.motion(time.monotonic())
        assert got == ['off', 'on']
        if by == 'chat':
            assert p.strength == 1.0


def test_raw_poses_leave_your_moves_alone(tmp_path):
    p = Performer(Library(str(tmp_path)))
    p.run('pose t_pose for 5 ease 0', 'you')
    time.sleep(0.02)
    a = p.motion(time.monotonic()).bones['leftUpperArm']
    p.pose_raw({'bones': {'leftUpperArm': [1, 0, 0, 0], 'head': [0, 1, 0, 0]}}, 'ai')
    m = p.motion(time.monotonic())
    assert abs(float(a @ m.bones['leftUpperArm'])) > 0.999 and abs(m.bones['head'][1]) > 0.99
    p.pose_raw({'bones': {'leftUpperArm': [1, 0, 0, 0]}}, 'you')
    assert abs(p.motion(time.monotonic()).bones['leftUpperArm'][0]) > 0.99


def test_a_raw_pose_works_by_itself(tmp_path):
    p = Performer(Library(str(tmp_path)))
    p.pose_raw({'bones': {'head': [0, 1, 0, 0]}, 'arkit': {'jawOpen': .7}}, 'ai')
    m = p.motion(time.monotonic())
    assert m.bones['head'][1] > .99 and m.arkit == {'jawOpen': .7} and m.live['head'] == m.live['face'] == 1


def test_nothing_lasts_for_ever(app):
    app.cfg.change({'control': {'on': True}}, save=False)
    with pytest.raises(ValueError, match='ordinary number'):
        as_program(app, 'say', text='hi', seconds=float('inf'))
    assert as_program(app, 'say', text='hi', seconds=1e9)['seconds'] <= 3600.1
    json.loads(json.dumps(app.status(), default=float, allow_nan=False))


# ---- nothing leaks
def test_passwords_stay_hidden(tmp_path, port):
    for x in ('rtsp://me:secret@cam/1', 'rtsp://me:se@cret@cam/1', 'http://cam/video?user=me&pwd=secret'):
        assert 'cret' not in redact(x), x
    c = Config(str(tmp_path / 's.json'))
    c.change({'avatar': 'off', 'port': port, 'auto_setup': False, 'audio': {'input': 'rtsp://me:secret@127.0.0.1:9/a'}, 'subtitles': {'input': 'http://127.0.0.1:9/a?pwd=secret'}, 'outputs': {'spout': {'on': False}, 'raw': {'on': False}}}, save=False)
    a = App(c).start()
    try:
        time.sleep(1)
        with open(a.save_report()['file']) as f:
            seen = json.dumps(a.status(), default=float) + json.dumps(a.safe_settings()) + str(list(a.metrics.events)) + f.read()
        assert 'secret' not in seen
    finally:
        a.stop()


class Stub:
    """An app with a screen, captions and chat that only remember."""

    def __init__(self):
        from streamavatar.plugins import Bus
        self.metrics, self.cfg, self.chat, self.sent = Metrics(), DEFAULTS, None, []
        self.bus, self.server = Bus(self.metrics), self
        self.to_viewers = self.sent.append


def test_commanded_words_stay_on_your_screen(until):
    from streamavatar.plugins.subtitles import Subtitles
    a = Stub()
    s = Subtitles(a, DEFAULTS['subtitles']).start()
    out = []
    s.obs = s.chat = type('Out', (), {'add': lambda self, t: out.append(t), 'clear': lambda self: None, 'stop': lambda self: None})()
    a.bus.emit('say', 'not my words')
    s.line('my words', 0)
    until(lambda: s.n == 2)
    s.stop()
    assert out == ['my words'] * 2 and [d['text'] for d in a.sent if d['type'] == 'line'] == ['not my words', 'my words']


def test_hidden_captions_are_never_sent(until):
    from aiohttp import web

    from streamavatar.plugins.obs import Captions
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    got, c = [], None

    async def ws(req):
        w = web.WebSocketResponse(protocols=('obswebsocket.json',))
        await w.prepare(req)
        await w.send_json({'op': 0, 'd': {}})
        await w.receive()
        await w.send_json({'op': 2, 'd': {}})
        async for m in w:
            got.append(json.loads(m.data)['d']['requestData']['captionText'])
            await w.send_json({'op': 7, 'd': {'requestStatus': {'result': True}}})
        return w

    def serve(loop):
        asyncio.set_event_loop(loop)
        a = web.Application()
        a.router.add_get('/', ws)
        r = web.AppRunner(a)
        loop.run_until_complete(r.setup())
        s.listen()
        loop.run_until_complete(web.SockSite(r, s).start())
        loop.run_forever()
    c = Captions({'host': '127.0.0.1', 'port': s.getsockname()[1], 'password': ''}, Metrics())
    until(lambda: 'not answering' in c.state)
    for i in range(5):
        c.add(f'hidden {i}')
    time.sleep(0.1)
    c.clear()
    c.add('shown')
    loop = asyncio.new_event_loop()
    threading.Thread(target=serve, args=(loop,), daemon=True).start()
    try:
        until(lambda: got, 15)
        time.sleep(0.3)
        assert got == ['shown']
    finally:
        c.stop()
        loop.call_soon_threadsafe(loop.stop)


# ---- keeps going
def test_a_strange_osc_message_does_not_freeze_the_avatar(app, port, until):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(('127.0.0.1', 0))
    p = s.getsockname()[1]
    s.close()
    app.change({'osc_in': {'on': True, 'port': p}})
    c = SimpleUDPClient('127.0.0.1', p)
    c.send_message('/VMC/Ext/Bone/Pos', ['LeftHand', 0., 0., 0., 0., 0., 0., 0.])
    until(lambda: app.osc.messages)
    app.lips.apply, was = lambda *a: 1 / 0, app.lips.apply  # any other fault in the middle of it
    time.sleep(0.2)
    app.lips.apply = was
    a = app.last
    until(lambda: app.last is not a, 2)
    assert any('skipped' in e['text'] for e in app.metrics.events)


def test_a_waiting_input_lets_go_of_its_port(until):
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    p = s.getsockname()[1]
    s.close()
    for _ in range(3):
        x = Source(f'listen:tcp:{p}').start()
        until(lambda: x.state == 'waiting')
        time.sleep(0.3)
        t = time.monotonic()
        x.stop()
        assert time.monotonic() - t < 2 and not x._thread.is_alive()


def test_strangers_on_the_network_cannot_pile_up(port, until):
    import struct

    from streamavatar.link import LinkServer
    m = type('M', (), {'metrics': Metrics()})()
    ls = LinkServer(m, port, 'ABCD-EFGH-JKMN', '127.0.0.1')
    try:
        ss = [socket.create_connection(('127.0.0.1', port)) for _ in range(30)]
        for s in ss:
            try:
                s.sendall(b'SAV1' + b'x' * 16 + struct.pack('<I', 20 << 20))
            except OSError:
                pass
        time.sleep(0.5)
        assert len(ls.joining) <= 4
        until(lambda: not ls.joining, 15)  # each announced far too much, so each was thrown out
        assert len(ls.fails['127.0.0.1']) <= 5
        for s in ss:
            s.close()
    finally:
        ls.stop()


def test_starting_twice_says_so(app, tmp_path):
    p = subprocess.run([sys.executable, '-m', 'streamavatar', '--headless', '--avatar', 'off', '--config', str(tmp_path / 't.json'), '--set', json.dumps({'port': app.cfg['port']})], cwd=ROOT, capture_output=True, text=True, timeout=40)
    assert p.returncode == 1 and 'already running' in p.stderr and 'Traceback' not in p.stderr


@pytest.mark.skipif(sys.platform == 'win32', reason='signals differ; close the window by hand')
def test_ending_the_program_cleans_up(tmp_path, port, until):
    p = subprocess.Popen([sys.executable, '-u', '-m', 'streamavatar', '--headless', '--avatar', 'off', '--config', str(tmp_path / 's.json'), '--set', json.dumps({'port': port, 'outputs': {'spout': {'on': False}, 'raw': {'on': False}}})], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    assert re.search(r'Control page: http://127.0.0.1:\d+/#\S{20,}', p.stdout.readline())
    p.send_signal(signal.SIGTERM)
    assert p.wait(15) == 0 and 'Traceback' not in p.stdout.read()
