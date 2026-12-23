"""Sharing the work between computers on your own network. One mechanism for every split:

  worker   lends its NPU, graphics chip or CPU: small cut-outs go over, tracking points come back
  tracker  has its own camera, tracks there, and sends only the movement (its video never leaves it)
  screen   receives the finished picture and offers it there as Spout2 or a raw stream

The main computer listens only when "link" is on. Everything is encrypted with a key made from a
pairing code, so a device without the code can neither read nor send anything.
"""
import json
import os
import queue
import secrets
import socket
import struct
import threading
import time

import numpy as np
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

MAGIC = b'SAV1'
BEACON = 8767
LIMIT = 24 << 20
SLOW = 28  # ms; a helper that takes longer than this is no help
ALPHABET = 'ABCDEFGHJKMNPQRSTUVWXYZ23456789'


def new_code():
    c = ''.join(secrets.choice(ALPHABET) for _ in range(12))
    return '-'.join(c[i:i + 4] for i in (0, 4, 8))


def clean(code):
    return ''.join(c for c in code.upper() if c.isalnum())


class Broken(ConnectionError):
    pass


class Pipe:
    """An encrypted two-way channel carrying (header, bytes) messages."""

    def __init__(self, sock, code, server):
        self.s, self.lock, self.n = sock, threading.Lock(), [0, 0]
        self.limit, self.until = 64 << 10, time.monotonic() + 12  # until the other side has shown that it knows the code
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        sock.settimeout(8)
        mine = secrets.token_bytes(16)
        sock.sendall(MAGIC + mine)
        head = bytes(self._read(20))
        if head[:4] != MAGIC:
            raise Broken('That is not a Stream Avatar computer.')
        salt = head[4:] + mine if server else mine + head[4:]  # the caller's part first
        k = Scrypt(salt=salt, length=64, n=2 ** 14, r=8, p=1).derive(clean(code).encode())
        a, b = AESGCM(k[:32]), AESGCM(k[32:])
        self.out, self.inn = (b, a) if server else (a, b)
        self.sent = self.received = 0

    def _read(self, n):
        b = bytearray(n)
        v, got = memoryview(b), 0
        while got < n:
            if self.until and time.monotonic() > self.until:
                raise Broken('The other computer took too long.')
            r = self.s.recv_into(v[got:])
            if not r:
                raise Broken('The other computer hung up.')
            got += r
        return b

    def send(self, head, data=b''):
        h = json.dumps(head, separators=(',', ':')).encode()
        with self.lock:
            self.n[0] += 1
            box = self.out.encrypt(self.n[0].to_bytes(12, 'big'), struct.pack('<I', len(h)) + h + bytes(data), None)
            self.s.sendall(struct.pack('<I', len(box)) + box)
            self.sent += len(box) + 4

    def recv(self):
        n, = struct.unpack('<I', self._read(4))
        if not 20 <= n <= self.limit:
            raise Broken('The other computer sent something unreadable.')
        self.n[1] += 1
        try:
            p = self.inn.decrypt(self.n[1].to_bytes(12, 'big'), bytes(self._read(n)), None)
        except InvalidTag:
            raise Broken('The pairing code is wrong.') from None
        self.received += n + 4
        self.limit, self.until = LIMIT, None  # that message could only come from somebody with the code
        k, = struct.unpack_from('<I', p)
        return json.loads(p[4:4 + k]), memoryview(p)[4 + k:]

    def close(self):
        try:
            self.s.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.s.close()


class Clock:
    """The other computer's clock against ours, from the quickest of its recent round trips."""

    def __init__(self):
        self.best, self.offset, self.rtt = [], 0.0, 0.0

    def add(self, sent, theirs, now):
        self.best = sorted(self.best[-20:] + [(now - sent, theirs - (sent + now) / 2)])[:20]
        self.rtt, self.offset = self.best[0]

    def ours(self, theirs):
        return theirs - self.offset


