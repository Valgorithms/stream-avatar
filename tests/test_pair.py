"""One computer with the camera, another that lends its chip: each a program of its own, with a real connection."""
import asyncio
import json
import os
import socket
import subprocess
import sys
import time

import numpy as np
import pytest

from pair import helper, main_app, steps
from streamavatar import link as L, models
from streamavatar.diagnose import findings
from streamavatar.config import DEFAULTS
from streamavatar.metrics import Metrics


@pytest.fixture
def main(tmp_path, port, clip):
    a = main_app(str(tmp_path), port, clip, tracking={'track_fps': 12})
    a.lend_room = lambda: (400, 'this is a test')
    yield a
    a.stop()


def test_takes_over_without_a_jump_and_gives_the_work_back(main, tmp_path, port, until):
    done = lambda: main.metrics.counts.get('done on another computer', 0)
    p = helper(str(tmp_path), port, main.cfg['link']['code'])
    try:
        assert until(lambda: main.helper('pose'), 30)
        n = done()
        assert until(lambda: done() > n + 20, 20)
        s = main.status()
        assert s['chip']['lent']['from'] == 'laptop' and s['chip']['lent']['whole_picture_ms'] > 0
        assert s['other_computers'][0]['network']['here'] == 'same computer' and s['other_computers'][0]['chip_ms']['pose'] > 0
        if sys.platform != 'win32':
            import signal
            t = time.monotonic()
            p.send_signal(signal.SIGSTOP)  # the laptop falls asleep: the connection stays, but nobody answers
            assert until(lambda: not main.helper('pose'), 5)
            time.sleep(2)
            wait, turn = steps(main.seen, t - 0.5, time.monotonic())
            assert wait < 600, wait  # a pose every 83 ms, one late answer, and a busy test computer
            p.send_signal(signal.SIGCONT)
            assert until(lambda: main.helper('pose'), 40)
        p.kill()
        assert until(lambda: not main.link.peers, 10) and 'lent' not in main.status()['chip']
        n = main.metrics.counts['poses']
        assert until(lambda: main.metrics.counts['poses'] > n + 10, 10) and not main.metrics.counts.get('tracking errors')
    finally:
        p.kill()

    # the laptop starts again, and nobody types the code
    q = helper(str(tmp_path), port, None)
    try:
        assert until(lambda: main.link.peers, 30)
    finally:
        q.kill()
    kept = tmp_path / 'laptop' / 'paired.json'
    assert json.loads(kept.read_text())['port'] == port
    if sys.platform != 'win32':
        assert oct(kept.stat().st_mode)[-3:] == '600'


def test_an_unpaired_computer_says_what_it_needs(tmp_path, port):
    p = helper(str(tmp_path), port, None)
    assert p.wait(30) == 1


def test_finds_the_main_computer_again_at_a_new_address(monkeypatch, tmp_path, until):
    monkeypatch.setenv('STREAMAVATAR_HOME', str(tmp_path))
    code, at = L.new_code(), {}
    monkeypatch.setattr(L, 'find', lambda wait: at.get('now'))

    class Main:
        metrics = Metrics()

    def serve():
        with socket.create_server(('127.0.0.1', 0)) as s:
            n = s.getsockname()[1]
        at['now'] = ('127.0.0.1', n)
        return L.LinkServer(Main(), n, code, '127.0.0.1')
    h = L.Helper(None, None, code, 'laptop', keep=True)
    import threading
    threading.Thread(target=h.run, daemon=True).start()
    try:
        time.sleep(0.3)  # the laptop was first
        a = serve()
        assert until(lambda: a.peers, 10)
        a.stop()
        b = serve()
        assert until(lambda: b.peers, 15)
        b.stop()
        assert until(lambda: L.paired()['port'] == at['now'][1], 5)
    finally:
        h.stop()


