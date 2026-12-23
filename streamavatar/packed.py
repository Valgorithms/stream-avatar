"""The finished picture with its transparency, small enough for a home network.

H.264 has no transparency, so the picture goes on top and its transparency below it, as one taller
video. The graphics card's encoder is used when there is one; otherwise the CPU does it.
"""
import time
from fractions import Fraction

import numpy as np


class Packer:
    def __init__(self, metrics=None, bitrate=18_000_000):
        self.enc, self.size, self.metrics, self.rate, self.t0, self.last = None, None, metrics, bitrate, time.monotonic(), -1

    def _open(self, w, h):
        import av
        for name, opt in (('h264_nvenc', {'preset': 'p2', 'tune': 'ull', 'zerolatency': '1', 'delay': '0', 'rc': 'cbr'}), ('h264_amf', {'usage': 'ultralowlatency'}),
                          ('h264_qsv', {'preset': 'veryfast', 'async_depth': '1'}), ('libx264', {'preset': 'ultrafast', 'tune': 'zerolatency'})):
            try:
                c = av.CodecContext.create(name, 'w')
                c.width, c.height, c.pix_fmt = w, h, 'yuv420p'
                c.time_base, c.framerate, c.gop_size, c.bit_rate, c.max_b_frames = Fraction(1, 1000), 60, 60, self.rate, 0
                c.options = opt
                c.open()
                self.enc, self.name = c, name
                return
            except (av.error.FFmpegError, ValueError):
                continue
        raise RuntimeError('No H.264 encoder is available.')

    def pack(self, f):
        import av
        import cv2
        _, w, h, _, data = f
        if self.size != (w, h):
            self.size = (w, h)
            self._open(w // 2 * 2, h // 2 * 4)
        t = time.perf_counter()
        w2, h2 = w // 2 * 2, h // 2 * 2
        a = np.frombuffer(data, np.uint8).reshape(h, w, 4)[:h2, :w2]
        yuv = cv2.cvtColor(a, cv2.COLOR_BGRA2YUV_I420)
        fr = av.VideoFrame(w2, h2 * 2, 'yuv420p')
        planes = [np.frombuffer(p, np.uint8).reshape(p.height, p.line_size) for p in fr.planes]
        planes[0][:h2, :w2] = yuv[:h2]
        planes[0][h2:, :w2] = a[:, :, 3]
        c = yuv[h2:].reshape(2, h2 // 2, w2 // 2)
        for i in (0, 1):
            planes[i + 1][:h2 // 2, :w2 // 2] = c[i]
            planes[i + 1][h2 // 2:, :w2 // 2] = 128
        self.last = max(self.last + 1, int((time.monotonic() - self.t0) * 1000))
        fr.pts, fr.time_base = self.last, Fraction(1, 1000)
        out = [(bytes(p), p.is_keyframe) for p in self.enc.encode(fr)]
        if self.metrics:
            self.metrics.time('network picture', (time.perf_counter() - t) * 1000)
            self.metrics.count('network picture')
        return out


class Unpacker:
    def __init__(self):
        import av
        self.dec = av.CodecContext.create('h264', 'r')
        self.dec.flags |= 0x80000  # low delay
        self.dec.thread_type = 'SLICE'

    def unpack(self, data, w, h):
        import av
        import cv2
        out = []
        try:
            frames = self.dec.decode(av.Packet(bytes(data)))
        except av.error.FFmpegError:
            return out  # joined half way through; the next full picture fixes it
        for f in frames:
            w2, h2 = f.width, f.height // 2
            y, u, v = (np.frombuffer(p, np.uint8).reshape(-1, p.line_size) for p in f.planes)
            i420 = np.concatenate([y[:h2, :w2].reshape(-1), u[:h2 // 2, :w2 // 2].reshape(-1), v[:h2 // 2, :w2 // 2].reshape(-1)]).reshape(h2 * 3 // 2, w2)
            px = np.zeros((h, w, 4), np.uint8)
            px[:h2, :w2] = cv2.cvtColor(i420, cv2.COLOR_YUV2BGRA_I420)
            px[:h2, :w2, 3] = y[h2:h2 * 2, :w2]
            out.append(px.data.cast('B'))
        return out
