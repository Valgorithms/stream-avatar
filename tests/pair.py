"""What a lent chip costs and what happens when it goes: this computer plays both sides, with a made-up network between them.

    python tests/pair.py            all networks, about a minute each
    python tests/pair.py cable      one of them

A laptop's NPU answers in about 2 ms where this computer's processor needs 8, so read the network's part, not the totals.
"""
import os
import random
import signal
import socket
import subprocess
import sys
import threading
import time

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
sys.path.insert(0, ROOT)

# one way: usual ms, spread, share of messages that hang, how long they hang
NETS = {'cable': (0.3, 0.1, 0, 0), 'good Wi-Fi': (1.5, 0.7, 0.002, 25), 'poor Wi-Fi': (6, 5, 0.03, 90)}


class Net:
    """Passes a connection on, late. Order is kept, as TCP does."""

    def __init__(self, to, net):
        self.to, self.net, self.server = to, net, socket.create_server(('127.0.0.1', 0))
        self.port = self.server.getsockname()[1]
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            try:
                a, _ = self.server.accept()
                b = socket.create_connection(('127.0.0.1', self.to))
            except OSError:
                return
            for x, y in ((a, b), (b, a)):
                x.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                threading.Thread(target=self._pass, args=(x, y), daemon=True).start()

    def _pass(self, a, b):
        import queue
        q = queue.Queue()

        def out():
            while True:
                at, d = q.get()
                time.sleep(max(0, at - time.monotonic()))
                try:
                    b.sendall(d) if d else b.shutdown(socket.SHUT_RDWR)
                except OSError:
                    return
                if not d:
                    return
        threading.Thread(target=out, daemon=True).start()
        last = 0.0
        while True:
            try:
                d = a.recv(1 << 18)
            except OSError:
                d = b''
            usual, spread, share, hang = self.net
            last = max(last, time.monotonic() + max(0.05, random.gauss(usual, spread)) / 1000 + (hang / 1000 if random.random() < share else 0))
            q.put((last, d))
            if not d:
                return


def main_app(tmp, port, clip, **more):
    """The app as on the main computer: a video, no avatar, others may join."""
    from streamavatar.config import Config
    from streamavatar.engine import App
    from streamavatar.link import new_code
    c = Config(os.path.join(tmp, 'main.json'))
    with socket.create_server(('127.0.0.1', 0)) as s:
        page = s.getsockname()[1]
    c.change({'sources': [{'input': clip}], 'avatar': 'off', 'idle': False, 'auto_setup': False, 'port': page, 'link': {'on': True, 'port': port, 'code': new_code()},
              'outputs': {'raw': {'on': False}, 'spout': {'on': False}}, **more}, save=False)
    a = App(c)
    a.seen = []
    a.on_mixed = lambda m: a.seen.append((time.monotonic(), m.bones.copy())) if m.bones else None
    return a.start()


def helper(tmp, port, code, *more):
    """The laptop, as a program of its own."""
    from streamavatar import models
    home = os.path.join(tmp, 'laptop')
    if not os.path.exists(home):
        os.makedirs(home)
        os.symlink(os.path.join(models.root(), 'models'), os.path.join(home, 'models'), True)
    return subprocess.Popen([sys.executable, '-m', 'streamavatar', 'help', '--host', '127.0.0.1', '--port', str(port), *(['--code', code] if code else []), '--name', 'laptop', '--device', 'CPU', *more],
                            cwd=ROOT, env={**os.environ, 'STREAMAVATAR_HOME': home}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def steps(seen, a, b, bones=('leftUpperArm', 'rightUpperArm', 'leftLowerArm', 'rightLowerArm', 'head', 'spine')):
    """(longest wait between poses in ms, biggest turn of a bone from one pose to the next in degrees) between two moments."""
    import numpy as np
    s = [x for x in seen if a <= x[0] <= b]
    wait = max((y[0] - x[0] for x, y in zip(s, s[1:])), default=0) * 1000
    turn = max((float(np.degrees(2 * np.arccos(min(1, abs(np.dot(x[1][k], y[1][k])))))) for x, y in zip(s, s[1:]) for k in bones if k in x[1] and k in y[1]), default=0)
    return round(wait), round(turn, 1)


def run(name, clip):
    import tempfile
    tmp = tempfile.mkdtemp()
    with socket.create_server(('127.0.0.1', 0)) as s:
        port = s.getsockname()[1]
    a, p = main_app(tmp, port, clip), None
    net = Net(port, NETS[name])
    a.lend_room = lambda: (150, 'this is a test')  # this computer is slow in both parts; a real NPU has to pass the real limit
    k = lambda n: a.metrics.snapshot()['timings_ms'].get(n, {}).get('middle')
    try:
        time.sleep(10)
        alone, mark = k('camera to pose'), time.monotonic()
        base = steps(a.seen, mark - 9, mark)
        p = helper(tmp, net.port, a.cfg['link']['code'])
        end = time.monotonic() + 15
        while not a.helper('pose') and time.monotonic() < end:
            time.sleep(0.05)
        a.metrics.values.clear()
        n0, t0 = a.metrics.counts.get('done on another computer', 0), a.metrics.counts.get('taken back from another computer', 0)
        time.sleep(12)
        n, back = a.metrics.counts.get('done on another computer', 0) - n0, a.metrics.counts.get('taken back from another computer', 0) - t0
        peer = (a.link.status() or [{}])[0]
        print(f"{name}: alone {alone} ms from picture to pose, with the lent chip {k('camera to pose')} ms ({n} pieces of work done there, {back} taken back)")
        print(f"  network {peer.get('network')}, whole trip {peer.get('whole_picture_ms')} ms, the chip's part {peer.get('chip_ms')}, in use {peer.get('in_use')} {peer.get('why_not')}")
        if a.helper('pose'):
            t = time.monotonic()
            p.send_signal(signal.SIGSTOP)
            time.sleep(4)
            print(f'  laptop falls asleep: longest wait and biggest turn {steps(a.seen, t - 0.3, t + 4)}, ordinarily {base}')
        print('  findings:', [f['problem'] + ' ' + f['suggestion'] for f in a.diagnose()['findings'] if 'laptop' in f['problem']])
    finally:
        if p:
            p.kill()
        a.stop()


if __name__ == '__main__':
    os.environ.setdefault('STREAMAVATAR_HOME', os.path.join(ROOT, 'data'))
    for n in sys.argv[1:] or NETS:
        run(n, os.path.join(ROOT, 'tests', 'data', 'front.mp4'))
