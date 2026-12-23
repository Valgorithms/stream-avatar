"""Splitting the work between computers, with each side in its own process and a real network connection between them."""
import json
import os
import socket
import subprocess
import sys
import threading
import time

import numpy as np
import pytest

from streamavatar import frames
from streamavatar.link import Broken, LinkServer, Pipe, Screen, Worker, clean, new_code
from streamavatar.metrics import Metrics
from streamavatar.runtime import Shared

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')


class Main:
    """The parts of the app a link needs."""

    def __init__(self):
        self.metrics, self.poses = Metrics(), []
        self.hub = frames.Hub(self.metrics)

    def lend_room(self):
        return 200, 'this computer is slow'

    def on_link_motion(self, peer, d):
        self.poses.append(d)


@pytest.fixture
def link(port):
    m = Main()
    m.code, m.port = new_code(), port
    m.link = LinkServer(m, port, m.code, '127.0.0.1')
    yield m
    m.link.stop()


def join(m, *a, code=None):
    return subprocess.Popen([sys.executable, '-m', 'streamavatar', *a, '--host', '127.0.0.1', '--port', str(m.port), '--code', code or m.code, '--name', 'laptop'], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


def test_worker_gives_the_same_answers_and_falls_back(link, until, clip):
    from streamavatar.detect import HandTracker  # noqa: F401  (loads the models' code)
    from streamavatar.runtime import Model
    from streamavatar import models
    p = join(link, 'help', '--device', 'CPU')
    try:
        until(lambda: link.link.peers, 25)
        local = Model(models.path('pose_full', 'pose_landmarks_detector.tflite'), [0, 1, 3, 4])
        sh = Shared(local, 'pose', link.link.helper, link.metrics)
        import av
        import cv2
        with av.open(clip) as b:
            img = cv2.resize(next(b.decode(video=0)).to_ndarray(format='rgb24')[:, 80:560], (256, 256))
        near = local.picture(img)
        until(lambda: link.link.helper('pose') is not None)
        n = lambda: link.metrics.counts.get('done on another computer', 0)
        far, end = None, time.monotonic() + 30  # a busy test computer may miss some answers, and then waits a little
        while n() < 15 and time.monotonic() < end:
            before, out = n(), sh.picture(img)
            far = out if n() > before else far
            time.sleep(0.01)
        assert n() >= 15 and np.abs(far[-1] - near[-1]).max() < 0.05  # the cut-out travels as a good JPEG, so within centimetres
        assert link.link.status()[0]['round_trip_ms']['pose'] > 0
        p.kill()  # the laptop goes to sleep in the middle of it
        for _ in range(5):
            sh.picture(img)  # must still answer
        until(lambda: not link.link.peers)
        assert sh.picture(img)[-1].shape == near[-1].shape
    finally:
        p.kill()


def test_wrong_code_gets_nothing(link, until):
    p = join(link, 'screen', '--raw-port', '0' if sys.platform == 'win32' else '19551', code='AAAA-BBBB-CCCC')
    try:
        until(lambda: any('could not join' in e['text'] for e in link.metrics.events), 20)
        assert not link.link.peers
    finally:
        p.kill()
    assert link.code not in json.dumps(list(link.metrics.events)) and clean(link.code) not in json.dumps(list(link.metrics.events))


def test_guessing_codes_is_cut_off(link):
    said = []
    for _ in range(8):
        s = socket.create_connection(('127.0.0.1', link.port))
        try:
            q = Pipe(s, 'WRONGWRONG12', False)
            q.send({'role': 'worker'})
            q.recv()
        except (OSError, Broken) as e:
            said.append(type(e).__name__)
        s.close()
    assert len(link.link.fails['127.0.0.1']) == 5  # from the sixth on, the call is dropped before any key work


def test_nothing_readable_on_the_wire(link):
    """A listener on the network sees no words from the messages."""
    seen, tap = bytearray(), socket.create_server(('127.0.0.1', 0))

    def pump(a, b):
        try:
            while d := a.recv(65536):
                seen.extend(d)
                b.sendall(d)
        except OSError:
            pass

    def go():
        a, _ = tap.accept()
        b = socket.create_connection(('127.0.0.1', link.port))
        threading.Thread(target=pump, args=(b, a), daemon=True).start()
        pump(a, b)
    threading.Thread(target=go, daemon=True).start()
    q = Pipe(socket.create_connection(tap.getsockname()), link.code, False)
    q.send({'role': 'tracker', 'name': 'laptop'})
    assert q.recv()[0]['ok'] is True
    assert b'laptop' not in seen and b'tracker' not in seen and link.code.encode() not in seen
    q.close()


def test_tracker_sends_movement_not_video(link, until, clip, tmp_path):
    env = {**os.environ, 'STREAMAVATAR_HOME': str(tmp_path)}
    os.symlink(os.path.join(os.environ['STREAMAVATAR_HOME'], 'models'), tmp_path / 'models')
    p = subprocess.Popen([sys.executable, '-m', 'streamavatar', 'track', clip, '--host', '127.0.0.1', '--port', str(link.port), '--code', link.code, '--name', 'laptop'], cwd=ROOT, env=env, stdout=subprocess.DEVNULL)
    try:
        until(lambda: len([x for x in link.poses if x]) > 60, 40)
        d = link.poses[-1]
        assert len(d['bones']) > 40 and d['joints'] and d['live']['torso'] > 0.5
        a = link.link.peers[0]
        b, t = a.pipe.received, time.monotonic()
        time.sleep(3)
        assert (a.pipe.received - b) / (time.monotonic() - t) < 250_000  # bytes a second: movement only
        assert a.clock.rtt < 0.05 and a.clock.rtt > 0
    finally:
        p.kill()
    until(lambda: link.poses[-1] is None)  # when it leaves, the avatar is let go


def test_screen_shows_the_same_picture(link, until):
    got = []
    s = Screen('127.0.0.1', link.port, link.code, 'laptop', port=0)
    s.hub.push = lambda w, h, t, px, drawn=None: got.append((w, h, np.frombuffer(px, np.uint8).reshape(h, w, 4).copy()))
    threading.Thread(target=s.run, daemon=True).start()
    until(lambda: link.hub.sinks, 10)
    a = np.zeros((360, 640, 4), np.uint8)
    a[100:260, 200:440] = (40, 90, 200, 255)
    a[260:300, 200:440] = (200, 90, 40, 128)
    try:
        for i in range(30):
            link.hub.push(640, 360, time.monotonic(), a.tobytes())
            time.sleep(0.03)
        until(lambda: len(got) > 15)
        w, h, b = got[-1]
        assert (w, h) == (640, 360)
        assert abs(int(b[180, 320, 3]) - 255) < 6 and b[20, 20, 3] < 6 and abs(int(b[280, 320, 3]) - 128) < 10
        assert np.abs(b[180, 320, :3].astype(int) - (40, 90, 200)).max() < 14
    finally:
        s.stop()


def test_worker_limit(until):
    w = Worker('127.0.0.1', 1, 'X', device='CPU', limit=0)

    class P:
        out = []

        def send(self, h, d=b''):
            self.out.append(h)
    import cv2
    j = cv2.imencode('.jpg', np.zeros((256, 256, 3), np.uint8))[1].tobytes()
    w.pipe = P()
    for i in range(3):
        w.on({'do': 'run', 'id': i, 'model': 'pose'}, j)
    w.on({'do': 'run', 'id': 9, 'model': 'nothing'}, j)
    until(lambda: len(P.out) >= 4)
    assert [x.get('error') for x in P.out][1:] == ['busy', 'busy', 'unknown model']
