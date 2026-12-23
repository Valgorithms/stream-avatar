"""Video input: cameras, files, any network stream FFmpeg can read, web page links, and the screen.

Each stream is opened and decoded once, on its own thread. Only the newest frame is kept, so a slow
computer falls behind in frame rate and never in time. Dropped streams reconnect by themselves.
"""
import re
import socket
import threading
import time
import urllib.parse
from collections import deque

import numpy as np

from .picture import Picture

SCHEMES = ('rtsp', 'rtsps', 'rtmp', 'rtmps', 'http', 'https', 'udp', 'rtp', 'srt', 'tcp', 'hls', 'mms', 'ftp')
MEDIA_EXT = re.compile(r'\.(m3u8|mpd|mp4|webm|mkv|mov|avi|flv|ts|mjpe?g|ogv|m4v)$', re.I)


class SourceError(Exception):
    """A problem the person can act on, in plain words."""


def redact(text):
    """Hide a user name and password written inside an address."""
    return re.sub(r'(\w+://[^\s?"]+)\?[^\s"]+', r'\1?***', re.sub(r'(\w+://)[^/\s]+@', r'\1***@', str(text)))


def opens_port(spec):
    """True for an input that waits for others to send to this computer. Those have no code, so only the person may add one."""
    s = str(spec).strip().lower()
    host = re.match(r'\w+://([^/?]*)', s)
    return s.startswith(('listen:', 'udp:', 'rtp:')) or 'listen' in s.partition('?')[2] or bool(host and s.startswith('srt:') and host[1].startswith((':', '0.0.0.0', '[::]')))


def parse(spec):
    """Work out what kind of input a piece of text names: (kind, value, options)."""
    s = str(spec).strip()
    if not s:
        raise SourceError('No video source is set. Use a camera number, a file, or a stream address.')
    if re.fullmatch(r'\d+', s):
        return 'camera', int(s), {}
    m = re.fullmatch(r'camera:(\d+)', s, re.I)
    if m:
        return 'camera', int(m[1]), {}
    m = re.fullmatch(r'phone(?::([1-4]))?', s, re.I)
    if m:
        return 'phone', int(m[1] or 1), {}
    if s.lower() == 'screen' or s.lower().startswith('screen:'):
        parts = [int(x) for x in re.findall(r'-?\d+', s)]
        return 'screen', parts, {}
    m = re.fullmatch(r'listen:(rtmp|udp|tcp)(?::(\d+))?', s, re.I)
    if m:  # the app waits, and OBS or a phone app sends to it
        kind = m[1].lower()
        port = int(m[2] or {'rtmp': 1935, 'udp': 5600, 'tcp': 5601}[kind])
        if kind == 'rtmp':
            return 'url', f'rtmp://0.0.0.0:{port}/live/avatar', {'listen': '1'}
        if kind == 'udp':
            return 'url', f'udp://0.0.0.0:{port}', {'fifo_size': '200000', 'overrun_nonfatal': '1'}
        return 'url', f'tcp://0.0.0.0:{port}', {'listen': '1'}
    if s in ('sim:front', 'sim:side'):
        return 'sim', s[4:], {}
    m = re.match(r'([a-z][a-z0-9+.-]*)://', s, re.I)
    if m and m[1].lower() in SCHEMES:
        return 'url', s, {}
    if m and m[1].lower() != 'file':
        raise SourceError(f'"{m[1]}://" is not a kind of stream this can read.')
    return 'file', s[7:] if s.lower().startswith('file://') else s, {}


def looks_like_page(url):
    """A web page (YouTube, Twitch, Streamable...) as opposed to a direct stream."""
    p = urllib.parse.urlparse(url)
    if p.scheme not in ('http', 'https') or MEDIA_EXT.search(p.path):
        return False
    return bool(re.search(r'(youtube\.com|youtu\.be|twitch\.tv|streamable\.com|vimeo\.com|kick\.com|facebook\.com|tiktok\.com|x\.com|twitter\.com|dailymotion\.com)$', p.hostname or ''))


def resolve_page(url):
    """Ask yt-dlp for the video behind a page. Honours the site: private or paid video stays closed."""
    try:
        import yt_dlp
    except ImportError as e:
        raise SourceError('Reading web pages needs yt-dlp. Run setup again to install it.') from e
    try:
        with yt_dlp.YoutubeDL({'quiet': True, 'no_warnings': True, 'noplaylist': True, 'format': 'best[height<=720]/best'}) as y:
            info = y.extract_info(url, download=False)
    except Exception as e:
        raise SourceError(f'That page gave no video: {str(e).splitlines()[0][:160]}') from e
    return info['url'], {'headers': info.get('http_headers') or {}, 'live': bool(info.get('is_live'))}


class Frame:
    __slots__ = ('image', 't', 'n')

    def __init__(self, image, t, n):
        self.image, self.t, self.n = image, t, n