class Peer:
    def __init__(self, pipe, info, addr):
        self.pipe, self.info, self.addr, self.clock = pipe, info, addr, Clock()
        self.name, self.role = str(info.get('name', addr))[:40], info.get('role')
        self.asked = {}
        self.waiting, self.next, self.trip, self.bad_until, self.jobs, self.lost = {}, 0, {}, 0.0, 0, 0

    def ask(self, kind, crop, timeout=0.08):
        """Have the other computer run a model on one cut-out. Raises when it takes too long."""
        import cv2
        t = time.monotonic()
        ok, j = cv2.imencode('.jpg', crop[:, :, ::-1], [cv2.IMWRITE_JPEG_QUALITY, 92, cv2.IMWRITE_JPEG_SAMPLING_FACTOR, cv2.IMWRITE_JPEG_SAMPLING_FACTOR_444])
        self.next += 1
        i, q = self.next, queue.SimpleQueue()
        self.waiting[i] = q
        try:
            self.pipe.send({'do': 'run', 'id': i, 'model': kind}, j)
            head, data = q.get(timeout=timeout)
        except (queue.Empty, OSError) as e:
            self.lost += 1
            self.bad_until = time.monotonic() + 5
            raise Broken('too slow') from e
        finally:
            self.waiting.pop(i, None)
        if 'error' in head:
            self.bad_until = time.monotonic() + (0.5 if head['error'] == 'busy' else 30)
            raise Broken(head['error'])
        out, at = [], 0
        for shape in head['shapes']:
            n = int(np.prod(shape))
            out.append(np.frombuffer(data, np.float32, n, at).reshape(shape))
            at += n * 4
        ms = (time.monotonic() - t) * 1000
        old = self.trip.get(kind, SLOW)
        self.trip[kind] = ms if old >= SLOW else old * 0.9 + ms * 0.1  # after a slow spell, only the new answer counts
        self.asked[kind] = time.monotonic()
        self.jobs += 1
        return out

    def status(self):
        return {'name': self.name, 'role': self.role, 'address': self.addr, 'hardware': self.info.get('hardware'), 'round_trip_ms': {k: round(v, 1) for k, v in self.trip.items()},
                'network_ms': round(self.clock.rtt * 1000, 1), 'jobs': self.jobs, 'lost': self.lost, 'sent_mb': round(self.pipe.sent / 1e6, 1), 'received_mb': round(self.pipe.received / 1e6, 1)}


class LinkServer:
    """Runs on the main computer."""

    def __init__(self, app, port, code, host='0.0.0.0'):
        self.app, self.code, self.port, self.peers, self._stop, self.fails = app, code, port, [], False, {}
        self.joining, self.lock, self.known = [], threading.Lock(), []  # known: everybody who joined, for hiding their names in reports
        self.sock = socket.create_server((host, port), backlog=8)
        threading.Thread(target=self._accept, name='link', daemon=True).start()
        threading.Thread(target=self._beacon, name='link beacon', daemon=True).start()

    def _accept(self):
        while not self._stop:
            try:
                s, a = self.sock.accept()
            except OSError:
                return
            now = time.monotonic()
            with self.lock:
                self.fails = {k: f for k, v in self.fails.items() if (f := [t for t in v if now - t < 60])}
                # Every caller counts as a wrong guess until it proves otherwise, so guessing side by side gets nowhere either.
                full = len(self.fails.get(a[0], [])) >= 5 or len(self.joining) >= 8 or self.joining.count(a[0]) >= 4
                if not full:
                    self.fails.setdefault(a[0], []).append(now)
                    self.joining.append(a[0])
            if full:
                s.close()
                continue
            threading.Thread(target=self._serve, args=(s, a[0]), name='link peer', daemon=True).start()

    def _beacon(self):
        b = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        b.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        text = MAGIC + json.dumps({'name': socket.gethostname(), 'port': self.port}).encode()
        while not self._stop:
            try:
                b.sendto(text, ('255.255.255.255', BEACON))
            except OSError:
                pass
            time.sleep(2)

    def _serve(self, s, addr):
        p = None
        try:
            pipe = Pipe(s, self.code, True)
            info, _ = pipe.recv()
            if info.get('role') not in ('worker', 'tracker', 'screen'):
                raise Broken('unknown role')
            pipe.send({'ok': True})
            s.settimeout(6)
            p = Peer(pipe, info, addr)
            with self.lock:
                self.joining.remove(addr)
                if self.fails.get(addr):
                    self.fails[addr].pop()
            self.peers.append(p)
            self.known = [x for x in self.known if x.name != p.name][-20:] + [p]
            self.app.metrics.event('info', f'{p.name} joined as {p.role}.')
            threading.Thread(target=self._ping, args=(p,), daemon=True).start()
            if p.role == 'screen':
                threading.Thread(target=self._show, args=(p,), daemon=True).start()
            while not self._stop:
                h, data = pipe.recv()
                do = h.get('do')
                if do == 'pong':
                    p.clock.add(h['sent'], h['now'], time.monotonic())
                elif do == 'result':
                    q = p.waiting.get(h['id'])
                    if q:
                        q.put((h, data))
                elif do == 'motion' and p.role == 'tracker':
                    self.app.on_link_motion(p, h.get('motion'))
        except (OSError, ValueError, KeyError, struct.error) as e:
            if p is None:
                self.app.metrics.event('warning', f'A computer at {addr} could not join: {e}')
        finally:
            s.close()
            if p is None:
                with self.lock:
                    self.joining.remove(addr)
            if p in self.peers:
                self.peers.remove(p)
                self.app.metrics.event('warning', f'{p.name} left. Its work moves back to this computer.')
                if p.role == 'tracker':
                    self.app.on_link_motion(p, None)

    def _ping(self, p):
        while p in self.peers and not self._stop:
            try:
                p.pipe.send({'do': 'ping', 'sent': time.monotonic()})
            except OSError:
                return
            time.sleep(1)

    def _show(self, p):
        from .packed import Packer
        n, pk = 0, Packer(self.app.metrics, int(getattr(self.app, 'cfg', {'link': {'screen_mbps': 18}})['link']['screen_mbps'] * 1e6))
        self.app.hub.sinks.append(p)
        p.active, p.stop = True, lambda: None
        try:
            while p in self.peers and not self._stop:
                f = self.app.hub.wait(n, 0.5)
                if f:
                    n = f[0]
                    for data, key in pk.pack(f):
                        p.pipe.send({'do': 'frame', 'w': f[1], 'h': f[2], 'key': key, 't': f[3]}, data)
        except OSError:
            pass
        finally:
            if p in self.app.hub.sinks:
                self.app.hub.sinks.remove(p)

    def helper(self, kind):
        """The quickest healthy worker for a model, or None."""
        now = time.monotonic()
        w = [p for p in self.peers if p.role == 'worker' and p.bad_until < now and (p.trip.get(kind, 0) < SLOW or now - p.asked[kind] > 2)]  # a slow one gets another chance now and then
        return min(w, key=lambda p: p.trip.get(kind, 5), default=None)

    def status(self):
        return [p.status() for p in list(self.peers)]

    def stop(self):
        self._stop = True
        try:
            self.sock.shutdown(socket.SHUT_RDWR)  # wakes the thread that waits for callers
        except OSError:
            pass
        self.sock.close()
        for p in list(self.peers):
            p.pipe.close()


