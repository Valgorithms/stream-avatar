"""Finds a person's body, face and hands in a picture.

Uses Google's BlazePose, hand and face models, with this app's own tracking around them: the slow
person finder runs only when nobody is being followed, face and hands are cut out using the body, and
every model sees a small square cut from the full-resolution frame.
"""
import time

import cv2
import numpy as np

from . import models
from .runtime import Model

FACE_NAMES = ('_neutral browDownLeft browDownRight browInnerUp browOuterUpLeft browOuterUpRight cheekPuff cheekSquintLeft cheekSquintRight '
              'eyeBlinkLeft eyeBlinkRight eyeLookDownLeft eyeLookDownRight eyeLookInLeft eyeLookInRight eyeLookOutLeft eyeLookOutRight eyeLookUpLeft eyeLookUpRight '
              'eyeSquintLeft eyeSquintRight eyeWideLeft eyeWideRight jawForward jawLeft jawOpen jawRight mouthClose mouthDimpleLeft mouthDimpleRight '
              'mouthFrownLeft mouthFrownRight mouthFunnel mouthLeft mouthLowerDownLeft mouthLowerDownRight mouthPressLeft mouthPressRight mouthPucker mouthRight '
              'mouthRollLower mouthRollUpper mouthShrugLower mouthShrugUpper mouthSmileLeft mouthSmileRight mouthStretchLeft mouthStretchRight '
              'mouthUpperUpLeft mouthUpperUpRight noseSneerLeft noseSneerRight').split()
_BS = np.array([0, 1, 4, 5, 6, 7, 8, 10, 13, 14, 17, 21, 33, 37, 39, 40, 46, 52, 53, 54, 55, 58, 61, 63, 65, 66, 67, 70, 78, 80, 81, 82, 84, 87, 88, 91, 93, 95,
                103, 105, 107, 109, 127, 132, 133, 136, 144, 145, 146, 148, 149, 150, 152, 153, 154, 155, 157, 158, 159, 160, 161, 162, 163, 168, 172, 173, 176, 178,
                181, 185, 191, 195, 197, 234, 246, 249, 251, 263, 267, 269, 270, 276, 282, 283, 284, 285, 288, 291, 293, 295, 296, 297, 300, 308, 310, 311, 312, 314,
                317, 318, 321, 323, 324, 332, 334, 336, 338, 356, 361, 362, 365, 373, 374, 375, 377, 378, 379, 380, 381, 382, 384, 385, 386, 387, 388, 389, 390, 397,
                398, 400, 402, 405, 409, 415, 454, 466, 468, 469, 470, 471, 472, 473, 474, 475, 476, 477])


def sigmoid(x):
    return 1 / (1 + np.exp(-np.clip(x, -30, 30)))


class Roi:
    """A turned square in the picture: centre, side length, angle."""
    __slots__ = ('x', 'y', 's', 'a')

    def __init__(self, x, y, s, a=0.0):
        self.x, self.y, self.s, self.a = float(x), float(y), float(max(8.0, s)), float(a)

    def matrix(self, n):
        c, s, k = np.cos(self.a), np.sin(self.a), self.s / n
        return np.array([[c * k, -s * k, self.x - (c - s) * self.s / 2], [s * k, c * k, self.y - (s + c) * self.s / 2]], np.float32)

    def towards(self, o, k):
        """Move part of the way to another square (steadies the cut-out)."""
        da = (o.a - self.a + np.pi) % (2 * np.pi) - np.pi
        return Roi(self.x + (o.x - self.x) * k, self.y + (o.y - self.y) * k, self.s + (o.s - self.s) * k, self.a + da * k)


def _anchors():
    out = []
    for stride, reps in ((8, 2), (16, 2), (32, 6)):
        n = 224 // stride
        yy, xx = np.mgrid[0:n, 0:n]
        c = np.stack([(xx + .5) / n, (yy + .5) / n], -1).reshape(-1, 1, 2)
        out.append(np.repeat(c, reps, 1).reshape(-1, 2))
    return np.concatenate(out)


def _upright(cx, cy, px, py, scale):
    """Square centred on (cx, cy) that reaches past (px, py) and turns so that point is at the top."""
    return Roi(cx, cy, 2 * np.hypot(px - cx, py - cy) * scale, np.pi / 2 - np.arctan2(cy - py, px - cx))


class Body:
    """pix: 33 x (x, y, z) in picture pixels. world: 33 x 3 metres around the hips (x right, y down, z away). vis: 0..1."""
    __slots__ = ('pix', 'world', 'vis', 'score', 'roi')