class Source:
    def __init__(self, spec, rotate=0, name='camera 1', loop=True, max_side=1280, on_audio=None, delay=0.0):
        self.spec, self.rotate, self.name, self.loop, self.max_side = spec, int(rotate) % 360, name, loop, max_side
        self.on_audio, self.delay = on_audio, delay
        self.kind, self.value, self.options = parse(spec)
        self.state, self.detail = 'starting', ''
        self.size, self.reconnects, self.decoded, self.finished = (0, 0), 0, 0, False
        self._times, self._latest, self._cond, self._stop = deque(maxlen=60), None, threading.Condition(), False
        self._thread = threading.Thread(target=self._run, name=f'video {name}', daemon=True)

    def start(self):
        self._thread.start()
        return self

    def stop(self):
        self._stop = True
        with self._cond:
            self._cond.notify_all()
        if self.options.get('listen') and self.state == 'waiting':
            try:  # knock on our own door, or it would wait there for ever and keep the port
                socket.create_connection(('127.0.0.1', urllib.parse.urlparse(self.value).port), 1).close()
            except OSError:
                pass
        self._thread.join(6)

    @property
    def fps(self):
        t = list(self._times)
        if len(t) < 2 or time.monotonic() - t[-1] > 2:
            return 0.0
        return (len(t) - 1) / max(1e-6, t[-1] - t[0])

    def wait(self, after=-1, timeout=1.0):
        """The newest frame that is later than frame number `after`, or None."""
        with self._cond:
            self._cond.wait_for(lambda: self._stop or (self._latest and self._latest.n > after), timeout)
            f = self._latest
        return f if f and f.n > after else None

    def status(self):
        return {'name': self.name, 'source': redact(self.spec), 'state': self.state, 'detail': self.detail,
                'fps': round(self.fps, 1), 'width': self.size[0], 'height': self.size[1], 'reconnects': self.reconnects}

    # ---- internals
    def _push(self, image):
        if not isinstance(image, Picture):
            image = Picture(image)
        if self.rotate:
            image = image.rotated(self.rotate)
        now = time.monotonic()
        self.size = (image.w, image.h)
        self.decoded += 1
        self._times.append(now)
        self.state, self.detail = 'live', ''
        with self._cond:
            self._latest = Frame(image, now - self.delay, self.decoded)
            self._cond.notify_all()

    def _run(self):
        wait = 0.5
        while not self._stop:
            before, t0 = self.decoded, time.monotonic()
            try:
                {'camera': self._camera, 'screen': self._screen, 'phone': self._phone, 'sim': self._sim}.get(self.kind, self._av)()
                if self.kind == 'file' and not self.loop:
                    self.state, self.finished = 'finished', True
                    return
                if self.kind == 'file':
                    continue
                why = 'The stream ended.'
            except SourceError as e:
                why = str(e)
                if self.kind == 'sim':
                    wait = 0.5
            except Exception as e:  # FFmpeg raises many kinds; the text is what helps
                why = explain(e, self)
                if why.startswith('No answer') and nobody_home(self.value):
                    why = 'Nothing is streaming at that address right now.'
            if self._stop:
                return
            if self.decoded > before and time.monotonic() - t0 > 5:
                wait = 0.5
            self.state, self.detail = 'reconnecting', why
            self.reconnects += 1
            end = time.monotonic() + wait
            while time.monotonic() < end and not self._stop:
                time.sleep(0.05)
            wait = min(8.0, wait * 1.7)

    def _camera(self):
        import sys

        import cv2
        backends = [cv2.CAP_MSMF, cv2.CAP_DSHOW] if sys.platform == 'win32' else [cv2.CAP_ANY]
        for b in backends:  # some webcams only answer on one of the two Windows camera systems
            cap = cv2.VideoCapture(self.value, b)
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            ok, img = cap.read() if cap.isOpened() else (False, None)
            if ok:
                break
            cap.release()
        else:
            raise SourceError(f'Camera {self.value} did not open. Another program may be using it, or the number may be different.')
        try:
            misses = 0
            while not self._stop:
                if ok:
                    self._push(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
                    misses = 0
                else:
                    misses += 1
                    if misses > 30:
                        raise SourceError('The camera stopped sending pictures.')
                    time.sleep(0.02)
                ok, img = cap.read()
        finally:
            cap.release()

    def _phone(self):
        import cv2

        from .phones import frames
        quiet = 0
        self.state, self.detail = 'waiting', 'Waiting for the phone. Scan the code on the control page with it.'
        for f in frames(self.value, lambda: self._stop):
            if f is None:
                quiet += 1
                if quiet > 3:
                    self.state, self.detail = 'waiting', 'The phone is not sending. Open its page again.'
                continue
            quiet = 0
            img = cv2.imdecode(np.frombuffer(f[0], np.uint8), cv2.IMREAD_COLOR)
            if img is not None and max(img.shape[:2]) <= 2000:
                self._push(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))

    def _sim(self):
        from . import sim
        if sim.WORLD is None:
            raise SourceError('This pretend camera works only during a simulation. Start one with "simulate".')
        try:
            sim.WORLD.webcam(self.value, self._push, lambda: self._stop)
        except OSError:
            raise SourceError('The pretend camera is unplugged.') from None

    def _screen(self):
        import mss
        with mss.mss() as grab:
            v = self.value
            if len(v) == 4:
                area = dict(left=v[0], top=v[1], width=v[2], height=v[3])
            else:
                i = v[0] if v else 1
                if not 1 <= i < len(grab.monitors):
                    raise SourceError(f'There is no screen {i}.')
                area = grab.monitors[i]
            while not self._stop:
                t = time.monotonic()
                shot = np.asarray(grab.grab(area))[:, :, 2::-1]
                self._push(self._fit(np.ascontiguousarray(shot)))
                time.sleep(max(0, 1 / 30 - (time.monotonic() - t)))

    def _fit(self, img):
        import cv2
        k = self.max_side / max(img.shape[:2])
        return img if k >= 1 else cv2.resize(img, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)

    def _av(self):
        import av
        url, opts, live = self.value, dict(self.options), self.kind == 'url'
        if self.kind == 'url' and looks_like_page(url):
            self.state, self.detail = 'connecting', 'Finding the video on that page.'
            url, extra = resolve_page(url)
            live = extra['live']
            opts['headers'] = ''.join(f'{k}: {v}\r\n' for k, v in extra['headers'].items())
        elif self.kind == 'url':
            p = urllib.parse.urlparse(url)
            live = not (p.scheme in ('http', 'https') and MEDIA_EXT.search(p.path) and not p.path.lower().endswith(('.m3u8', '.mjpg', '.mjpeg', '.ts')))
            if p.scheme in ('http', 'https'):
                opts.setdefault('user_agent', 'Mozilla/5.0 (video player)')  # some cameras refuse requests without one
        listening = 'listen' in opts
        if live:
            opts.update(fflags='nobuffer', flags='low_delay')
            opts.setdefault('probesize', '500000')
            opts.setdefault('analyzeduration', '700000')
        if url.startswith('rtsp'):
            opts['rtsp_transport'] = 'tcp'
        self.state = 'waiting' if listening else 'connecting'
        self.detail = 'Waiting for something to stream to this computer.' if listening else ''
        box = av.open(url, options=opts, timeout=(300.0, 10.0) if listening else (10.0, 6.0))
        try:
            if not box.streams.video:
                raise SourceError('That source has no picture in it.')
            st = box.streams.video[0]
            st.codec_context.thread_type = 'SLICE' if live else 'AUTO'  # frame threading would add delay
            audio = box.streams.audio[0] if self.on_audio and box.streams.audio else None
            start, first = time.monotonic(), None
            for packet in box.demux(*([st, audio] if audio else [st])):
                if self._stop:
                    return
                try:
                    frames = packet.decode()
                except av.error.InvalidDataError:
                    continue  # one damaged packet; the next key frame repairs the picture
                for f in frames:
                    if f.__class__.__name__ == 'AudioFrame':
                        self.on_audio(f)
                        continue
                    if not live and f.time is not None:  # play files at their own speed
                        first = f.time if first is None else first
                        d = start + (f.time - first) - time.monotonic()
                        while d > 0 and not self._stop:
                            time.sleep(min(d, 0.05))
                            d = start + (f.time - first) - time.monotonic()
                    self._push(Picture.from_av(f))
        finally:
            box.close()


