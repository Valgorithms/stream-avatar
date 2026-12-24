"""One computer with the camera, another that lends its chip: each a program of its own, with a real connection."""
import asyncio
import json
import os
import socket
import subprocess
import sys
import threading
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
    monkeypatch.setattr(L, 'find', lambda wait, listen=True: at.get('now'))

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
        self.trip = {'pose': self.ms / 2, 'face': self.ms} if self.ms else {}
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
    p.trip['face'], p.ms = 67, 67  # the Wi-Fi gets slow
    go(1)
    assert p.fit and not p.light
    go(2)
    assert p.fit and p.light  # first with one hand less in each picture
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


def test_hands_take_turns_on_a_slower_network_and_come_back(clock):
    M, p, room = Metrics(), Lent(20), (24, '30 pictures a second leave 24 ms for it')

    def go(seconds):
        for _ in range(seconds):
            clock['t'] += 1
            p.judge(room, M)
    go(1)
    p.work['hand'] = 3.0
    for _ in range(200):
        p.took(30)
    go(3)
    assert p.fit and p.light and 'hands_take_turns' in p.lending()
    for _ in range(200):
        p.took(22)
    go(70)
    assert p.fit and p.light  # fits, but not with both hands
    for _ in range(200):
        p.took(12)
    go(2)
    assert p.fit and not p.light


def test_face_and_hands_go_along_with_the_body(clip):
    """Sending all parts at once must not change what comes out, and a lost hand must still be found."""
    import av
    from types import SimpleNamespace as N
    from streamavatar.sources import Picture
    from streamavatar.tracker import Tracker

    class Near:  # answers like another computer, with this one's models
        light, name, trip = False, 'laptop', {'pose': 1.0, 'face': 1.0, 'hand': 1.0}

        def __init__(self):
            self.now, self.most, self.t = 0, 0, None

        def ask(self, kind, crop, size):
            self.now += 1
            self.most = max(self.most, self.now)
            time.sleep(0.004)
            r = {'pose': self.t.pose.marks, 'face': self.t.face.marks, 'hand': self.t.hands['left'].model}[kind].local.picture(crop)
            self.now -= 1
            return [np.array(x) for x in r]

        def took(self, ms):
            pass
    with av.open(clip) as c:
        frames = [f.to_ndarray(format='rgb24') for _, f in zip(range(40), c.decode(video=0))]
    said, most = [], []
    for near in (None, Near()):
        cfg = {**DEFAULTS['tracking'], 'device': 'CPU', 'fov': 60, 'tilt': 0, 'skip_still': False}
        t = Tracker(N(wait=lambda n, s: None), cfg, Metrics(), None, 'cam', None, (lambda kind, near=near: near))
        if near:
            near.t = t
        t.next_find = 0
        said.append([t.step(N(image=Picture(f), t=i / 24, n=i)) for i, f in enumerate(frames)])
        most.append(near.most if near else 0)
        t.pool.shutdown()
    pairs = [(a, b) for a, b in zip(*said) if a and b]
    assert len(pairs) > 30 and most[1] >= 3
    for a, b in pairs:
        assert a.bones.keys() == b.bones.keys()
        for k in a.bones:
            assert abs(float(np.dot(a.bones[k], b.bones[k]))) > 0.9999, k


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
    assert 'came too late' in said('cable', 'cable', 1, 2, late=30)
    assert '20%' in said('cable', 'cable', 1, 2, on_battery=True, battery_percent=20)


def test_bench_compares_with_and_without_the_lent_chip(tmp_path, port, clip, monkeypatch, until):
    from streamavatar import bench, choose, models
    from streamavatar.config import Config
    os.symlink(os.path.join(models.root(), 'models'), tmp_path / 'models', True)
    monkeypatch.setenv('STREAMAVATAR_HOME', str(tmp_path))
    with pytest.raises(RuntimeError, match='paired'):
        bench.pair(clip, 1)
    Config().change({'link': {'port': port, 'code': 'ABCD-EFGH-JKMN'}, 'tracking': {'track_fps': 12}})
    monkeypatch.setattr(choose.Chips, 'lend_room', lambda *a, **k: (400, 'this is a test'))
    p = helper(str(tmp_path), port, 'ABCD-EFGH-JKMN')
    try:
        r = bench.pair(clip, 3, 40)
    finally:
        p.kill()
    t = bench.pair_text(r)
    assert r['with_it']['poses_a_second'] > 5 and r['alone']['poses_a_second'] > 5 and 'laptop lends CPU' in t and 'alone, on' in t
    assert 'from picture to pose' in t and Config()['avatar'] == ''  # your settings are as they were


def test_trial_pictures_are_as_large_as_real_ones():
    import cv2
    for x in L.trial_pictures().values():
        n = len(cv2.imencode('.jpg', x, [cv2.IMWRITE_JPEG_QUALITY, 92, cv2.IMWRITE_JPEG_SAMPLING_FACTOR, cv2.IMWRITE_JPEG_SAMPLING_FACTOR_444])[1])
        assert 12_000 < n < 32_000, n


def test_wifi_that_got_slower_is_named(tmp_path, monkeypatch):
    monkeypatch.setattr(models, 'root', lambda: str(tmp_path))
    f = lambda mbit, kind='Wi-Fi': L.remembered({'kind': kind, 'mbit': mbit})
    assert f(2402)['best_mbit'] == 2402 and f(1201)['best_mbit'] == 2402 and 'best_mbit' not in f(1000, 'cable')
    p = Lent(14)
    p.pipe = type('P', (Silent,), {'sent': 0, 'received': 0, 'send': None})()
    p.pipe.sent = 0
    for now, says in ((1201, True), (2161, False)):
        p.info['line'] = f(now)
        said = ' '.join(x['problem'] for x in findings({'cameras': [], 'timings_ms': {}, 'chip': {}, 'other_computers': [p.status()], 'outputs': [], 'renderer': {'connected': True}}, DEFAULTS))
        assert ('slower than before' in said) == says


