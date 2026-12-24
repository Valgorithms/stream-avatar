"""Pretend copies of the programs at the other end: VRChat, Virtual Motion Tracker inside SteamVR, and OBS."""
import socket
import sys
import threading
import time
from collections import deque

import numpy as np
from pythonosc.osc_bundle import OscBundle
from pythonosc.osc_message import OscMessage

from .. import quat as Q
from ..motion import world_turns
from ..outputs.vrchat import PARTS

NEAR = {j: words for j, _, words in PARTS}


class Listener:
    """Takes OSC on a port of its own, on this computer only."""

    def __init__(self):
        self.s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.s.bind(('127.0.0.1', 0))
        self.s.settimeout(0.2)
        self.port, self.packets, self.bad, self._stop = self.s.getsockname()[1], 0, 0, False
        self.times = deque(maxlen=20000)
        threading.Thread(target=self._run, name=type(self).__name__, daemon=True).start()

    def _run(self):
        while not self._stop:
            try:
                d = self.s.recv(65536)
            except (TimeoutError, socket.timeout):
                continue
            except OSError:
                return
            now = time.monotonic()
            self.packets += 1
            try:
                for m in self._open(OscBundle(d)) if OscBundle.dgram_is_bundle(d) else [OscMessage(d)]:
                    self.take(m.address, list(m), now)
            except Exception:  # whatever can't be read counts against the app
                self.bad += 1

    def _open(self, b):
        for x in b:
            if isinstance(x, OscBundle):
                yield from self._open(x)
            else:
                yield x

    def rate(self):
        """(messages of the busiest kind a second, longest pause in ms)"""
        t = list(self.times)
        if len(t) < 3:
            return 0.0, None
        return round((len(t) - 1) / max(1e-6, t[-1] - t[0]), 1), round(1000 * max(b - a for a, b in zip(t, t[1:])))

    def stop(self):
        self._stop = True
        self.s.close()


class VrChat(Listener):
    """What VRChat would make of it: trackers over OSC, lined up by the head, given to the nearest body part, forgotten after 10 seconds."""

    def __init__(self, world, in_vr):
        self.world, self.in_vr = world, in_vr
        self.trackers, self.head, self.face, self.axes, self.pressed, self.params, self.moved, self.off = {}, {}, None, {}, 0, {}, 0.0, {}
        super().__init__()

    def take(self, a, v, now):
        k = a.split('/')
        if a.startswith('/tracking/trackers/'):
            n, what = k[3], k[4]
            p = (self.head if n == 'head' else self.trackers.setdefault(int(n), {}))
            if len(v) != 3 or not all(np.isfinite(v)):
                raise ValueError(a)
            p[what], p['at'] = (np.array([-v[0], v[1], v[2]]) if what == 'position' else v), now
            if n in ('head', '1', '2') and what == 'position' and (n != 'head' or not self.trackers):
                self.times.append(now) if not self.times or now - self.times[-1] > 0.002 else None
            if self.in_vr and what == 'rotation' and n != 'head':
                self._check(int(n), now)
        elif a == '/tracking/face/v1':
            if len(v[0]) != 102:
                raise ValueError(a)
            self.face = v[0], now
        elif a.startswith('/input/'):
            if k[2] == 'Jump':
                self.pressed = int(v[0])
            else:
                self.axes[k[2]] = float(v[0])
                self.moved = max(self.moved, abs(float(v[0])))
        elif a.startswith('/avatar/parameters/'):
            self.params['/'.join(k[3:])] = v[0]
        else:
            raise ValueError(a)

    def _check(self, n, now):
        """How far a tracker lands from the body part it is nearest to, once VRChat has put the sent head on the real head."""
        p, h = self.trackers[n].get('position'), self.head
        if p is None or 'position' not in h or 'rotation' not in h:
            return
        truth = self.world.person.at(self.world.time(now))
        real = truth.joints['head']
        yaw = 2 * np.arctan2(*(lambda q: (q[1], q[3]))(Q.twist(world_turns(truth.bones)['head'], (0, 1, 0))[1]))
        d = yaw - np.radians(-h['rotation'][1])
        c, s = np.cos(d), np.sin(d)
        q = p - h['position']
        at = np.array([c * q[0] + s * q[2], q[1], c * q[2] - s * q[0]]) + real
        far = {j: float(np.linalg.norm(at - truth.joints[j])) for j in NEAR}
        j = min(far, key=far.get)
        self.off.setdefault(n, deque(maxlen=600)).append((j, far[j], now))

    def status(self, devices=()):
        """devices: body parts that real trackers in the pretend SteamVR already cover."""
        now, parts, twice = time.monotonic(), {}, []
        for n, t in sorted(self.trackers.items()):
            x = [(j, f) for j, f, at in self.off.get(n, ()) if now - at < 10]
            if now - t['at'] > 10 or not x:
                continue
            names = [j for j, _ in x]
            j = max(set(names), key=names.count)
            if j in parts or j in devices:
                twice.append(NEAR[j])
            parts[j] = {'tracker': n, 'off_cm': round(100 * float(np.median([f for i, f in x if i == j])), 1)}
        r, pause = self.rate()
        return {'heard': self.packets > 0, 'packets': self.packets, 'unreadable': self.bad, 'updates_a_second': r, 'longest_pause_ms': pause, 'body_parts': {NEAR[k]: v for k, v in parts.items()}, 'sent_twice': sorted(set(twice)),
                'face': self.face is not None and now - self.face[1] < 2, 'fingers': any(k.startswith('SA/F/') for k in self.params), 'fingers_enabled': bool(self.params.get('SA/Fingers/Enabled', False)),
                'still_walking': any(abs(v) > 0 for v in self.axes.values()) or bool(self.pressed), 'most_walking': round(self.moved, 2)}