class PoseTracker:
    def __init__(self, size='full', device='CPU', threads=1, refine=True, rigmesh=None, metrics=None, jpeg_quality=None):
        kind = f'pose_{size}'
        self.finder = Model(models.path(kind, 'pose_detector.tflite'), None, device, threads)
        marks = Model(models.path(kind, 'pose_landmarks_detector.tflite'), [0, 1, 3, 4] if refine else [0, 1, 4], device, threads)
        if rigmesh is not None:
            from . import rigmesh_bridge
            q = rigmesh_bridge.hand_jpeg_quality() if jpeg_quality is None else jpeg_quality
            marks = rigmesh_bridge.wrap_model('pose', marks, rigmesh, metrics=metrics, jpeg_quality=q)
        self.marks = marks
        self.refine, self.roi, self.anchors, self.finds, self.runs = refine, None, _anchors(), 0, 0
        self.hold, self.last, self.lost = False, None, 0.0  # hold: after losing someone, wait for them near the same place

    def find(self, pic):
        s = max(pic.w, pic.h)
        self.finds += 1
        x = pic.cut(Roi(pic.w / 2, pic.h / 2, s).matrix(224), (224, 224)).astype(np.float32)[None] / 127.5 - 1
        box, score = self.finder.run(x)
        sc = sigmoid(score[0, :, 0])
        if self.hold and self.last is not None and time.monotonic() - self.lost < 4:
            at = box[0, :, 4:6] / 224 + self.anchors
            c = at * s + np.array([(pic.w - s) / 2, (pic.h - s) / 2])
            sc = np.where(np.hypot(c[:, 0] - self.last.x, c[:, 1] - self.last.y) < 0.35 * self.last.s, sc, 0)
        i = int(np.argmax(sc))
        if sc[i] < 0.5:
            return None
        near = (sc > 0.5) & (np.abs(box[0, :, 0:2] / 224 + self.anchors - (box[0, i, 0:2] / 224 + self.anchors[i])).max(1) < 0.12)
        w = sc[near][:, None]
        k = ((box[0, near, 4:8].reshape(-1, 2, 2) / 224 + self.anchors[near][:, None]) * w[:, None]).sum(0) / w.sum()
        off = np.array([(pic.w - s) / 2, (pic.h - s) / 2])
        c, p = k[0] * s + off, k[1] * s + off
        return _upright(*c, *p, 1.25)

    def track(self, pic, enhance=None):
        if self.roi is not None:
            self.last, self.lost = self.roi, time.monotonic()
        roi = self.roi or self.find(pic)
        if roi is None:
            return None
        self.runs += 1
        m = roi.matrix(256)
        crop = pic.cut(m, (256, 256))
        if enhance:
            crop = enhance(crop)
        o = self.marks.picture(crop)
        ld, flag, world = o[0][0].reshape(39, 5), float(o[1].ravel()[0]), o[-1][0].reshape(39, 3)
        if flag < 0.5:
            self.roi = None
            return None
        xy = ld[:, :2].copy()
        if len(o) == 4:  # another computer sends points it has already refined
            xy = _refine(xy, o[2][0])
        b = Body()
        b.pix = np.empty((33, 3), np.float32)
        b.pix[:, :2] = xy[:33] @ m[:, :2].T + m[:, 2]
        b.pix[:, 2] = ld[:33, 2] * roi.s / 256
        c, s = np.cos(roi.a), np.sin(roi.a)
        b.world = world[:33] @ np.array([[c, s, 0], [-s, c, 0], [0, 0, 1]], np.float32)
        b.vis = sigmoid(ld[:33, 3]) * sigmoid(ld[:33, 4])
        b.score, b.roi = flag, roi
        aux = xy[33:35] @ m[:, :2].T + m[:, 2]
        n = _upright(*aux[0], *aux[1], 1.25)
        if n.s < 20 or not (-0.5 * pic.w < n.x < 1.5 * pic.w and -0.5 * pic.h < n.y < 1.5 * pic.h):
            self.roi = None
        else:
            self.roi = roi.towards(n, 0.6 if np.hypot(n.x - roi.x, n.y - roi.y) < 0.02 * roi.s else 1.0)
        return b


_AROUND = np.arange(-3, 4)


