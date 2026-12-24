"""Sharing the work between computers on your own network. One mechanism for every split:

  worker   lends its NPU, graphics chip or CPU: small cut-outs go over, tracking points come back
  tracker  has its own camera, tracks there, and sends only the movement (its video never leaves it)
  screen   receives the finished picture and offers it there as Spout2 or a raw stream

A lent chip is tried out before it gets real work, is used only while the whole trip fits, and hands its work
back in the middle of a picture when it goes quiet. `Peer.judge` decides.

The main computer listens only when "link" is on. Everything is encrypted with a key made from a
pairing code, so a device without the code can neither read nor send anything.
"""
import itertools
import json
import os
import queue
import re
import secrets
import select
import socket
import struct
import sys
import threading
import time
from collections import Counter, deque

import numpy as np
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from . import models, runtime
from .priority import Mark, full_speed

MAGIC = b'SAV1'
ASK = b'SAV?'
PORT, BEACON = 8766, 8767
LIMIT = 24 << 20
SLOW = 28  # ms for a whole picture, when nothing better is known; a helper that takes longer is no help
LATE = 0.08  # seconds before an answer is given up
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
        self.mark, self.wanted = None, False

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

    def prioritise(self, on):
        """Ask the network to pass this connection on first, or stop asking. Only what this side sends is marked."""
        if self.mark:
            self.mark.off()
        self.wanted, self.mark = bool(on), Mark(self.s) if on else None
        return self.priority()

    def priority(self):
        return 'off' if not self.wanted else 'marked' if self.mark.on else f'not possible: {self.mark.why}'

    def close(self):
        if self.mark:
            self.mark.off()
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


def ways_out():
    """(own address, address that reaches everybody there) for each network this computer is on. Left to itself, Windows
    sends a call to everybody through one adapter only, which may be a VPN's."""
    import ipaddress

    import psutil
    out = [('', '255.255.255.255')]
    try:
        up = {n for n, s in psutil.net_if_stats().items() if s.isup}
        for name, addresses in psutil.net_if_addrs().items():
            for a in addresses:
                if name in up and a.family == socket.AF_INET and a.netmask and not a.address.startswith(('127.', '169.254.')):
                    n = ipaddress.ip_network(f'{a.address}/{a.netmask}', strict=False)
                    if n.prefixlen < 31:
                        out.append((a.address, str(n.broadcast_address)))
    except (OSError, ValueError, psutil.Error):
        pass
    return out


def line(sock):
    """How this end of a connection reaches the network: {'kind': 'Wi-Fi', 'cable' or 'same computer', 'mbit'}."""
    import psutil
    try:
        me = sock.getsockname()[0].removeprefix('::ffff:')
        for name, addresses in psutil.net_if_addrs().items():
            if any(a.address.split('%')[0] == me for a in addresses):
                s = psutil.net_if_stats().get(name)
                kind = 'same computer' if me.startswith('127.') else 'Wi-Fi' if re.search(r'wi-?fi|wlan|wireless|^wl', name, re.I) else 'cable'
                return {'kind': kind, 'mbit': s.speed if s and kind != 'same computer' else 0}
    except (OSError, psutil.Error, AttributeError):
        pass
    return {'kind': 'unknown', 'mbit': 0}


def remembered(now):
    """line() with the quickest this computer's Wi-Fi has been, kept between starts. Laptops slip from 6 GHz to the slower 5 GHz."""
    if now['kind'] != 'Wi-Fi' or not now['mbit']:
        return now
    p, best = os.path.join(models.root(), 'wifi.json'), 0
    try:
        with open(p, encoding='utf-8') as f:
            best = int(json.load(f)['best_mbit'])
    except (OSError, ValueError, KeyError, TypeError):
        pass
    if now['mbit'] > best:
        best = now['mbit']
        try:
            with open(p, 'w', encoding='utf-8') as f:
                json.dump({'best_mbit': best}, f)
        except OSError:
            pass
    return {**now, 'best_mbit': best}


def middle(v, at=0.5):
    v = sorted(v)
    return v[min(len(v) - 1, int(len(v) * at))] if v else 0.0


def _open(d):
    """A cut-out that arrived, as RGB, or None."""
    import cv2
    try:
        p = cv2.imdecode(np.frombuffer(d, np.uint8), cv2.IMREAD_COLOR)
        return None if p is None else cv2.cvtColor(p, cv2.COLOR_BGR2RGB)
    except cv2.error:
        return None