class Vmt(Listener):
    """Virtual Motion Tracker: what the app sends turns up as devices in the pretend SteamVR."""

    def __init__(self, world):
        self.world, self.off, self.room, self.hands, self.skeleton, self.reset = world, {}, 0, {}, {}, False
        super().__init__()

    def take(self, a, v, now):
        if a in ('/VMT/Raw/Driver', '/VMT/Room/Unity'):
            i, kind, _, *x = v
            if len(x) != 7 or not all(np.isfinite(x)) or abs(np.linalg.norm(x[3:]) - 1) > 0.01:
                raise ValueError(a)
            raw = a.endswith('Driver')
            p, q = np.array(x[:3]), np.array(x[3:])
            if i == 1:
                self.times.append(now)
            if not raw:
                self.room += 1
            if self.world.vr:
                self.world.vr.ours[i] = (kind, p, q, now)
            if kind and raw and i <= len(PARTS):
                j = PARTS[i - 1][0]
                truth = self.world.person.at(self.world.time(now))
                self.off.setdefault(j, deque(maxlen=600)).append((float(np.linalg.norm(self.world.room.back(p)[0] - truth.joints[j])), now))
            elif not kind and i <= len(PARTS):
                self.off.pop(PARTS[i - 1][0], None)
        elif a == '/VMT/Skeleton/Scalar':
            self.hands[v[0], v[1]] = v[2]
        elif a == '/VMT/Skeleton/Unity':
            if len(v) != 9 or not (0 <= int(v[1]) < 31) or not all(np.isfinite(v[2:])) or abs(np.linalg.norm(v[5:9]) - 1) > 0.01:
                raise ValueError(a)
            self.skeleton[int(v[0]), int(v[1])] = (v[2:5], v[5:9])
        elif a == '/VMT/Reset':
            self.reset = True
        elif not a.startswith(('/VMT/Input/', '/VMT/Skeleton/')):
            raise ValueError(a)

    def status(self, devices=()):
        now, (r, pause) = time.monotonic(), self.rate()
        parts = {j: round(100 * float(np.median([f for f, _ in x])), 1) for j, x in list(self.off.items()) if x and now - x[-1][1] < 2}
        return {'heard': self.packets > 0, 'packets': self.packets, 'unreadable': self.bad, 'updates_a_second': r, 'longest_pause_ms': pause, 'needs_a_room_matrix': self.room > 0,
                'body_parts': {NEAR[j]: {'off_cm': v} for j, v in parts.items()}, 'sent_twice': [NEAR[j] for j in parts if j in devices], 'hands': bool(self.hands or self.skeleton), 'skeleton_bones': len(self.skeleton)}


class Obs:
    """Opens the raw stream the way an OBS Media Source does, and looks at what arrives."""

    def __init__(self, port):
        self.port, self._stop, self.frames, self.size, self.clear, self.state, self.times = port, False, 0, None, None, 'connecting', deque(maxlen=600)
        self._t = threading.Thread(target=self._run, name='pretend obs', daemon=True)
        self._t.start()

    def _run(self):
        import av
        while not self._stop:
            try:
                with av.open(f'tcp://127.0.0.1:{self.port}', format='nut', timeout=(5, 5)) as box:
                    self.state = 'receiving'
                    for f in box.decode(video=0):
                        if self._stop:
                            return
                        self.frames += 1
                        self.times.append(time.monotonic())
                        if self.frames % 15 == 1:
                            x = f.to_ndarray(format='bgra')
                            self.size, self.clear = (f.width, f.height), round(100 * float((x[..., 3] < 8).mean()))
            except Exception as e:
                self.state = f'waiting ({type(e).__name__})'
                time.sleep(0.3)

    def status(self):
        t = list(self.times)
        return {'state': self.state, 'frames': self.frames, 'pictures_a_second': round((len(t) - 1) / max(1e-6, t[-1] - t[0]), 1) if len(t) > 2 else 0.0, 'size': self.size, 'see_through_percent': self.clear}

    def stop(self):
        self._stop = True


class SpoutIn:
    """Receives Spout2 with the real library, as OBS's plugin does. Only Windows has it."""

    def __init__(self, name):
        self.name, self._stop, self.frames, self.size, self.clear, self.state, self.times = name, False, 0, None, None, 'starting', deque(maxlen=600)
        if sys.platform != 'win32':
            self.state = 'Spout2 is for Windows, so it can\'t be received here'
            return
        threading.Thread(target=self._run, name='pretend obs spout', daemon=True).start()

    def _run(self):
        try:
            import SpoutGL
            with SpoutGL.SpoutReceiver() as r:
                if not r.createOpenGL():
                    self.state = 'this computer has no OpenGL graphics driver, so Spout2 can\'t be received here'
                    return
                r.setReceiverName(self.name)
                buf = None
                self.state = 'waiting'
                while not self._stop:
                    ok = r.receiveImage(buf, 0x80E1, False, 0)
                    if r.isUpdated():
                        self.size = r.getSenderWidth(), r.getSenderHeight()
                        buf = bytearray(self.size[0] * self.size[1] * 4)
                        continue
                    if ok and buf and r.isFrameNew():
                        self.frames += 1
                        self.times.append(time.monotonic())
                        self.state = 'receiving'
                        if self.frames % 15 == 1:
                            self.clear = round(100 * float((np.frombuffer(bytes(buf), np.uint8)[3::4] < 8).mean()))
                    time.sleep(0.004)
                r.releaseReceiver()
                r.closeOpenGL()
        except Exception as e:
            self.state = f'could not receive: {type(e).__name__}: {str(e)[:120]}'

    status = Obs.status

    def stop(self):
        self._stop = True