class Lent(L.Peer):
    """A lent chip whose trip takes as long as the test says."""

    def __init__(self, ms, kind='NPU'):
        super().__init__(None, {'name': 'laptop', 'role': 'worker', 'lends': {'kind': kind, 'name': 'Test'}}, 'x')
        self.ms, self.tries = ms, 0

    def probe(self, size='full'):
        self.tries += 1
        self.trip = {'pose': self.ms / 2, 'face': self.ms / 2} if self.ms else {}
        return bool(self.ms)


@pytest.fixture
def clock(monkeypatch):
    now = {'t': 1000.0}

    class T:
        monotonic = staticmethod(lambda: now['t'])
        sleep = staticmethod(time.sleep)
    monkeypatch.setattr(L, 'time', T)
    return now


def test_a_lent_chip_is_used_only_while_the_whole_trip_fits(clock):
    M, p = Metrics(), Lent(14)

    def go(seconds, room=(27, '30 pictures a second leave 27 ms for it')):
        for _ in range(seconds):
            clock['t'] += 1
            p.judge(room, M)
    go(1)
    assert p.fit
    p.trip['pose'], p.ms = 60, 67  # the Wi-Fi gets slow
    go(1)
    assert p.fit
    go(3)
    assert not p.fit and '67 ms there and back' in p.why and '27 ms' in p.why
    n = p.tries
    go(100)
    assert not p.fit and p.tries - n < 9  # tried ever less often
    p.ms = 10
    go(31)
    assert p.fit
    go(1, (0, "this computer's own NPU does the work"))
    go(2, (0, "this computer's own NPU does the work"))
    assert not p.fit and 'own NPU' in p.why


def test_a_lent_npu_comes_before_a_quicker_graphics_chip():
    s = L.LinkServer.__new__(L.LinkServer)
    npu, gpu = Lent(14), Lent(9, 'GPU')
    s.peers = [gpu, npu]
    assert s.helper('pose') is None
    for p in s.peers:
        p.probe()
        p.fit = True
    assert s.helper('pose') is npu


def test_room_for_a_lent_chip():
    from streamavatar.choose import Chips
    from test_chips import made
    c = Chips(Metrics())
    c.home, c.fps, c.checks = 'CPU', 30, {'CPU': made('CPU', 13, 22)}
    assert c.lend_room() == (24, '30 pictures a second leave 24 ms for it')
    c.fps = 10
    assert c.lend_room()[0] == 33 and '13 ms' in c.lend_room()[1]  # a slow helper is no help, however few pictures there are
    c.fps = 30
    assert c.lend_room(60, 50)[0] == 13 and c.lend_room(40, 50)[0] == 24
    c.home, c.checks = 'NPU', {'NPU': made('NPU', 7, 1)}
    assert c.lend_room()[0] == 0


def test_a_slow_network_is_named():
    base = {'cameras': [], 'timings_ms': {}, 'outputs': [], 'renderer': {'connected': True}, 'chip': {}}

    def said(there, here, usual=9, often=30, n=30, late=0, **more):
        net = {'usual_ms': usual, 'often_ms': often, 'best_ms': 1, 'measured': n, 'late_answers_in_5_minutes': late, 'here': here, 'there': there}
        c = {'name': 'laptop', 'role': 'worker', 'network': net, 'in_use': True, 'whole_picture_ms': 20, 'why_not': '', **more}
        return ' '.join(f['problem'] + ' ' + f['suggestion'] for f in findings({**base, 'other_computers': [c]}, DEFAULTS))
    assert 'usually 9 ms' in said('Wi-Fi', 'cable') and 'laptop is on Wi-Fi' in said('Wi-Fi', 'cable')
    assert 'laptop and this computer are on Wi-Fi' in said('Wi-Fi', 'Wi-Fi') and 'old switch' in said('cable', 'cable')
    assert 'network' not in said('Wi-Fi', 'cable', 2, 5) and 'network' not in said('Wi-Fi', 'cable', n=3)
    assert 'came too late' in said('cable', 'cable', 1, 2, late=9)
    assert '20%' in said('cable', 'cable', 1, 2, on_battery=True, battery_percent=20)


