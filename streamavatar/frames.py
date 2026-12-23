"""Finished pictures, drawn once and shared with every output.

Outputs: Spout2 (Windows, the default for OBS), a raw video stream any FFmpeg-based program can open
(OBS Media Source, no plugin), an optional virtual camera, and a low-rate preview for the control page.
"""
import socket
import sys
import threading
import time


class Hub:
    """Holds the newest frame. A slow output misses frames; it never slows the others."""

    def __init__(self, metrics):
        self.metrics, self.cond, self.frame, self.n, self.sinks = metrics, threading.Condition(), None, 0, []

    def push(self, w, h, t, data, drawn=None):
        """data: BGRA, top row first, straight alpha. t: when the camera frame behind it was taken."""
        with self.cond:
            self.n += 1
            self.frame = (self.n, w, h, t, data)
            self.cond.notify_all()
        self.metrics.count('frames out')
        if t:
            self.metrics.time('camera to picture', (time.monotonic() - t) * 1000)

    def wait(self, after, timeout=1.0):
        with self.cond:
            self.cond.wait_for(lambda: self.frame and self.frame[0] > after, timeout)
            f = self.frame
        return f if f and f[0] > after else None

    @property
    def wanted(self):
        """True when at least one output wants pictures, so the avatar is drawn only then."""
        return any(s.active for s in self.sinks)

    def status(self):
        return [s.status() for s in self.sinks]

    def stop(self):
        for s in self.sinks:
            s.stop()


class Spout:
    """Shares the picture with OBS's Spout2 Capture source. The program picks the name; OBS finds it by that name."""
    BGRA = 0x80E1

    def __init__(self, hub, name='Stream Avatar', lib=None):
        self.hub, self.name, self.state, self.active, self._stop, self.sent, self.lib = hub, name, 'starting', False, False, 0, lib
        if lib is None and sys.platform != 'win32':
            self.state = 'Spout2 works on Windows only'
            return
        self.active = True
        self._t = threading.Thread(target=self._run, name='spout', daemon=True)
        self._t.start()

    def _run(self):
        try:
            S = self.lib
            if S is None:
                import SpoutGL as S
            with S.SpoutSender() as out:  # everything for one sender stays on this thread, as OpenGL needs
                if not out.createOpenGL():
                    raise RuntimeError('Windows gave no graphics context')
                # Spout2 gives a second sender of the same name another one, and OBS would go on waiting for the first.
                end = time.monotonic() + 2
                while out.getSenderInfo(self.name) is not None and time.monotonic() < end and not self._stop:
                    time.sleep(0.05)
                if out.getSenderInfo(self.name) is not None:
                    self.hub.metrics.event('warning', f'Something else already shares a picture over Spout2 as "{self.name}", so this one is called "{self.name}_1" or similar. Pick that in OBS, or close the other program.')
                out.setSenderName(self.name)
                n = 0
                while not self._stop:
                    f = self.hub.wait(n, 0.5)
                    if not f:
                        continue
                    n, w, h, _, data = f
                    t = time.perf_counter()
                    if not out.sendImage(data, w, h, self.BGRA, False, 0):
                        self.state = 'Spout2 did not accept a frame'
                        self.hub.metrics.count('spout failures')
                        continue
                    self.sent += 1
                    self.state = 'sending'
                    self.hub.metrics.time('spout', (time.perf_counter() - t) * 1000)
                    self.hub.metrics.count('spout')
                out.releaseSender()
                out.closeOpenGL()
        except Exception as e:
            self.active, self.state = False, f'Spout2 is off: {e}'
            self.hub.metrics.event('error', self.state)

    def status(self):
        return {'output': 'Spout2', 'name': self.name, 'state': self.state, 'on': self.active, 'frames': self.sent}

    def stop(self):
        """Comes back once the name is free again, or after two seconds."""
        self._stop = True
        if self.active and threading.current_thread() is not self._t:
            self._t.join(2)


