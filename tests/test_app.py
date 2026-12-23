"""The whole app: one drawing for every output, no window, the API's permissions, and AI control."""
import asyncio
import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

import numpy as np
import pytest

from streamavatar import frames
from streamavatar.api import LEVELS, OPS, markdown
from streamavatar.browser import find
from streamavatar.config import Config
from streamavatar.engine import App

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')


def make(port, raw, **k):
    c = Config(os.path.join(os.environ['STREAMAVATAR_HOME'], f'test-{port}.json'))
    c.change({'port': port, 'window': False, 'width': 320, 'height': 180, 'fps': 30, 'outputs': {'raw': {'port': raw}}, **k}, save=False)
    return App(c, software=True)


def free():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


@pytest.fixture(scope='module')
def app():
    a = make(free(), free(), avatar='off').start()
    yield a
    a.stop()


def call(app, name, d=None, key='settings', wait=True, **h):
    if wait:
        app.server.limits.clear()  # tests ask faster than the limit allows
    r = urllib.request.Request(f'{app.server.address}/api/v1/{name}', json.dumps(d or {}).encode(), {'X-Key': app.keys.keys.get(key, key), 'Content-Type': 'application/json', **h})
    try:
        with urllib.request.urlopen(r, timeout=10) as a:
            return a.status, json.loads(a.read())
    except urllib.error.HTTPError as e:
        b = e.read()
        return e.code, json.loads(b) if b[:1] == b'{' else b.decode()


def test_every_call_works_with_its_own_example(app):
    app.change({'control': {'on': True}})
    skip = {'teach_vowel', 'fix_lips'}  # need a microphone or a drawn avatar
    for n, o in OPS.items():
        if n in skip:
            continue
        code, d = call(app, n, o['example'], o['level'])
        assert code == 200 and d['ok'], (n, d)
        time.sleep(.06)


def test_levels_and_strangers(app):
    assert call(app, 'gesture', {'name': 'wave'}, 'read')[0] == 403
    assert call(app, 'change_settings', {'changes': {}}, 'control')[0] == 403
    assert call(app, 'status', {}, 'wrong')[0] == 403 and call(app, 'status', {}, '')[0] == 403
    assert call(app, 'status', Origin='https://evil.example')[0] == 403  # another web page in your browser
    assert call(app, 'status', Host='evil.example')[0] == 403  # a web address pointed at this computer
    r = urllib.request.Request(f'{app.server.address}/api/config')
    with pytest.raises(urllib.error.HTTPError):
        urllib.request.urlopen(r)


def test_a_program_cannot_give_itself_more_power(app):
    app.change({'control': {'on': False}})
    assert call(app, 'gesture', {'name': 'wave'}, 'control')[0] == 400
    for c in ({'control': {'on': True}}, {'link': {'on': True}}):
        code, d = call(app, 'change_settings', {'changes': c})
        assert code == 400 and 'Only the person' in d['error']
    assert call(app, 'undo_settings')[0] == 400  # the last change was the person's
    assert app.cfg['control']['on'] is False


def test_the_persons_stop_wins(app):
    app.change({'control': {'on': True}})
    assert call(app, 'pose', {'name': 'arms_up', 'seconds': 60}, 'control')[0] == 200
    app.action({'do': 'stop_control'})
    assert app.performer.motion(time.monotonic()) is None
    code, d = call(app, 'gesture', {'name': 'wave'}, 'settings')
    assert code == 400 and 'Only they' in d['error']
    app.action({'do': 'allow_control'})


def test_settings_are_checked_and_undone(app):
    for bad in ({'nope': 1}, {'fps': 9999}, {'tracking': {'model': 'huge'}}, {'tracking': 3}, {'fps': 'x'}):
        assert call(app, 'change_settings', {'changes': bad})[0] == 400
    was = app.cfg['zoom']
    assert call(app, 'change_settings', {'changes': {'zoom': 2.0}})[1]['settings']['zoom'] == 2.0
    call(app, 'undo_settings')
    assert app.cfg['zoom'] == was


def test_a_new_pairing_code_shows_at_once(app):
    d = app.change({'link': {'on': True, 'port': free()}})
    try:
        assert len(d['config']['link']['code']) > 8 and d['config'] == app.cfg.data
    finally:
        app.change({'link': {'on': False, 'code': ''}})


def test_the_guide_needs_no_key(app):
    with urllib.request.urlopen(app.server.address + '/guide', timeout=10) as r:
        assert b'Start here' in r.read() and r.headers['Content-Type'].startswith('text/html')
    with pytest.raises(urllib.error.HTTPError):
        urllib.request.urlopen(app.server.address + '/guide/..%2FREADME', timeout=10)


