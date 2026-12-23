"""A video frame that is only converted where someone looks at it.

Decoded video arrives as brightness (Y) plus half-size colour planes. The trackers need small square
cut-outs, so those are cut straight from the planes and only the cut-out is turned into RGB.
"""
import cv2
import numpy as np

_FULL = np.clip((np.arange(256, dtype=np.float32) - 16) * 255 / 219, 0, 255).astype(np.uint8)
_CHROMA = np.clip((np.arange(256, dtype=np.float32) - 128) * 255 / 224 + 128, 0, 255).astype(np.uint8)


class Picture:
    __slots__ = ('rgb', 'y', 'u', 'v', 'uv', 'limited', 'w', 'h', 'keep')

    def __init__(self, rgb=None):
        self.rgb, self.y, self.u, self.v, self.uv, self.limited, self.keep = rgb, None, None, None, None, True, None
        if rgb is not None:
            self.h, self.w = rgb.shape[:2]

    @classmethod
    def from_av(cls, f):
        name = f.format.name
        if name not in ('yuv420p', 'yuvj420p', 'nv12'):
            return cls(f.to_ndarray(format='rgb24'))
        p, h, w = cls(), f.height, f.width

        def plane(i, hh, ww, ch=1):
            q = f.planes[i]
            a = np.frombuffer(q, np.uint8)[:q.line_size * hh].reshape(hh, q.line_size)
            return a[:, :ww] if ch == 1 else a[:, :ww * 2].reshape(hh, ww, 2)
        ch, cw = (h + 1) // 2, (w + 1) // 2
        p.y = plane(0, h, w)
        if name == 'nv12':
            p.uv = plane(1, ch, cw, 2)
        else:
            p.u, p.v = plane(1, ch, cw), plane(2, ch, cw)
        p.w, p.h, p.keep = w, h, f
        p.limited = name != 'yuvj420p' and int(getattr(f, 'color_range', 0) or 0) != 2
        return p

    def rotated(self, deg):
        if not deg:
            return self
        return Picture(np.ascontiguousarray(np.rot90(self.to_rgb(), -deg // 90)))

    def to_rgb(self):
        if self.rgb is not None:
            return self.rgb
        return self.cut(np.array([[1, 0, 0], [0, 1, 0]], np.float32), (self.w, self.h))

    def cut(self, m, size):
        """Cut-out of the given (width, height). m maps cut-out pixels to frame pixels."""
        flags = cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP
        if self.rgb is not None:
            return cv2.warpAffine(self.rgb, m, size, flags=flags)
        y = cv2.warpAffine(self.y, m, size, flags=flags)
        hm = np.array(m, np.float32) * 0.5
        if self.uv is not None:
            uv = cv2.warpAffine(np.ascontiguousarray(self.uv), hm, size, flags=flags, borderValue=(128, 128))
            u, v = uv[:, :, 0], uv[:, :, 1]
        else:
            u = cv2.warpAffine(self.u, hm, size, flags=flags, borderValue=128)
            v = cv2.warpAffine(self.v, hm, size, flags=flags, borderValue=128)
        if self.limited:
            y, u, v = cv2.LUT(y, _FULL), cv2.LUT(np.ascontiguousarray(u), _CHROMA), cv2.LUT(np.ascontiguousarray(v), _CHROMA)
        return cv2.cvtColor(cv2.merge((y, v, u)), cv2.COLOR_YCrCb2RGB)

    def thumb(self, n=64):
        """Tiny grey copy, for noticing movement and darkness. Averaging evens out camera noise."""
        src = self.y if self.rgb is None else self.rgb[:, :, 1]
        k = n / min(src.shape)
        return cv2.resize(src, None, fx=k, fy=k, interpolation=cv2.INTER_AREA) if k < 1 else src