def trial_pictures():
    """Made-up cut-outs that are as large to send as real ones from a webcam, 15 to 30 kB. Plain noise would be 85 kB, and make a good Wi-Fi look slow."""
    import cv2
    out = {}
    for k, n in {'pose': 256, 'face': 256, 'hand': 224}.items():
        r = np.random.default_rng(n)
        soft = cv2.resize(r.integers(40, 215, (n // 16, n // 16, 3), np.uint8), (n, n), interpolation=cv2.INTER_CUBIC).astype(np.float32)
        out[k] = np.clip(soft + cv2.GaussianBlur(r.normal(0, 9, (n, n, 3)).astype(np.float32), (0, 0), 1.0), 0, 255).astype(np.uint8)
    return out


class Peer:
    def __init__(self, pipe, info, addr):
        self.pipe, self.info, self.addr, self.clock = pipe, info, addr, Clock()
        self.name, self.role = str(info.get('name', addr))[:40], info.get('role')
        self.waiting, self.ids, self.trip, self.work, self.jobs, self.lost = {}, itertools.count(1), {}, {}, 0, 0
        self.fit, self.why, self.probe_at, self.fails, self.over, self.since = False, 'it is being tried out', 0.0, 0, None, 0.0
        self.pings, self.drops, self.power, self.line = deque(maxlen=60), deque(maxlen=50), None, line(pipe.s) if hasattr(pipe, 's') else {}
        self.lends = info.get('lends') or {}
        self.span, self.light, self.changed = None, False, 0.0
        self.stuck, self.done, self.net, self.there = None, Counter(), deque(maxlen=2000), 'unknown'

    def whole(self):
        """Milliseconds for one picture there and back: body, face and hands together. None before it was tried."""
        return self.span if self.span is not None else max(self.trip.values()) if 'pose' in self.trip else None

    def took(self, ms):
        """The tracker says how long a whole picture really took."""
        if self.fit:
            self.span = ms if self.span is None else self.span * 0.95 + min(ms, 200) * 0.05

    def heard(self):
        """Anything that arrives shows that the network has caught up, since everything stays in order."""
        self.stuck = None

    def late(self):
        """An answer is overdue. Wi-Fi stands still now and then, so this computer does the work until the next message comes in.
        The chip loses the work when that goes on for a second, or keeps happening."""
        now = time.monotonic()
        if self.stuck is None:
            self.stuck = now
            self.lost += 1
            self.drops.append(now)
        if self.fit and now - self.stuck > 1:
            self.drop('it stopped answering')
        elif self.fit and sum(t > max(self.since, now - 10) for t in self.drops) >= 6:
            self.drop('too many answers come late')

    def drop(self, why):
        """Take the work back. The chip is tried again soon, and later each time that fails."""
        self.fit, self.why, self.over, self.span = False, why, None, None
        self.fails += 1
        self.probe_at = time.monotonic() + min(30, 2 ** (self.fails - 1))

    def probe(self, size='full'):
        """Try the chip on made-up cut-outs, while real tracking stays here."""
        pic = trial_pictures()
        got, all_ = {k: [] for k in pic}, []
        for i in range(6):  # the first ones may wait for the chip to wake up, so the middle counts
            ts = [threading.Thread(target=lambda k: got[k].append(self._timed(k, pic[k], size)), args=(k,)) for k in ('pose', 'face', 'hand', *(() if self.light else ('hand',)))]
            t = time.monotonic()
            [x.start() for x in ts]
            [x.join() for x in ts]
            all_.append((time.monotonic() - t) * 1000)
        if any(x is None for v in got.values() for x in v[len(v) // 3:]):
            return False
        self.trip, self.span = {k: middle([x for x in v if x is not None]) for k, v in got.items()}, middle(all_[2:])
        return True

    def _timed(self, kind, pic, size):
        t = time.monotonic()
        try:
            self.ask(kind, pic, 1.0, size, True)
        except (OSError, ValueError):
            return None
        return (time.monotonic() - t) * 1000

    def judge(self, room, metrics, size='full'):
        """Once a second. room: (most milliseconds a whole picture may take, why not more)."""
        now, (most, reason) = time.monotonic(), room
        if self.stuck is not None:
            self.late()
        if self.fit:
            w = self.whole()
            if self.light and now - self.changed > 60 and w + 1.5 * self.work.get('hand', 3) < most * 0.85:
                self.light, self.changed = False, now
            if w <= most * 1.15:
                self.over = None
                if self.fails and now - self.since > 60:
                    self.fails = 0
                return
            self.over = now if self.over is None else self.over
            if now - self.over >= 2 and not self.light and most > 0:  # first try with one hand less in each picture
                self.light, self.changed, self.over = True, now, None
                return
            if now - self.over >= 2 or most <= 0:
                self.drop(reason if most <= 0 else f'a picture takes {w:.0f} ms there and back, and {reason}')
                metrics.event('info', f'Tracking moved back from {self.name}: {self.why}.')
            return
        if now < self.probe_at:
            return
        if most <= 0:
            self.why = reason
            return
        self.light = False
        ok = self.probe(size)
        if ok and most < self.whole() <= 1.35 * most:  # one hand less saves no more than that
            self.light, self.changed = True, now
            ok = self.probe(size)
        if not ok:
            was, seen = self.why, self.fails
            self.drop('it does not answer in time')
            if was != self.why or not seen:
                metrics.event('warning', f"{self.name}'s chip is not used: {self.why}.")
        elif self.whole() > most:
            text = f'a picture takes {self.whole():.0f} ms there and back, and {reason}'
            if self.why.split(' ms ')[-1] != text.split(' ms ')[-1]:
                metrics.event('info', f"{self.name}'s chip is not used: {text}.")
            self.drop(text)
        else:
            self.fit, self.why, self.over, self.since = True, '', None, now
            metrics.event('info', f"Tracking runs on {self.name}'s {self.lends.get('kind') or 'chip'} now ({self.whole():.0f} ms a picture there and back).")

    def ask(self, kind, crop, timeout=None, size='full', trying=False):
        """Have the other computer run a model on one cut-out. Raises when it takes too long."""
        import cv2
        if self.stuck is not None and not trying:
            self.late()
            raise Broken('the network is catching up')
        t = time.monotonic()
        timeout = timeout or min(LATE, max(0.02, 2.5 * self.trip.get(kind, 20) / 1000))
        ok, j = cv2.imencode('.jpg', cv2.cvtColor(np.ascontiguousarray(crop), cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 92, cv2.IMWRITE_JPEG_SAMPLING_FACTOR, cv2.IMWRITE_JPEG_SAMPLING_FACTOR_444])
        i, q = next(self.ids), queue.SimpleQueue()
        self.waiting[i] = q
        try:
            self.pipe.send({'do': 'run', 'id': i, 'model': kind, 'size': size}, j)
            head, data = q.get(timeout=timeout)
        except (queue.Empty, OSError) as e:
            if not trying:
                self.late()
            raise Broken('too slow') from e
        finally:
            self.waiting.pop(i, None)
        if 'error' in head:
            if self.fit and not trying:
                self.drop('it is at the limit set there' if head['error'] == 'busy' else head['error'])
            raise Broken(head['error'])
        out, at = [], 0
        for shape in head['shapes']:
            n = int(np.prod(shape))
            out.append(np.frombuffer(data, np.float32, n, at).reshape(shape))
            at += n * 4
        ms = (time.monotonic() - t) * 1000
        if 'ms' in head:
            self.work[kind] = self.work.get(kind, head['ms']) * 0.9 + float(head['ms']) * 0.1
        if not trying:
            self.trip[kind] = self.trip.get(kind, ms) * 0.9 + ms * 0.1
            self.jobs += 1
            self.done[kind] += 1
            if 'all' in head:
                self.net.append(ms - float(head['all']))
        return out

    def network(self):
        """Round trips of small messages: the best, the usual, and what one in twenty takes at least. Milliseconds."""
        v = [x * 1000 for x in self.pings]
        lately = [t for t in self.drops if time.monotonic() - t < 300]
        return {'best_ms': round(min(v, default=0), 1), 'usual_ms': round(middle(v), 1), 'often_ms': round(middle(v, 0.95), 1), 'measured': len(v), 'late_answers_in_5_minutes': len(lately), 'priority_here': self.pipe.priority() if self.pipe else 'off', 'priority_there': self.there,
                'here': self.line.get('kind', 'unknown'), 'there': (self.info.get('line') or {}).get('kind', 'unknown'), 'mbit_here': self.line.get('mbit', 0), 'mbit_there': (self.info.get('line') or {}).get('mbit', 0), 'best_mbit_there': (self.info.get('line') or {}).get('best_mbit', 0)}

    def lending(self):
        if self.role != 'worker':
            return {}
        w = self.whole()
        return {'lends': {k: self.lends.get(k) for k in ('kind', 'name')}, 'in_use': self.fit, 'why_not': self.why, 'whole_picture_ms': round(w, 1) if w else None, 'hands_take_turns': self.light, 'chip_ms': {k: round(v, 1) for k, v in self.work.items()},
                'on_battery': (self.power or {}).get('on_battery'), 'battery_percent': (self.power or {}).get('percent')}

    def status(self):
        return {'name': self.name, 'role': self.role, 'address': self.addr, 'hardware': self.info.get('hardware'), 'round_trip_ms': {k: round(v, 1) for k, v in self.trip.items()},
                'network_ms': round(self.clock.rtt * 1000, 1), 'network': self.network(), **self.lending(), 'jobs': self.jobs, 'lost': self.lost, 'sent_mb': round(self.pipe.sent / 1e6, 1), 'received_mb': round(self.pipe.received / 1e6, 1)}


class LinkServer:
    """Runs on the main computer."""

    def __init__(self, app, port, code, host='0.0.0.0'):
        self.app, self.code, self.port, self.peers, self._stop, self.fails = app, code, port, [], False, {}
        self.joining, self.lock, self.known = [], threading.Lock(), []  # known: everybody who joined, for hiding their names in reports
        self.sock = socket.create_server((host, port), backlog=8)
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self._accept, name='link', daemon=True).start()
        if host != '127.0.0.1':
            threading.Thread(target=self._beacon, name='link beacon', daemon=True).start()
            threading.Thread(target=self._here, name='link answers', daemon=True).start()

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

    def _here(self):
        """Answers a helper that asks where the main computer is, with what the beacon says to everybody anyway."""
        text = MAGIC + json.dumps({'name': socket.gethostname(), 'port': self.port}).encode()
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.bind(('', self.port))
                s.settimeout(1)
                while not self._stop:
                    try:
                        d, a = s.recvfrom(64)
                        if d == ASK:
                            s.sendto(text, a)
                    except OSError:  # nobody asked, or whoever did is gone
                        pass
        except OSError:  # something else has the port: the beacon is still there
            pass

    def _beacon(self):
        text = MAGIC + json.dumps({'name': socket.gethostname(), 'port': self.port}).encode()
        while not self._stop:
            for here, to in ways_out():
                try:
                    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as b:
                        b.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                        b.bind((here, 0))
                        b.sendto(text, (to, BEACON))
                except OSError:  # an adapter with nothing plugged in
                    pass
            time.sleep(2)

    def _serve(self, s, addr):
        p = None
        try:
            pipe = Pipe(s, self.code, True)
            info, _ = pipe.recv()
            if info.get('role') not in ('worker', 'tracker', 'screen'):
                raise Broken('unknown role')
            first = bool(getattr(self.app, 'cfg', {'link': {}})['link'].get('priority', True))
            pipe.send({'ok': True, 'priority': first})
            pipe.prioritise(first)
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
            if p.role == 'worker':
                threading.Thread(target=self._judge, args=(p,), daemon=True).start()
            if p.role == 'screen':
                threading.Thread(target=self._show, args=(p,), daemon=True).start()
            while not self._stop:
                h, data = pipe.recv()
                do = h.get('do')
                p.heard()
                if do == 'priority':
                    p.there = str(h.get('now'))[:160]
                elif do == 'pong':
                    now = time.monotonic()
                    p.clock.add(h['sent'], h['now'], now)
                    p.pings.append(now - h['sent'])
                    p.power = h.get('power') or p.power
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
                p.fit = False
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

    def _judge(self, p):
        """Decides whether a lent chip gets the work. The app says how long a whole picture may take."""
        while p in self.peers and not self._stop:
            room = getattr(self.app, 'lend_room', lambda: (SLOW, f'more than {SLOW} ms is too long'))
            p.judge(room(), self.app.metrics, getattr(self.app, 'body_model', 'full'))
            time.sleep(1 if p.fit else 0.25)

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
        """The lent chip that gets the work, or None. An NPU before anything else, then the quickest."""
        w = [p for p in list(self.peers) if p.role == 'worker' and p.fit]
        return min(w, key=lambda p: (p.lends.get('kind') != 'NPU', p.whole()), default=None)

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

def find(wait=5, listen=True):
    """(address, port) of the main computer. Asks for it on every network, since a firewall lets the answer to a question in.
    listen: also wait for its own calls, for which this computer's firewall may need your permission."""
    ears, asks = [], []
    if listen:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        ears.append(s)
        try:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind(('', BEACON))
        except OSError:
            ears.pop().close()
    for here, to in ways_out():
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            s.bind((here, 0))
            asks.append((s, to))
        except OSError:
            s.close()
    end, again = time.monotonic() + wait, 0.0
    try:
        while (now := time.monotonic()) < end:
            if now >= again:
                again = now + 1
                for s, to in asks:
                    try:
                        s.sendto(ASK, (to, PORT))
                    except OSError:
                        pass
            for s in select.select(ears + [s for s, _ in asks], [], [], min(0.25, end - now))[0]:
                try:
                    d, a = s.recvfrom(512)
                    if d.startswith(MAGIC):
                        return a[0], int(json.loads(d[4:])['port'])
                except (OSError, ValueError, KeyError, TypeError):  # not the main computer, or nobody at that address
                    pass
        return None
    finally:
        [s.close() for s in ears + [s for s, _ in asks]]


def hardware():
    return [{'kind': d['kind'], 'name': d['name']} for d in runtime.devices()]


def power():
    """Whether this computer runs on its battery, or None when it has none."""
    import psutil
    try:
        b = psutil.sensors_battery()
    except (AttributeError, OSError, RuntimeError):
        return None
    return {'on_battery': not b.power_plugged, 'percent': round(b.percent)} if b else None


def stay_awake(on):
    """Ask Windows not to fall asleep by itself while this program works for the other computer. Closing the lid still does it."""
    if sys.platform == 'win32':
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000001 if on else 0x80000000)


def paired():
    """What the last successful pairing on this computer was, so nobody has to type the code again."""
    try:
        with open(os.path.join(models.root(), 'paired.json'), encoding='utf-8') as f:
            d = json.load(f)
        return {'host': str(d['host']), 'port': int(d['port']), 'code': str(d['code'])}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def remember(host, port, code):
    p = os.path.join(models.root(), 'paired.json')
    try:
        with open(p + '.new', 'w', encoding='utf-8') as f:
            json.dump({'host': host, 'port': port, 'code': code}, f)
        os.chmod(p + '.new', 0o600)
        os.replace(p + '.new', p)
    except OSError:
        pass


class Helper:
    """Base for the programs that join a main computer. Reconnects for as long as it runs.

    Without a host it looks for the main computer, also again when that got a new address. keep: remember the pairing.
    once: seconds to wait for the main computer; the program ends when that has gone again."""
    role, listen = 'worker', True

    def __init__(self, host, port, code, name=None, keep=False, once=None):
        self.host, self.port, self.code, self.name = host, port or PORT, code, name or socket.gethostname()
        self.pipe, self._stop, self.state, self.look, self.keep, self.last = None, False, 'starting', not host, keep, None
        self.once = once
        old = paired() if self.look else None
        if old and clean(old['code']) == clean(code):
            self.host, self.port = old['host'], old['port']

    def hello(self):
        return {'role': self.role, 'name': self.name, 'hardware': hardware(), 'line': remembered(line(self.pipe.s))}

    def _find(self):
        f = find(2.5, self.listen)
        if f:
            if f[0] != self.host:
                print(f'Found the main computer at {f[0]}.', flush=True)
            self.host, self.port = f
        elif not self.host:
            raise Broken('Waiting for the main computer. It has to run Stream Avatar with "Let my other computers join" ticked.')

    def run(self):
        wait, start = 0.5, time.monotonic()
        full_speed()
        while not self._stop:
            in_ = False
            try:
                if self.look and (not self.host or self.state not in ('starting', 'connected')):
                    self._find()
                s = socket.create_connection((self.host, self.port), 5)
                self.pipe = Pipe(s, self.code, False)
                self.pipe.send(self.hello())
                first = self.pipe.recv()[0].get('priority')
                in_ = True
                s.settimeout(6)
                self.state, wait = 'connected', 0.5
                if self.keep:
                    remember(self.host, self.port, self.code)
                stay_awake(True)
                self.joined()
                if first is not None:  # an older main computer doesn't say
                    self.pipe.send({'do': 'priority', 'now': self.pipe.prioritise(first)})
                n = 0
                while not self._stop:
                    h, d = self.pipe.recv()
                    if h.get('do') == 'ping':
                        n = n + 1
                        self.pipe.send({'do': 'pong', 'sent': h['sent'], 'now': time.monotonic(), **({'power': power()} if n % 20 == 1 else {})})
                    elif h.get('do') == 'priority':
                        self.pipe.send({'do': 'priority', 'now': self.pipe.prioritise(h.get('on'))})
                    else:
                        self.on(h, d)
            except (OSError, ValueError, KeyError) as e:
                text = str(e) if isinstance(e, Broken) else f'No connection to {self.host}: {e}'
                if isinstance(e, Broken) and self.host and not in_ and 'hung up' in text:
                    text = 'The main computer refused. Check the pairing code on its control page, and start again with --code.'
                if text != self.state:
                    print(text, flush=True)
                self.state = text
            finally:
                if self.pipe:
                    self.pipe.close()
                if in_:
                    stay_awake(False)
                self.left()
            if self.once and (in_ or time.monotonic() - start > self.once):
                print('The test is over.' if in_ else 'The main computer did not turn up.', flush=True)
                return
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
        from .choose import pick
        from .metrics import Metrics
        from .runtime import Model
        self.metrics, self.limit = Metrics(), limit
        self.device = pick(device, self.metrics)
        p = models.path
        self.models = {f'pose {size}': Model(p(f'pose_{size}', 'pose_landmarks_detector.tflite'), [0, 1, 3, 4], self.device), 'hand': Model(p('hand', 'hand_landmarks_detector.tflite'), None, self.device),
                       'face': Model(p('face', 'face_landmarks_detector.tflite'), None, self.device)}
        self.size = size
        self.busy, self.jobs, self.q, self.out = [], 0, queue.SimpleQueue(), queue.SimpleQueue()
        threading.Thread(target=self._work, name='chip', daemon=True).start()
        threading.Thread(target=self._answer, name='answers', daemon=True).start()

    def hello(self):
        d = next((x for x in runtime.devices() if x['id'] == self.device), {'kind': self.device, 'name': self.device})
        return {**super().hello(), 'lends': {'kind': d['kind'], 'name': d['name']}}

    def _model(self, h):
        """The model asked for. Another size of body model is fetched the first time the main computer wants it."""
        k = h.get('model')
        if k != 'pose':
            return self.models.get(k)
        size = h.get('size', self.size)
        if size not in ('lite', 'full', 'heavy'):
            return None
        if f'pose {size}' not in self.models:
            self.models[f'pose {size}'] = runtime.Model(models.path(f'pose_{size}', 'pose_landmarks_detector.tflite'), [0, 1, 3, 4], self.device)
        return self.models[f'pose {size}']

    # Pictures are opened here, run on the chip in _work and sent back in _answer, so that the chip never waits for the other two.
    def on(self, h, d):
        if h.get('do') == 'run':
            t = time.monotonic()
            self.q.put((self.pipe, h, _open(d), t))

    def _work(self):
        while True:
            pipe, h, img, came = self.q.get()
            now = time.monotonic()
            self.busy = [b for b in self.busy if now - b[0] < 1]
            try:
                m = self._model(h)
                if m is None or sum(b[1] for b in self.busy) * 100 > self.limit:
                    self.out.put((pipe, h, 'busy' if m else 'unknown model', came, 0))
                    continue
                if img is None or img.shape[:2] != m.shape[1:3]:
                    self.out.put((pipe, h, 'bad picture', came, 0))
                    continue
                out = [np.array(o, np.float32) for o in m.picture(img)]  # a copy: the next run writes over the model's own
                self.jobs += 1
                self.busy.append((now, time.monotonic() - now))
                self.out.put((pipe, h, out, came, time.monotonic() - now))
            except (OSError, ValueError, RuntimeError) as e:
                self.out.put((pipe, h, f'its chip failed: {str(e).splitlines()[0][:100] if str(e) else type(e).__name__}', came, 0))

    def _answer(self):
        from .detect import _refine
        while True:
            pipe, h, out, came, took = self.out.get()
            try:
                if isinstance(out, str):
                    pipe.send({'do': 'result', 'id': h.get('id'), 'error': out})
                    continue
                if h['model'] == 'pose':  # the heat map is large, so it is used here and not sent back
                    q = out[0][0].reshape(39, 5)
                    q[:, :2] = _refine(q[:, :2], out[2][0])
                    out = [out[0], out[1], out[3]]
                pipe.send({'do': 'result', 'id': h['id'], 'shapes': [list(o.shape) for o in out], 'ms': round(took * 1000, 2), 'all': round((time.monotonic() - came) * 1000, 2)}, b''.join(o.tobytes() for o in out))
            except (OSError, ValueError):
                pass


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