# ---- the other computers

def find(wait=5):
    """Listen for the main computer announcing itself."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(('', BEACON))
    s.settimeout(wait)
    try:
        while True:
            d, a = s.recvfrom(512)
            if d.startswith(MAGIC):
                return a[0], int(json.loads(d[4:])['port'])
    except (TimeoutError, ValueError, KeyError):
        return None
    finally:
        s.close()


def hardware():
    from .runtime import devices
    return [{'kind': d['kind'], 'name': d['name']} for d in devices()]


class Helper:
    """Base for the programs that join a main computer. Reconnects for as long as it runs."""
    role = 'worker'

    def __init__(self, host, port, code, name=None):
        self.host, self.port, self.code, self.name = host, port, code, name or socket.gethostname()
        self.pipe, self._stop, self.state = None, False, 'starting'

    def hello(self):
        return {'role': self.role, 'name': self.name, 'hardware': hardware()}

    def run(self):
        wait = 0.5
        while not self._stop:
            try:
                s = socket.create_connection((self.host, self.port), 5)
                self.pipe = Pipe(s, self.code, False)
                self.pipe.send(self.hello())
                self.pipe.recv()
                s.settimeout(6)
                self.state, wait = 'connected', 0.5
                self.joined()
                while not self._stop:
                    h, d = self.pipe.recv()
                    if h.get('do') == 'ping':
                        self.pipe.send({'do': 'pong', 'sent': h['sent'], 'now': time.monotonic()})
                    else:
                        self.on(h, d)
            except (OSError, ValueError, KeyError) as e:
                text = str(e) if isinstance(e, Broken) else f'No connection to {self.host}: {e}'
                if text != self.state:
                    print(text, flush=True)
                self.state = text
            finally:
                if self.pipe:
                    self.pipe.close()
                self.left()
            end = time.monotonic() + wait
            while time.monotonic() < end and not self._stop:
                time.sleep(0.05)
            wait = min(8, wait * 1.6)

    def joined(self):
        print('Connected.', flush=True)

    def left(self):
        pass

    def on(self, h, d):
        pass

    def stop(self):
        self._stop = True
        if self.pipe:
            self.pipe.close()


class Worker(Helper):
    """Lends this computer's NPU, graphics chip or CPU."""

    def __init__(self, *a, device='auto', limit=100, size='full', **k):
        super().__init__(*a, **k)
        from . import models
        from .choose import pick
        from .metrics import Metrics
        from .runtime import Model
        self.metrics, self.limit = Metrics(), limit
        self.device = pick(device, self.metrics)
        p = models.path
        self.models = {'pose': Model(p(f'pose_{size}', 'pose_landmarks_detector.tflite'), [0, 1, 3, 4], self.device), 'hand': Model(p('hand', 'hand_landmarks_detector.tflite'), None, self.device),
                       'face': Model(p('face', 'face_landmarks_detector.tflite'), None, self.device)}
        self.busy, self.jobs, self.q = [], 0, queue.SimpleQueue()
        threading.Thread(target=self._work, daemon=True).start()

    def on(self, h, d):
        if h.get('do') == 'run':
            self.q.put((self.pipe, h, bytes(d)))

    def _work(self):
        import cv2

        from .detect import _refine
        while True:
            pipe, h, d = self.q.get()
            now = time.monotonic()
            self.busy = [b for b in self.busy if now - b[0] < 1]
            try:
                m = self.models.get(h.get('model'))
                if m is None or sum(b[1] for b in self.busy) * 100 > self.limit:
                    pipe.send({'do': 'result', 'id': h['id'], 'error': 'busy' if m else 'unknown model'})
                    continue
                img = cv2.imdecode(np.frombuffer(d, np.uint8), cv2.IMREAD_COLOR)
                if img is None or img.shape[:2] != m.shape[1:3]:
                    pipe.send({'do': 'result', 'id': h['id'], 'error': 'bad picture'})
                    continue
                out = m.run(img[:, :, ::-1].astype(np.float32)[None] * (1 / 255))
                if h['model'] == 'pose':  # the heat map is large, so it is used here and not sent back
                    ld = out[0].copy()
                    q = ld[0].reshape(39, 5)
                    q[:, :2] = _refine(q[:, :2], out[2][0])
                    out = [ld, out[1], out[3]]
                pipe.send({'do': 'result', 'id': h['id'], 'shapes': [list(o.shape) for o in out]}, b''.join(np.ascontiguousarray(o, np.float32).tobytes() for o in out))
                self.jobs += 1
                self.busy.append((now, time.monotonic() - now))
            except (OSError, ValueError) as e:
                self.state = str(e)