def test_bench_compares_with_and_without_the_lent_chip(tmp_path, port, clip, monkeypatch, until):
    from streamavatar import bench, choose, models
    from streamavatar.config import Config
    os.symlink(os.path.join(models.root(), 'models'), tmp_path / 'models', True)
    monkeypatch.setenv('STREAMAVATAR_HOME', str(tmp_path))
    with pytest.raises(RuntimeError, match='paired'):
        bench.pair(clip, 1)
    Config().change({'link': {'port': port, 'code': 'ABCD-EFGH-JKMN'}, 'tracking': {'track_fps': 12}})
    monkeypatch.setattr(choose.Chips, 'lend_room', lambda *a: (400, 'this is a test'))
    p = helper(str(tmp_path), port, 'ABCD-EFGH-JKMN')
    try:
        r = bench.pair(clip, 3, 40)
    finally:
        p.kill()
    t = bench.pair_text(r)
    assert r['with_it']['poses_a_second'] > 5 and r['alone']['poses_a_second'] > 5 and 'laptop lends CPU' in t and 'alone, on' in t
    assert 'from picture to pose' in t and Config()['avatar'] == ''  # your settings are as they were


def test_a_one_time_code_leaves_nothing_behind(tmp_path, clip, port, monkeypatch):
    from streamavatar import bench, choose
    from streamavatar.config import Config
    os.symlink(os.path.join(models.root(), 'models'), tmp_path / 'models', True)
    monkeypatch.setenv('STREAMAVATAR_HOME', str(tmp_path))
    monkeypatch.setattr(choose.Chips, 'lend_room', lambda *a: (400, 'this is a test'))
    with pytest.raises(RuntimeError, match='12'):
        bench.pair(clip, 1, code='SHORT')
    Config().change({'link': {'port': port}, 'tracking': {'track_fps': 12}})
    p = subprocess.Popen([sys.executable, '-m', 'streamavatar', 'help', '--host', '127.0.0.1', '--port', str(port), '--code', 'TEST-ABCD-EFGH', '--name', 'laptop', '--device', 'CPU', '--once', '2'], stdout=subprocess.PIPE, text=True)
    try:
        r = bench.pair(clip, 3, 60, code='TEST-ABCD-EFGH')
        assert r['with_it']['poses_a_second'] > 5 and r['other_computer']['name'] == 'laptop'
        assert p.wait(20) == 0 and 'The test is over.' in p.stdout.read()  # ends by itself
    finally:
        p.kill()
    assert not (tmp_path / 'paired.json').exists() and not Config()['link']['code'] and not Config()['link']['on']


def test_a_program_may_not_let_other_computers_in(main):
    with pytest.raises(PermissionError):
        main.preset('vrchat_and_laptop', 'a program')


def test_your_own_program_reads_the_pose(main, until):
    import aiohttp
    assert until(lambda: main.metrics.counts.get('poses', 0) > 3, 15)
    key, at = main.keys.keys['read'], f'http://127.0.0.1:{main.server.port}/ws/pose'

    async def go():
        async with aiohttp.ClientSession() as s:
            async with s.ws_connect(at + '?key=wrong') as ws:
                assert (await ws.receive()).type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED) and ws.close_code == 4003
            async with s.ws_connect(f'{at}?key={key}', headers={'Origin': 'http://localhost:5173'}) as ws, s.ws_connect(f'{at}?key={key}&of=avatar') as av:
                got = [json.loads((await ws.receive(5)).data) for _ in range(20)]
                shown = json.loads((await av.receive(5)).data)
            return got, shown
    got, shown = asyncio.run(go())
    d = got[-1]
    assert len(d['bones']) > 15 and d['live']['torso'] > 0.5 and len(d['joints']['head']) == 3 and got[-1]['t'] > got[0]['t']
    assert abs(np.linalg.norm(d['bones']['leftUpperArm']) - 1) < 0.001 and shown['bones']
    assert until(lambda: not main.server.readers, 5)