def _refine(xy, heat):
    """Nudge each point to the middle of its peak on the model's 64 x 64 heat map."""
    out, c = xy.copy(), np.trunc(np.nan_to_num(xy, nan=-9, posinf=-9, neginf=-9) / 4).astype(int)
    n = np.flatnonzero(((c >= 0) & (c < 64)).all(1))
    x, y = c[n, :1] + _AROUND, c[n, 1:2] + _AROUND
    p = heat[np.clip(y, 0, 63)[:, :, None], np.clip(x, 0, 63)[:, None, :], n[:, None, None]]
    p = sigmoid(p) * ((y >= 0) & (y < 64))[:, :, None] * ((x >= 0) & (x < 64))[:, None, :]
    t = p.sum((1, 2))
    ok = p.max((1, 2), initial=0) >= 0.5
    t = np.maximum(t, 1e-9)
    out[n[ok], 0] = ((p.sum(1) * x).sum(1) / t * 4)[ok]
    out[n[ok], 1] = ((p.sum(2) * y).sum(1) / t * 4)[ok]
    return out


class Ahead:
    """Starts on a cut-out before the body is known, at the place where the part was in the last picture. With a chip on another
    computer, body, face and hands then share one trip there and back. If the part turns out to be elsewhere, it is done again."""
    guess = None

    def ahead(self, pic, enhance, pool):
        roi = self.roi
        if roi is None:
            return
        crop = self._cut(pic, roi)
        old = self._old(crop)
        self.guess = pic, roi, crop, None if old else pool.submit(self._model().picture, enhance(crop) if enhance else crop)

    def _old(self, crop):
        return False

    def _take(self, pic, roi):
        """(cut-out, function that gives the model's answer)"""
        g, self.guess = self.guess, None
        if g and g[0] is pic and g[1] is roi:
            return g[2], g[3].result if g[3] else None
        if g and g[3]:
            g[3].cancel()
        return self._cut(pic, roi), None


class Hand:
    __slots__ = ('pix', 'world', 'score', 'roi')


class HandTracker(Ahead):
    """Follows one hand. The first cut-out comes from the body's wrist, so no separate hand finder is needed."""

    def __init__(self, side, model, rigmesh=None, metrics=None, jpeg_quality=None):
        if rigmesh is not None:
            from . import rigmesh_bridge
            q = rigmesh_bridge.hand_jpeg_quality() if jpeg_quality is None else jpeg_quality
            model = rigmesh_bridge.wrap_hand_model(model, rigmesh, metrics=metrics, jpeg_quality=q)
        self.side, self.model, self.roi, self.runs = side, model, None, 0
        self.last, self.small, self.reused = None, None, 0
        self.i = (15, 19, 17) if side == 'left' else (16, 20, 18)

    def _model(self):
        return self.model

    def _cut(self, pic, roi):
        return pic.cut(roi.matrix(224), (224, 224))

    def _old(self, crop):
        """A hand that looks just as it did keeps its fingers; only its place is taken from the body."""
        return self.last is not None and self.reused < 5 and float(cv2.absdiff(cv2.resize(crop[:, :, 1], (28, 28), interpolation=cv2.INTER_AREA), self.small).mean()) < 1.6

    def seed(self, body):
        w, ix, pk = (body.pix[i, :2] for i in self.i)
        mid = (2 * ix + pk) / 3
        d = np.hypot(*(mid - w))
        # The body model's fingers are short and rough, so the forearm sets the smallest size.
        fore = np.hypot(*(w - body.pix[13 if self.side == 'left' else 14, :2]))
        r = _upright(*w, *mid, 1)
        s = max(2 * d * 2.7, fore * 1.15)
        up = np.array([np.sin(r.a), -np.cos(r.a)])
        c = w + up * s * 0.22
        return Roi(*c, s, r.a)

    def track(self, pic, body, enhance=None):
        if body.vis[self.i[0]] < 0.3:
            self.roi = None
            return None
        seed = self.seed(body)
        if self.roi and np.hypot(self.roi.x - seed.x, self.roi.y - seed.y) > 0.75 * seed.s:
            self.roi = None  # slipped onto something else
        roi = self.roi or seed
        self.runs += 1
        m = roi.matrix(224)
        crop, answer = self._take(pic, roi)
        if answer is None and self.roi is not None and self._old(crop):
            self.reused += 1
            return self.last
        self.small, self.reused = cv2.resize(crop[:, :, 1], (28, 28), interpolation=cv2.INTER_AREA), 0
        lm, flag, _, world = answer() if answer else self.model.picture(enhance(crop) if enhance else crop)
        score = float(flag.ravel()[0])
        if score < 0.5:
            self.roi = self.last = None
            return None
        lm = lm[0].reshape(21, 3)
        h = Hand()
        h.pix = lm[:, :2] @ m[:, :2].T + m[:, 2]
        c, s = np.cos(roi.a), np.sin(roi.a)
        h.world = world[0].reshape(21, 3) @ np.array([[c, s, 0], [-s, c, 0], [0, 0, 1]], np.float32)
        h.score, h.roi = score, roi
        p = h.pix
        up = (p[5] + 2 * p[9] + p[13]) / 4 - p[0]
        a = np.pi / 2 - np.arctan2(-up[1], up[0])
        ax = np.array([[np.cos(a), np.sin(a)], [-np.sin(a), np.cos(a)]])
        q = p[[0, 1, 2, 3, 5, 6, 9, 10, 13, 14, 17, 18]] @ ax.T
        lo, hi = q.min(0), q.max(0)
        size = max(hi - lo) * 2.0
        cen = ((lo + hi) / 2 + (0, -0.1 * (hi[1] - lo[1]))) @ ax
        self.roi, self.last = Roi(*cen, size, a), h
        return h