class RemoteTracker(Helper):
    """Tracks this computer's own camera and sends only the movement."""
    role = 'tracker'

    def __init__(self, *a, cfg=None, inputs=(), device='auto', **k):
        super().__init__(*a, **k)
        from .config import Config
        from .engine import App
        c = Config(cfg)
        c.change({'avatar': 'off', 'window': False, 'mirror': False, 'port': 8775, 'tracking': {'device': device}, 'sources': [{'input': x} for x in inputs] or c['sources']}, save=False)
        self.app = App(c)
        self.app.on_mixed = self._send

    def run(self):
        self.app.start()
        super().run()

    def _send(self, m):
        if self.state == 'connected':
            d = m.message()
            d['joints'] = {k: [round(float(x), 4) for x in v] for k, v in m.joints.items()} if m.joints else None
            try:
                self.pipe.send({'do': 'motion', 'motion': d})
            except OSError:
                pass


class Screen(Helper):
    """Shows the main computer's finished picture here, as Spout2 and a raw stream."""
    role = 'screen'

    def __init__(self, *a, spout='Stream Avatar', port=9550, **k):
        super().__init__(*a, **k)
        from . import frames
        from .metrics import Metrics
        self.metrics = Metrics()
        self.hub = frames.Hub(self.metrics)
        self.hub.sinks = [frames.Spout(self.hub, spout), frames.RawStream(self.hub, port=port)]
        self.unpack = None

    def left(self):
        self.unpack = None

    def on(self, h, d):
        if h.get('do') == 'frame':
            from .packed import Unpacker
            if self.unpack is None:
                self.unpack = Unpacker()
            t = time.perf_counter()
            for px in self.unpack.unpack(d, h['w'], h['h']):
                self.hub.push(h['w'], h['h'], 0, px)
            self.metrics.time('unpack', (time.perf_counter() - t) * 1000)
