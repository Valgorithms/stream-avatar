"""Mouth movement from sound: a microphone, the computer's own sound, a file, or a stream's soundtrack.

Compares the tone colour of the voice with samples of five vowels, and turns the match into the five
mouth shapes. It can be taught your own voice. Nothing is recorded or sent anywhere.
"""
import json
import os
import threading
import time
from collections import deque

import numpy as np

from .sources import redact

RATE = 16000
HOP = 320  # 20 ms
MOUTH = ('aa', 'ih', 'ou', 'ee', 'oh')
# Resonances of an average adult voice, in Hz: first, second, third.
SIZE, BANDS = 512, 26


def _bank():
    """Hearing-spaced frequency bands from 100 to 5000 Hz."""
    mel = lambda f: 2595 * np.log10(1 + f / 700)
    edge = 700 * (10 ** (np.linspace(mel(100), mel(5000), BANDS + 2) / 2595) - 1)
    f = np.fft.rfftfreq(SIZE, 1 / RATE)
    return np.stack([np.clip(np.minimum((f - a) / (b - a), (c - f) / (c - b)), 0, None) for a, b, c in zip(edge, edge[1:], edge[2:])])


BANK, WINDOW = _bank(), np.hamming(HOP + 80)


def colour(x):
    """The voice's tone colour: which bands are strong, with loudness and overall tilt taken out."""
    p = np.abs(np.fft.rfft(np.append(x[0], x[1:] - 0.97 * x[:-1]) * WINDOW, SIZE)) ** 2
    v = np.log(BANK @ p + 1e-9)
    v = np.maximum(v, v.max() - 9)  # below this is noise
    v = v - v.mean()
    k = np.array([0.25, 0.5, 0.25])  # evens out single harmonics of a high voice
    for _ in range(2):
        v = np.convolve(np.pad(v, 1, 'edge'), k, 'valid')
    return v / (np.linalg.norm(v) + 1e-9)


_VOICES = None


def voices():
    """Tone colours of each vowel from a dozen voices (tools/make_vowels.py makes the file)."""
    global _VOICES
    if _VOICES is None:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'vowels.json')) as f:
            _VOICES = {k: np.array(v) for k, v in json.load(f).items()}
    return _VOICES


class Ear:
    """Sound in, five mouth shapes out."""

    def __init__(self, gain=1.0, own=None):
        self.gain, self.buf, self.floor, self.peak = gain, np.zeros(0, np.float32), 1e-4, 0.02
        self.samples, self.teaching = dict(voices()), None
        for k, v in (own or {}).items():
            if k in MOUTH and len(v):
                self.samples[k] = np.array(v, float)
        self.shape, self.loud, self.sib = {k: 0.0 for k in MOUTH}, 0.0, 0.0
        self.track = deque(maxlen=400)  # (time, shapes, loudness)
        self.heard = 0.0

    def feed(self, x, t=None):
        """x: mono float samples at 16 kHz. t: time of the last sample."""
        t = time.monotonic() if t is None else t
        self.buf = np.concatenate([self.buf, np.asarray(x, np.float32) * self.gain])
        while len(self.buf) >= HOP + 80:
            w = self.buf[:HOP + 80]
            self.buf = self.buf[HOP:]
            self._step(w, t - len(self.buf) / RATE)
        if len(self.buf) > RATE:  # never fall behind
            self.buf = self.buf[-HOP:]

    def _step(self, w, t):
        rms = float(np.sqrt(np.mean(w * w)))
        self.floor += (rms - self.floor) * (0.05 if rms < self.floor else 0.002)
        self.peak = max(self.peak * 0.9985, rms, self.floor * 4, 0.004)
        open_ = np.clip((rms - self.floor * 2.2) / max(1e-6, self.peak * 0.7 - self.floor * 2.2), 0, 1) ** 0.6
        self.loud = float(open_)
        want = {k: 0.0 for k in MOUTH}
        if open_ > 0.04:
            self.heard = t
            cross = float(np.mean(np.abs(np.diff(np.signbit(w).astype(np.int8)))))
            if cross > 0.33:  # s, sh, f: teeth nearly together
                want['ih'] = 0.35 * open_
            else:
                c = colour(w)
                if self.teaching is not None and open_ > 0.35:
                    self.teaching.append(c)
                near = np.array([np.sort(self.samples[k] @ c)[-2:].mean() for k in MOUTH])
                p = np.exp((near - near.max()) * 14)
                want = {k: float(v) for k, v in zip(MOUTH, p / p.sum() * open_)}
        for k in MOUTH:
            v = self.shape[k]
            self.shape[k] = v + (want[k] - v) * (0.55 if want[k] > v else 0.38)
        self.track.append((t, dict(self.shape), self.loud))

    def at(self, t):
        """The mouth as it was at time t."""
        for x in reversed(list(self.track)):  # the sound thread adds to it meanwhile
            if x[0] <= t:
                return x[1] if t - x[0] < 0.25 else None
        return None