def test_every_network_hears_where_the_main_computer_is(monkeypatch):
    import psutil
    from types import SimpleNamespace as N
    A = lambda ip, mask: [N(family=socket.AF_INET, address=ip, netmask=mask)]
    monkeypatch.setattr(psutil, 'net_if_stats', lambda: {n: N(isup=n != 'unplugged') for n in ('cable', 'vpn', 'hotspot', 'lo', 'unplugged', 'none')})
    monkeypatch.setattr(psutil, 'net_if_addrs', lambda: {'cable': A('192.168.1.10', '255.255.255.0'), 'vpn': A('26.1.2.3', '255.0.0.0'), 'hotspot': A('192.168.137.1', '255.255.255.0'), 'lo': A('127.0.0.1', '255.0.0.0'),
                                                         'unplugged': A('10.0.0.5', '255.0.0.0'), 'none': A('169.254.7.7', '255.255.0.0')})
    assert L.ways_out() == [('', '255.255.255.255'), ('192.168.1.10', '192.168.1.255'), ('26.1.2.3', '26.255.255.255'), ('192.168.137.1', '192.168.137.255')]


def test_a_one_time_code_leaves_nothing_behind(tmp_path, clip, port, monkeypatch):
    from streamavatar import bench, choose
    from streamavatar.config import Config
    os.symlink(os.path.join(models.root(), 'models'), tmp_path / 'models', True)
    monkeypatch.setenv('STREAMAVATAR_HOME', str(tmp_path))
    monkeypatch.setattr(choose.Chips, 'lend_room', lambda *a, **k: (400, 'this is a test'))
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


class Silent:
    """A connection on which nothing comes back until the test says so."""

    def __init__(self):
        self.sent = []

    def send(self, h, d=b''):
        self.sent.append(h)

    def priority(self):
        return 'off'


def test_one_slow_moment_costs_one_short_wait():
    p, pic = Lent(14), np.zeros((256, 256, 3), np.uint8)
    p.pipe, p.fit, p.trip = Silent(), True, {'pose': 8.0, 'face': 8.0, 'hand': 8.0}
    t = time.monotonic()
    with pytest.raises(L.Broken):
        p.ask('pose', pic)
    assert time.monotonic() - t < 0.2 and p.fit and p.lost == 1  # it keeps the work
    for _ in range(20):  # nothing more is sent while the network stands still
        with pytest.raises(L.Broken):
            p.ask('pose', pic)
    assert len(p.pipe.sent) == 1 and p.lost == 1 and p.fit
    p.heard()
    with pytest.raises(L.Broken):
        p.ask('pose', pic)
    assert len(p.pipe.sent) == 2 and p.fit


def test_a_chip_that_stays_silent_or_is_often_late_loses_the_work(clock):
    p = Lent(14)
    p.fit, p.since = True, clock['t']
    p.late()
    clock['t'] += 1.1
    p.judge((27, 'x'), Metrics())
    assert not p.fit and 'stopped answering' in p.why
    p = Lent(14)
    p.fit, p.since = True, clock['t']
    for i in range(6):
        clock['t'] += 1
        p.late()
        p.heard()
        assert p.fit == (i < 5)
    assert 'too many' in p.why


def test_a_short_gap_every_ten_seconds_is_no_reason_to_give_up(clock):
    p = Lent(14)
    p.fit, p.since, p.trip = True, clock['t'], {'pose': 7, 'face': 7}
    for i in range(60):  # ten minutes; Wi-Fi that looks around for other networks does this
        p.late()
        clock['t'] += 0.3
        p.judge((27, 'x'), Metrics())
        p.heard()
        clock['t'] += 9.7
        p.judge((27, 'x'), Metrics())
    assert p.fit and p.lost == 60


@pytest.mark.skipif(sys.platform == 'win32', reason='Windows does not show the mark on a connection')
def test_both_ends_ask_the_network_to_go_first(port, until):
    import socket
    from types import SimpleNamespace
    app = SimpleNamespace(metrics=Metrics(), cfg={'link': {'priority': True, 'screen_mbps': 18}}, on_link_motion=lambda *a: None)
    s = L.LinkServer(app, port, 'ABCD-EFGH-JKMN', host='127.0.0.1')
    h = L.Helper('127.0.0.1', port, 'ABCD-EFGH-JKMN', 'laptop')
    h.role = 'tracker'
    threading.Thread(target=h.run, daemon=True).start()
    try:
        assert until(lambda: s.peers and s.peers[0].there == 'marked', 8)
        p, tos = s.peers[0], lambda x: x.s.getsockopt(socket.IPPROTO_IP, socket.IP_TOS)
        assert p.pipe.priority() == 'marked' and tos(p.pipe) == tos(h.pipe) == 160
        p.pipe.prioritise(False)
        p.pipe.send({'do': 'priority', 'on': False})
        assert until(lambda: p.there == 'off', 5) and tos(p.pipe) == tos(h.pipe) == 0
        assert p.network()['priority_there'] == 'off'
    finally:
        h.stop()
        s.stop()


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows only')
def test_windows_marks_the_link_or_says_why_not():
    import socket
    from streamavatar.priority import Mark, full_speed
    with socket.create_server(('127.0.0.1', 0)) as srv, socket.create_connection(srv.getsockname()) as c:
        m = Mark(c)
        print('mark:', m.on, m.why)
        assert m.on or m.why
        m.off()
        c.sendall(b'still open')
    assert full_speed()