def test_a_closed_avatar_window_opens_again(app):
    from types import SimpleNamespace as N
    a, n = app, []
    before = a.renderer, a._draw, a.cfg
    try:
        a.cfg = {'avatar': ''}
        a.renderer, a._draw = N(running=False, stop=lambda: None), lambda: n.append(1)
        for t in (1000, 1001, 1002, 1003, 1004):  # a program that can't stay open isn't started for ever
            a._reopen(t)
        assert len(n) == 3
        a._reopen(1200)
        a.renderer = N(running=True, stop=lambda: None)
        a._reopen(1201)
        assert len(n) == 4
    finally:
        a.renderer, a._draw, a.cfg = before
        a.reopened = []


def test_too_many_calls(app):
    assert 429 in [call(app, 'control_status', wait=False)[0] for _ in range(40)]


def test_nothing_private_gets_out(app):
    app.change({'sources': [], 'link': {'code': 'ABCD-EFGH-JKLM'}})
    app.cfg.data['sources'] = [{'input': 'rtsp://me:hunter2@10.1.2.3/live', 'name': 'x', 'rotate': 0, 'fov': 60.0, 'tilt': None, 'delay_ms': 0, 'loop': True}]
    try:
        t = json.dumps([call(app, n)[1] for n in ('settings', 'status', 'events', 'diagnose')])
        f = call(app, 'save_report')[1]['file']
        r = open(f).read()
    finally:
        app.cfg.data['sources'] = []
    for word in ('hunter2', 'ABCD-EFGH-JKLM', *app.keys.keys.values()):
        assert word not in t and word not in r
    assert '10.1.2.3' not in r and os.path.expanduser('~') not in r


def test_api_docs_match_the_table():
    with open(os.path.join(ROOT, 'docs', 'API.md'), encoding='utf-8') as f:
        assert f.read() == markdown() + '\n', 'run: python -m streamavatar docs'


def test_mcp_with_the_official_client(app):
    pytest.importorskip('mcp', reason='needs the official mcp package')
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    app.change({'control': {'on': True}})

    bad = lambda r: getattr(r, 'isError', None) if hasattr(r, 'isError') else r.is_error

    async def go(level):
        p = StdioServerParameters(command=sys.executable, args=['-m', 'streamavatar', 'mcp', '--level', level, '--port', str(app.server.port)], cwd=ROOT, env=dict(os.environ))
        async with stdio_client(p) as (r, w), ClientSession(r, w) as s:
            await s.initialize()
            names = [t.name for t in (await s.list_tools()).tools]
            a = await s.call_tool('gesture', {'name': 'wave'})
            b = await s.call_tool('diagnose', {})
            c = await s.call_tool('gesture', {'name': 'backflip'}) if level != 'read' else None
            return names, a, b, c
    names, a, b, _ = asyncio.run(go('read'))
    assert set(names) == {n for n, o in OPS.items() if o['level'] == 'read'} and bad(a) and not bad(b) and 'findings' in b.content[0].text
    names, a, b, c = asyncio.run(go('control'))
    assert 'gesture' in names and 'change_settings' not in names and not bad(a) and bad(c)
    assert app.performer.moves.get('gesture')


def test_levels_are_ordered():
    assert LEVELS == ('read', 'control', 'settings') and {o['level'] for o in OPS.values()} == set(LEVELS)


class FakeSpout:
    """Stands in for the Windows library, with the same calls, so the sender's logic runs anywhere."""
    seen, taken, given = [], set(), []

    class SpoutSender:
        name = None

        def __enter__(self):
            self.thread = threading.get_ident()
            return self

        def __exit__(self, *a):
            FakeSpout.seen.append('closed')
            FakeSpout.taken.discard(self.name)

        def createOpenGL(self):
            return True

        def getSenderInfo(self, n):
            return n if n in FakeSpout.taken else None

        def setSenderName(self, n):
            self.name = next(x for x in (n, *(f'{n}_{i}' for i in range(1, 9))) if x not in FakeSpout.taken)  # as the real one does
            FakeSpout.taken.add(self.name)
            FakeSpout.given.append(self.name)

        def sendImage(self, data, w, h, fmt, invert, host):
            assert threading.get_ident() == self.thread and fmt == 0x80E1 and len(data) == w * h * 4
            FakeSpout.seen.append((w, h, bytes(data[:4])))
            return True

        def releaseSender(self):
            FakeSpout.taken.discard(self.name)

        def closeOpenGL(self):
            pass


def test_spout_sender_logic(until):
    from streamavatar.metrics import Metrics
    h = frames.Hub(Metrics())
    s = frames.Spout(h, 'x', FakeSpout)
    h.sinks = [s]
    for i in range(3):
        h.push(4, 2, 0, bytes([i, 0, 0, 255] * 8))
        time.sleep(.05)
    until(lambda: s.sent == 3)
    s.stop()
    until(lambda: FakeSpout.seen[-1] == 'closed', 3)
    assert [x[2][0] for x in FakeSpout.seen[:-1]] == [0, 1, 2]