def nobody_home(url):
    """FFmpeg on Windows doesn't notice a refused connection and waits its whole time. This asks once more, afterwards."""
    p = urllib.parse.urlparse(str(url))
    try:
        socket.create_connection((p.hostname, p.port or {'rtsp': 554, 'rtmp': 1935, 'https': 443}.get(p.scheme, 80)), 4).close()
    except ConnectionRefusedError:
        return True
    except (OSError, ValueError, TypeError):
        pass
    return False


def explain(e, src):
    """Turn an FFmpeg error into something a person can act on."""
    t = f'{type(e).__name__} {e}'.lower()
    where = 'that address'
    if 'timed out' in t or 'timeout' in t or 'exiterror' in t or 'immediate exit' in t:
        return f'No answer from {where}. Check that the camera or stream is on and on the same network.'
    if 'refused' in t:
        return f'Nothing is streaming at {where} right now.'
    if '401' in t or 'unauthorized' in t or '403' in t or 'forbidden' in t:
        return 'The stream wants a user name and password. Put them in the address, as in rtsp://name:password@camera/stream.'
    if '404' in t or 'not found' in t and src.kind != 'file':
        return f'The device answered, but there is no stream at {where}. Check the last part of the address.'
    if 'no such file' in t or 'filenotfound' in t:
        return 'That file is not there.'
    if 'invalid data' in t:
        return 'Something answered, but it is not video. The address may be a web page and not the stream itself.'
    return redact(str(e))[:200] or type(e).__name__