class Face:
    """pix: 478 x 3 in picture pixels. shapes: 52 named strengths. size: face width in picture pixels."""
    __slots__ = ('pix', 'shapes', 'score', 'roi', 'size')


class FaceTracker(Ahead):
    def __init__(self, device='CPU', threads=1, rigmesh=None, metrics=None, jpeg_quality=None):
        marks = Model(models.path('face', 'face_landmarks_detector.tflite'), None, device, threads)
        if rigmesh is not None:
            from . import rigmesh_bridge
            q = rigmesh_bridge.hand_jpeg_quality() if jpeg_quality is None else jpeg_quality
            marks = rigmesh_bridge.wrap_model('face', marks, rigmesh, metrics=metrics, jpeg_quality=q)
        self.marks = marks
        self.shapes = Model(models.path('face', 'face_blendshapes.tflite'), None, 'CPU', 1)  # tiny: moving it to a GPU costs more than it saves
        self.roi, self.runs = None, 0

    def _model(self):
        return self.marks

    def _cut(self, pic, roi):
        return pic.cut(roi.matrix(256), (256, 256))

    @staticmethod
    def seed(body):
        p, v = body.pix[:, :2], body.vis
        eyes, mouth = (p[2] + p[5]) / 2, (p[9] + p[10]) / 2
        across, down = p[2] - p[5], mouth - eyes
        s = max(np.hypot(*(p[7] - p[8])) * 1.7, np.hypot(*across) * 3.6, np.hypot(*down) * 4.2)
        return Roi(*(eyes * 0.55 + mouth * 0.45), s, np.arctan2(across[1], across[0]))

    def track(self, pic, body=None, enhance=None):
        if body is not None:
            if body.vis[[0, 2, 5]].max() < 0.3:
                self.roi = None
                return None
            seed = self.seed(body)
            if self.roi and np.hypot(self.roi.x - seed.x, self.roi.y - seed.y) > 0.6 * seed.s:
                self.roi = None
        elif self.roi is None:
            return None
        roi = self.roi or seed
        self.runs += 1
        m = roi.matrix(256)
        crop, answer = self._take(pic, roi)
        out = answer() if answer else self.marks.picture(enhance(crop) if enhance else crop)
        lm = next(o for o in out if o.size == 1434).reshape(478, 3)
        score = float(sigmoid(next(o for o in out if o.ndim == 4 and o.size == 1).ravel()[0]))
        if score < 0.5:
            self.roi = None
            return None
        f = Face()
        f.pix = np.empty((478, 3), np.float32)
        f.pix[:, :2] = lm[:, :2] @ m[:, :2].T + m[:, 2]
        f.pix[:, 2] = lm[:, 2] * roi.s / 256
        f.shapes = self.shapes.run(f.pix[_BS, :2][None].astype(np.float32))[0].ravel().copy()
        f.score, f.roi = score, roi
        d = f.pix[263, :2] - f.pix[33, :2]
        a = np.arctan2(d[1], d[0])
        ax = np.array([[np.cos(a), np.sin(a)], [-np.sin(a), np.cos(a)]])
        q = f.pix[:468, :2] @ ax.T
        lo, hi = q.min(0), q.max(0)
        f.size = float(hi[0] - lo[0])
        self.roi = Roi(*(((lo + hi) / 2) @ ax), max(hi - lo) * 1.5, a)
        return f