def test_spout_keeps_its_name_when_settings_change(until, monkeypatch):
    real = frames.Spout
    monkeypatch.setattr(frames, 'Spout', lambda hub, name: real(hub, name, FakeSpout))
    FakeSpout.taken, FakeSpout.given = set(), []
    a = make(free(), free(), avatar='off')
    a.cfg.data['avatar'] = ''  # the outputs of an app that draws, without drawing
    a._outputs()
    try:
        first, raw = a.picture_outs.values()
        assert until(lambda: FakeSpout.given == ['Stream Avatar'], 3)
        a.cfg.data['outputs']['vmc']['on'] = True
        a._outputs()
        assert [*a.picture_outs.values()] == [first, raw] and a.hub.sinks[1:3] == [first, raw] and not raw.error  # OBS notices nothing
        a.cfg.data['outputs']['spout']['name'] = 'Other'
        a._outputs()
        a.cfg.data['outputs']['spout']['name'] = 'Stream Avatar'
        a._outputs()
        assert until(lambda: len(FakeSpout.given) == 3, 5) and FakeSpout.given == ['Stream Avatar', 'Other', 'Stream Avatar']
        FakeSpout.taken.add('Taken')  # another program has it
        a.cfg.data['outputs']['spout']['name'] = 'Taken'
        a._outputs()
        assert until(lambda: 'Taken_1' in FakeSpout.given, 5) and any('Taken_1' in e['text'] for e in a.metrics.events)
    finally:
        a.hub.stop()
        for o in a.outputs.values():
            o.stop()
    assert FakeSpout.taken == {'Taken'}


@pytest.mark.skipif(sys.platform != 'win32', reason='Spout2 is for Windows')
def test_spout2_for_real(until):
    """The real library, sent and received on this computer. OBS receives the same way."""
    import numpy as np
    import SpoutGL
    from streamavatar.metrics import Metrics
    hub = frames.Hub(Metrics())
    frames.Spout(hub, 'Stream Avatar test').stop()  # one that has just left must not cost the next one its name
    s = frames.Spout(hub, 'Stream Avatar test')
    img = np.zeros((90, 160, 4), np.uint8)
    img[:45] = (10, 60, 200, 255)  # BGRA: orange above, see-through below
    seen = None
    try:
        with SpoutGL.SpoutReceiver() as r:
            if not r.createOpenGL():
                assert not os.environ.get('STREAMAVATAR_SPOUT_MUST_RUN'), 'the software graphics driver is not used'
                pytest.skip('this computer has no graphics driver with OpenGL')
            r.setReceiverName('Stream Avatar test')
            buf, end = bytearray(img.size), time.monotonic() + 15
            while time.monotonic() < end and s.active:
                hub.push(160, 90, 0, img.tobytes())
                time.sleep(.03)
                ok = r.receiveImage(buf, frames.Spout.BGRA, False, 0)
                if r.isUpdated():
                    assert (r.getSenderWidth(), r.getSenderHeight()) == (160, 90)
                    continue
                if ok and any(buf):
                    seen = np.frombuffer(bytes(buf), np.uint8).reshape(90, 160, 4)
                    break
            r.releaseReceiver()
            r.closeOpenGL()
        if not s.active and 'graphics context' in s.state:
            pytest.skip(s.state)
        assert seen is not None, (s.status(), hub.metrics.counts)
        assert np.abs(seen.astype(int) - img).max() <= 1  # right colours, right way up, and see-through
    finally:
        s.stop()


@pytest.mark.skipif(not find(), reason='needs Edge or Chrome')
def test_drawn_once_for_every_output_with_no_window(until):
    """Two raw streams, Spout and the preview at once: every output gets the pictures of one single drawing."""
    import av
    raw = free()
    a = make(free(), raw).start()
    a.hub.sinks.append(frames.Spout(a.hub, 'x', FakeSpout))
    got = {}

    def watch(k):
        with av.open(f'tcp://127.0.0.1:{raw}', format='nut') as b:
            for i, f in enumerate(b.decode(video=0)):
                got[k] = (i + 1, f.to_ndarray(format='bgra') if i % 5 == 0 else got[k][1])
                if i > 24:
                    return
    try:
        until(lambda: a.server.stage_info.get('ok'), 15)
        ts = [threading.Thread(target=watch, args=(k,), daemon=True) for k in 'ab']
        [t.start() for t in ts]
        end = time.monotonic() + 40
        while any(t.is_alive() for t in ts) and time.monotonic() < end:
            a.preview.get()
            time.sleep(.1)
        assert got['a'][0] > 20 and got['b'][0] > 20
        time.sleep(1)
        drawn, out = a.server.stage_stats.get('renders', 0), a.metrics.counts['frames out']
        spout = a.hub.sinks[-1].sent
        assert spout <= out  # nothing is drawn again for a second output
        assert 0 < drawn <= out + 6, (drawn, out)
        px = got['a'][1]
        assert px[0, 0, 3] == 0 and (px[:, :, 3] == 255).mean() > .05
        n = subprocess.run(['pgrep', '-fc', f'renderer.*{a.server.port}'], capture_output=True, text=True).stdout if sys.platform != 'win32' else ''
        assert a.server.stage is not None and n is not None
    finally:
        a.stop()