class RawStream:
    """Uncompressed BGRA video in a NUT container over TCP. In OBS: Media Source, input tcp://127.0.0.1:9550, format nut."""

    def __init__(self, hub, host='127.0.0.1', port=9550):
        self.hub, self.host, self.port, self.clients, self._stop, self.sent = hub, host, port, 0, False, 0
        self.error = ''
        self.sock = socket.socket()
        if sys.platform != 'win32':
            self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            self.sock.bind((host, port))
            self.sock.listen(4)
            threading.Thread(target=self._accept, name='raw stream', daemon=True).start()
        except OSError as e:
            self.error = f'Port {port} is taken: {e.strerror}'
            hub.metrics.event('error', self.error)

    @property
    def active(self):
        return self.clients > 0

    def _accept(self):
        while not self._stop:
            try:
                c, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(c,), name='raw stream client', daemon=True).start()

    def _serve(self, c):
        import av
        import numpy as np
        self.clients += 1
        c.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        c.settimeout(5)
        try:
            n = self.hub.n
            f = None
            while not f and not self._stop:
                f = self.hub.wait(n, 1.0)
            if not f:
                return
            from fractions import Fraction
            _, w, h, _, _ = f
            pipe = c.makefile('wb', buffering=0)
            box = av.open(pipe, 'w', format='nut')
            st = box.add_stream('rawvideo', rate=60)
            cc = st.codec_context
            cc.width, cc.height, cc.pix_fmt, cc.time_base = w, h, 'bgra', Fraction(1, 1000)
            t0, last = time.monotonic(), -1
            while f and not self._stop and (f[1], f[2]) == (w, h):  # a new size needs a new connection; OBS reconnects
                n = f[0]
                t = time.perf_counter()
                v = av.VideoFrame.from_ndarray(np.frombuffer(f[4], np.uint8).reshape(h, w, 4), format='bgra')
                v.pts = last = max(last + 1, int((time.monotonic() - t0) * 1000))
                v.time_base = Fraction(1, 1000)
                for p in st.encode(v):
                    box.mux(p)
                self.sent += 1
                self.hub.metrics.time('raw stream', (time.perf_counter() - t) * 1000)
                self.hub.metrics.count('raw stream')
                f = None
                while not f and not self._stop:
                    f = self.hub.wait(n, 1.0)
        except (OSError, av.error.FFmpegError):
            pass  # the viewer went away
        finally:
            self.clients -= 1
            c.close()

    def status(self):
        return {'output': 'Raw stream', 'address': f'tcp://{self.host}:{self.port}', 'state': self.error or (f'{self.clients} watching' if self.clients else 'waiting'), 'on': not self.error, 'frames': self.sent}

    def stop(self):
        self._stop = True
        try:
            self.sock.shutdown(socket.SHUT_RDWR)  # wakes the thread that waits for viewers
        except OSError:
            pass
        self.sock.close()


class Preview:
    """A small picture for the control page, made from the same frames only while the page asks for it."""

    def __init__(self, hub):
        self.hub, self.asked, self.n, self.jpg = hub, -1e9, 0, b''

    @property
    def active(self):
        return time.monotonic() - self.asked < 2

    def get(self, width=480):
        import cv2
        import numpy as np
        self.asked = time.monotonic()
        f = self.hub.frame
        if not f:
            return b''
        if f[0] != self.n:
            self.n = f[0]
            a = np.frombuffer(f[4], np.uint8).reshape(f[2], f[1], 4)
            k = max(1, round(f[1] / width))
            a = a[::k, ::k].astype(np.uint16)
            al = a[:, :, 3:]
            self.jpg = cv2.imencode('.jpg', ((a[:, :, :3] * al + (52, 44, 40) * (255 - al)) // 255).astype(np.uint8), [cv2.IMWRITE_JPEG_QUALITY, 80])[1].tobytes()
        return self.jpg

    def status(self):
        return {'output': 'Preview', 'state': 'on' if self.active else 'off', 'on': self.active, 'frames': 0}

    def stop(self):
        pass