class Lips:
    def __init__(self, cfg, metrics, rigmesh_cfg=None):
        self.cfg, self.metrics, self.ear, self._stop, self.state = cfg, metrics, Ear(cfg['gain']), False, 'off'
        self.rigmesh_cfg = rigmesh_cfg
        self.mouth, self.weight, self.lag = deque(maxlen=240), 1.0, None
        self.kind, self.tap = cfg['input'].strip(), None  # tap: somebody else who wants the same sound
        if self.kind.lower() not in ('', 'off', 'stream'):
            threading.Thread(target=self._run, name='sound', daemon=True).start()
        elif self.kind.lower() == 'stream':
            self.state = 'waiting for a video stream with sound'
        self._re = None

    @property
    def on(self):
        return self.kind.lower() not in ('', 'off')

    def stop(self):
        self._stop = True

    def av_frame(self, f):
        """Sound that arrives inside a video stream."""
        import av
        if self._re is None:
            self._re = av.AudioResampler(format='flt', layout='mono', rate=RATE)
            self.state = 'listening'
        for r in self._re.resample(f):
            self._hear(r.to_ndarray().ravel())

    def _hear(self, x):
        self.ear.feed(x)
        if self.tap:
            self.tap(x)

    def _run(self):
        wait = 1.0
        while not self._stop:
            try:
                self._listen()
                if self._stop:
                    return
            except Exception as e:
                self.state = redact(f'No sound from "{self.kind}": {str(e)[:120] or type(e).__name__}')
                self.metrics.event('warning', self.state)
            time.sleep(wait)
            wait = min(10, wait * 1.5)

    def _listen_rigmesh(self, dev_id):
        from . import rigmesh_bridge

        if not dev_id:
            raise ValueError('Choose a Rigmesh audio device after "rigmesh:".')
        rcfg = {k: v for k, v in self.rigmesh_cfg.items() if k != 'on'} if self.rigmesh_cfg else None
        client = rigmesh_bridge.create_rigmesh_client(rcfg)
        if client is None:
            raise RuntimeError('Rigmesh is not running or not configured. Start Rigmesh or set RIGMESH_STATE_DIR.')
        opened, stream_id = False, None
        try:
            # In Rigmesh Node.php, audio-stream-open handles device IDs while bus:<id> is read directly.
            if not dev_id.startswith('bus:'):
                res = client.request('audio-stream-open', {
                    'device_id': dev_id,
                    'direction': 'read',
                    'codec': 's16le',
                    'sample_rate_hz': RATE,
                    'channels': 1,
                })
                opened = True
                hdr = getattr(res, 'header', None)
                if isinstance(hdr, dict) and isinstance(hdr.get('stream'), dict):
                    stream_id = hdr['stream'].get('stream_id')
            self.state = f'listening to rigmesh:{dev_id}'
            while not self._stop:
                frame = client.request('audio-read', {
                    'device_id': dev_id,
                    'frame_count': HOP,
                    'sample_rate_hz': RATE,
                    'channels': 1,
                    'codec': 's16le',
                })
                payload = getattr(frame, 'payload', b'') or b''
                n = len(payload) - (len(payload) % 2)
                if n <= 0:
                    time.sleep(0.005)
                    continue
                samples = np.frombuffer(payload[:n], dtype='<i2').astype(np.float32) / 32768.0
                self._hear(samples)
        finally:
            if opened:
                close_params = {'stream_id': stream_id} if stream_id is not None else {'device_id': dev_id}
                try:
                    client.request('audio-stream-close', close_params)
                except (OSError, RuntimeError, ValueError, PermissionError):
                    pass
            try:
                client.close()
            except OSError:
                pass

    def _listen(self):
        k = self.kind
        low = k.lower()
        if low.startswith('rigmesh:'):
            self._listen_rigmesh(k[len('rigmesh:'):].strip())
            return
        if low == 'mic' or low.startswith('mic:') or low == 'system':
            import soundcard as sc
            if low == 'system':
                dev = sc.get_microphone(sc.default_speaker().id, include_loopback=True)
            else:
                dev = sc.default_microphone() if low == 'mic' else sc.get_microphone(k[4:])
            with dev.recorder(samplerate=RATE, channels=1, blocksize=HOP) as rec:
                self.state = f'listening to {dev.name}'
                while not self._stop:
                    self._hear(rec.record(numframes=HOP)[:, 0])
            return
        import av
        with av.open(k, timeout=(10.0, 8.0) if '://' in k else None) as box:
            if not box.streams.audio:
                raise ValueError('there is no sound in it')
            self.state, start, first = 'listening', time.monotonic(), None
            for f in box.decode(audio=0):
                if self._stop:
                    return
                if '://' not in k and f.time is not None:
                    first = f.time if first is None else first
                    time.sleep(max(0, start + f.time - first - time.monotonic()))
                self.av_frame(f)
        self._re = None

    def apply(self, m, face_pixels):
        """Blend the heard mouth into a Motion. The camera wins when it sees the face well."""
        if not self.on:
            return m
        now = time.monotonic()
        s = self.ear.at(now - self.cfg['delay_ms'] / 1000) or {k: 0.0 for k in MOUTH}
        seen = m.live.get('face', 0.0) * float(np.clip((face_pixels - 38) / 22, 0, 1))
        want = {'audio': 1.0, 'camera': 0.0}.get(self.cfg['mix'], 1.0 - seen)
        self.weight += (want - self.weight) * 0.12
        w = self.weight
        jaw = m.arkit.get('jawOpen', 0.0)
        self.mouth.append((m.t, jaw))
        for k in MOUTH:
            m.expr[k] = m.expr.get(k, 0.0) * (1 - w) + s[k] * w
        if m.arkit:
            j = min(1.0, s['aa'] * 0.8 + s['oh'] * 0.6 + s['ee'] * 0.4 + s['ih'] * 0.2 + s['ou'] * 0.15)
            for k, v in (('jawOpen', j), ('mouthPucker', s['ou'] + s['oh'] * 0.4), ('mouthClose', 0.0)):
                m.arkit[k] = m.arkit.get(k, 0.0) * (1 - w) + min(1.0, v) * w
        return m

    def measure_delay(self):
        """How far the picture runs behind the sound, in ms, from jaw movement against loudness. None if unclear."""
        a, b = np.array([(t, l) for t, _, l in list(self.ear.track)]), np.array(list(self.mouth))
        if len(a) < 100 or len(b) < 60:
            return None
        g = np.arange(max(a[0, 0], b[0, 0]), min(a[-1, 0], b[-1, 0]), 0.02)
        if len(g) < 100:
            return None
        x, y = np.interp(g, a[:, 0], a[:, 1]), np.interp(g, b[:, 0], b[:, 1])
        if x.std() < 0.05 or y.std() < 0.02:
            return None
        x, y = (x - x.mean()) / x.std(), (y - y.mean()) / y.std()
        best = max(range(-15, 41), key=lambda k: float(np.mean(y[max(0, k):len(y) + min(0, k)] * x[max(0, -k):len(x) - max(0, k)])))
        k = best
        c = float(np.mean(y[max(0, k):len(y) + min(0, k)] * x[max(0, -k):len(x) - max(0, k)]))
        return round(k * 20) if c > 0.35 else None

    def teach(self, vowel, seconds=2.0):
        """Listen while you hold one vowel, and use your own voice for it from now on. Returns the samples to keep."""
        if vowel not in MOUTH:
            raise ValueError(f'The vowels are {", ".join(MOUTH)}.')
        if not self.on or self.state.startswith('No sound'):
            raise ValueError('Choose a microphone first.')
        self.ear.teaching = got = []
        time.sleep(seconds)
        self.ear.teaching = None
        if len(got) < 25:
            raise ValueError('Too quiet. Hold the sound a little louder for two seconds.')
        a = np.array(got[len(got) // 5: -len(got) // 5 or None])
        c = a.mean(0)
        c /= np.linalg.norm(c)
        if float(np.mean(a @ c)) < 0.9:
            raise ValueError('The sound changed on the way. Hold one steady vowel.')
        keep = [c.round(4).tolist(), *(x.round(4).tolist() for x in a[::max(1, len(a) // 6)][:6])]
        self.ear.samples[vowel] = np.array(keep)
        return {vowel: keep}

    def status(self):
        return {'input': redact(self.kind) or 'off', 'state': self.state, 'loudness': round(self.ear.loud, 2), 'share_of_mouth': round(self.weight, 2) if self.on else 0.0,
                'mouth': {k: round(v, 2) for k, v in self.ear.shape.items()}, 'delay_ms': self.cfg['delay_ms'], 'measured_delay_ms': self.measure_delay()}


def microphones():
    """Names to choose from: [(setting, name)]."""
    try:
        import soundcard as sc
        return [('mic:' + m.name, m.name) for m in sc.all_microphones()] + [('system', "This computer's own sound")]
    except Exception:
        return []
