"""Speech to text on this computer. Silence costs nothing: only stretches with a voice in them reach the model."""
import base64
import hashlib
import io
import json
import os
import queue
import tarfile
import threading
import time
import urllib.request

import numpy as np

from .models import root

RATE = 16000
# Moonshine's English "tiny" model, from the maker's own package on npm. MIT licence.
PACK = 'https://registry.npmjs.org/@moonshine-ai/moonshine-js/-/moonshine-js-0.1.29.tgz'
SHA512 = 'Gx1B3mJcbM68ihSy/LyJEuEkGq7sYMqTb04zNdcIeidU0URVlSmXP0GyiQOTTAqDZQXlIC7k+bky+FdXk0UPlg=='
FILES = ('encoder_model.onnx', 'decoder_model_merged.onnx')


def fetch(folder):
    os.makedirs(folder, exist_ok=True)
    try:
        with urllib.request.urlopen(urllib.request.Request(PACK, headers={'User-Agent': 'stream-avatar'}), timeout=60) as r:
            b = r.read()
    except OSError as e:
        raise RuntimeError(f'Could not download the speech model ({e}). Check the internet connection.') from e
    if base64.b64encode(hashlib.sha512(b).digest()).decode() != SHA512:
        raise RuntimeError('The speech model that arrived is not the expected file, so it was not used.')
    with tarfile.open(fileobj=io.BytesIO(b)) as t:
        for f in FILES:
            with open(os.path.join(folder, f), 'wb') as o:
                o.write(t.extractfile(f'package/dist/model/tiny/quantized/{f}').read())


class Light:
    """Moonshine tiny: 28 MB, English, quick on any processor."""

    def __init__(self, threads=2):
        import onnxruntime as ort
        d = os.path.join(root(), 'models', 'moonshine-tiny')
        if not all(os.path.exists(os.path.join(d, f)) for f in FILES):
            fetch(d)
        o = ort.SessionOptions()
        o.intra_op_num_threads, o.inter_op_num_threads, o.log_severity_level = threads, 1, 3
        o.add_session_config_entry('session.intra_op.allow_spinning', '0')  # waiting threads must not burn the processor
        self.enc, self.dec = (ort.InferenceSession(os.path.join(d, f), o, providers=['CPUExecutionProvider']) for f in FILES)
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'plugins', 'tokens.json'), encoding='utf-8') as f:
            self.words = json.load(f)
        self.past = [i.name for i in self.dec.get_inputs() if i.name.startswith('past_key_values')]
        self.outs = [o.name for o in self.dec.get_outputs()]

    def __call__(self, x):
        if len(x) < RATE // 4:
            return ''
        h = self.enc.run(None, {'input_values': np.asarray(x, np.float32)[None]})[0]
        kv, tok, out = {n: np.zeros((0, 8, 1, 36), np.float32) for n in self.past}, 1, []
        for i in range(max(6, int(len(x) / RATE * 6.5))):
            r = dict(zip(self.outs, self.dec.run(None, {'input_ids': np.array([[tok]], np.int64), 'encoder_hidden_states': h, 'use_cache_branch': np.array([i > 0]), **kv})))
            tok = int(np.argmax(r['logits'][0, -1]))
            if tok == 2:
                break
            out.append(tok)
            for n in self.past:
                if i == 0 or 'decoder' in n:
                    kv[n] = r[n.replace('past_key_values', 'present')]
        return self.text(out)

    def text(self, ids):
        b = b''
        for i in ids:
            w = self.words[i] if 2 < i < len(self.words) else ''
            b += bytes([int(w[3:5], 16)]) if w.startswith('<0x') else w.replace('\u2581', ' ').encode()
        return b.decode('utf-8', 'replace').strip()


class Whisper:
    """Any Whisper model in OpenVINO format, on the NPU, a graphics chip or the processor. More exact, and heavier."""

    def __init__(self, folder, device='CPU', words=()):
        try:
            import openvino_genai as g
        except ImportError as e:
            raise RuntimeError('Whisper needs one more package. Run: .venv\\Scripts\\python -m pip install openvino-genai') from e
        if not os.path.isdir(folder):
            raise RuntimeError(f'There is no Whisper model in {folder}.')
        self.p = g.WhisperPipeline(folder, device)
        self.c = self.p.get_generation_config()
        if words:
            self.c.hotwords = ', '.join(words)

    def __call__(self, x):
        return str(self.p.generate(np.asarray(x, np.float32).tolist(), self.c)).strip()


class Cutter:
    """Cuts sound into stretches of speech. The level that counts as speech follows the room's noise."""

    def __init__(self, pause=0.6, longest=12.0):
        self.pause, self.longest = pause, longest
        self.floor, self.buf, self.quiet, self.talk, self.rest = 0.002, [], 0.0, 0.0, np.zeros(0, np.float32)
        self.pre = []

    def feed(self, x):
        """Returns the finished stretches in this piece of sound."""
        out, n = [], RATE // 50
        x = np.concatenate([self.rest, np.asarray(x, np.float32).ravel()])
        for i in range(0, len(x) - n + 1, n):
            w = x[i:i + n]
            v = float(np.sqrt(np.mean(w * w)))
            loud = v > max(0.0035, self.floor * 3.2)
            if not loud:
                self.floor += (v - self.floor) * (0.05 if v < self.floor else 0.01)
            elif self.talk > self.longest:
                self.floor *= 1.02  # steady noise, not a voice
            if self.buf:
                self.buf.append(w)
                self.talk += loud * 0.02
                self.quiet = 0.0 if loud else self.quiet + 0.02
                long = len(self.buf) * 0.02
                if self.quiet >= self.pause or long >= self.longest and self.quiet >= 0.08 or long >= self.longest + 4:
                    if self.talk >= 0.2:
                        out.append(np.concatenate(self.buf))
                    self.buf, self.quiet, self.talk, self.pre = [], 0.0, 0.0, []
            else:
                self.pre = (self.pre + [w])[-10:]
                if loud:
                    self.buf, self.talk = list(self.pre), 0.02
        self.rest = x[len(x) // n * n:]
        return out


class Listener:
    """Sound in, finished text out, on its own thread. When it can't keep up it skips the oldest stretch."""

    def __init__(self, make, on_text, metrics, waiting=3):
        self.on_text, self.metrics, self.cut, self.q, self._stop, self.state = on_text, metrics, Cutter(), queue.Queue(waiting), False, 'loading'
        self.make = make
        threading.Thread(target=self._run, name='speech', daemon=True).start()

    def feed(self, x):
        for s in self.cut.feed(x):
            if self.q.full():
                try:
                    self.q.get_nowait()
                    self.metrics.count('speech skipped')
                except queue.Empty:
                    pass
            self.q.put((time.monotonic(), s))

    def _run(self):
        try:
            model = self.make()
        except Exception as e:
            self.state = str(e).splitlines()[0][:200]
            self.metrics.event('error', f'Subtitles are off: {self.state}')
            return
        self.state = 'listening'
        while not self._stop:
            try:
                t, s = self.q.get(timeout=0.5)
            except queue.Empty:
                continue
            a = time.perf_counter()
            try:
                text = model(s)
            except Exception as e:
                self.metrics.event('warning', f'Speech could not be read: {type(e).__name__}')
                continue
            self.metrics.time('speech to text', (time.perf_counter() - a) * 1000)
            if text and not self._stop:
                self.on_text(text, t)

    def stop(self):
        self._stop = True
