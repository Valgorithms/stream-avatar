"""One camera's tracking: newest frame in, one Motion out. Works only as hard as the picture needs."""
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np

from . import models, rigmesh_bridge
from .detect import FaceTracker, HandTracker, PoseTracker
from .runtime import Model, Shared
from .solve import SIDES, Solver


def brighten(level):
    """Lift a dark picture. Returns a function for the cut-outs, or None when the light is fine."""
    if level > 70:
        return None
    g = float(np.clip(np.log(105 / 255) / np.log(max(level, 6) / 255), 0.35, 1))
    lut = (np.power(np.arange(256) / 255.0, g) * 255).astype(np.uint8)
    return lambda img: cv2.LUT(img, lut)


def changed(a, b):
    """Whether anything moved between two small grey pictures, telling a moving mouth from camera noise."""
    d = cv2.absdiff(a, b)
    noise = float(np.partition(d.ravel(), d.size * 3 // 4)[d.size * 3 // 4]) / 1.15
    return float(d.max()) > max(4.0, 7.0 * noise)


class Tracker:
    def __init__(self, source, cfg, metrics, on_motion, name='camera 1', team=None, helper=None, rigmesh=None, rigmesh_cfg=None):
        self.source, self.cfg, self.metrics, self.on_motion, self.name = source, cfg, metrics, on_motion, name
        dev, th = cfg.get('device', 'CPU'), int(cfg.get('threads', 1))
        self.pose = PoseTracker(cfg.get('model', 'full'), dev, th)
        self.face = FaceTracker(dev, th) if cfg.get('face', True) else None
        self.hands = {}
        if cfg.get('hands', True):
            f = models.path('hand', 'hand_landmarks_detector.tflite')
            self.hands = {s: HandTracker(s, Model(f, None, dev, th)) for s in SIDES}
        self.solver = Solver(cfg.get('fov', 60.0), cfg.get('tilt'), cfg.get('height', 1.7), cfg.get('smoothing', 1.0), cfg.get('deadzone'), cfg.get('lower_body', 'auto'))
        self.rigmesh_cfg = dict(rigmesh_cfg) if rigmesh_cfg is not None else None
        if rigmesh is not None:
            self.rigmesh = rigmesh
        elif self.rigmesh_cfg is not None:
            self.rigmesh = rigmesh_bridge.create_rigmesh_client(self.rigmesh_cfg) if self.rigmesh_cfg.get('on') else None
        else:
            self.rigmesh = rigmesh_bridge.create_hand_client()
        if self.rigmesh is None:
            self.rigmesh_workloads = frozenset()
        elif self.rigmesh_cfg is not None:
            self.rigmesh_workloads = rigmesh_bridge.enabled_workloads(self.rigmesh_cfg.get('workloads', 'all'))
        elif os.environ.get('RIGMESH_WORKLOADS', '').strip():
            self.rigmesh_workloads = rigmesh_bridge.enabled_workloads(os.environ['RIGMESH_WORKLOADS'])
        else:
            self.rigmesh_workloads = frozenset({'hand'})
        if self.rigmesh_cfg is not None:
            raw_q = int(self.rigmesh_cfg.get('jpeg_quality', 90))
            self.rigmesh_jpeg = None if raw_q <= 0 else raw_q
            raw_ms = self.rigmesh_cfg.get('timeout_ms')
            self.rigmesh_max_ms = float(raw_ms) if raw_ms else None
        else:
            self.rigmesh_jpeg = rigmesh_bridge.hand_jpeg_quality()
            self.rigmesh_max_ms = None
        self.team = team
        self.pool = ThreadPoolExecutor(3, thread_name_prefix=f'parts {name}')
        self.fps, self.body, self.found, self._stop = float(cfg.get('track_fps', 30)), None, {}, False
        self.last_thumb, self.still, self.next_find, self.turn, self.dark = None, 0, 0.0, 0, 255.0
        self.cfg_model, self.knobs = cfg.get('model', 'full'), {'face_every': 1, 'hand_every': 1, 'rate': 1.0}
        self.device, self.threads, self.helper, self.size = dev, th, helper, self.cfg_model
        self.pose.marks = self._wrap_model('pose', self.pose.marks)
        if self.face:
            self.face.marks = self._wrap_model('face', self.face.marks)
        for h in self.hands.values():
            h.model = self._wrap_model('hand', h.model)
        self.took, self.failed, self.moving, self.fit = 0.0, 0, False, threading.Lock()  # took: ms a picture, lately
        self.pose.hold = cfg.get('people') == 'hold'
        self.quality = {'jitter_mm': 0.0, 'person_pixels': 0, 'face_pixels': 0, 'hand_pixels': 0, 'light': 0}
        self._thread = threading.Thread(target=self._run, name=f'tracking {name}', daemon=True)

    def _wrap_model(self, kind, model):
        """Wrap with rigmesh directly when active for this workload (never double-wrap with legacy Shared)."""
        if self.rigmesh is not None and kind in self.rigmesh_workloads:
            return rigmesh_bridge.wrap_model(
                kind,
                model,
                self.rigmesh,
                metrics=self.metrics,
                jpeg_quality=self.rigmesh_jpeg,
                max_ms=self.rigmesh_max_ms,
            )
        if self.helper:
            return Shared(model, kind, self.helper, self.metrics, self.cfg_model if kind == 'pose' else 'full')
        return model

    def rigmesh_status(self):
        """Sanitized status of any rigmesh-wrapped models in this tracker (no tokens, IPs, paths, or images)."""
        models_out = []
        candidates = [('pose', self.pose.marks)]
        if self.face:
            candidates.append(('face', self.face.marks))
        for side, h in self.hands.items():
            candidates.append((f'hand:{side}', h.model))
        for label, m in candidates:
            if hasattr(m, 'status') and callable(m.status) and hasattr(m, 'workload_id'):
                models_out.append({'slot': label, **m.status()})
        return models_out

    def start(self):
        self._thread.start()
        return self

    def stop(self):
        self._stop = True
        self._thread.join(3)
        self.pool.shutdown(wait=False)

    def tune(self, k):
        """Quality steps from the governor."""
        self.knobs = k
        size = k.get('model') or self.cfg_model
        if size != self.size and self.cfg_model != 'lite':
            self.size = size
            threading.Thread(target=self._swap, name='model swap', daemon=True).start()

    def move(self, device):
        """Carry on with another chip. Tracking goes on with the old one until the new one is ready."""
        self.device, self.moving = device, True
        threading.Thread(target=self._swap, args=(True,), name='chip swap', daemon=True).start()

    def _swap(self, everything=False):
        with self.fit:
            size, dev, old = self.size, self.device, [self.pose]
            try:
                p = PoseTracker(size, dev, self.threads)
                if everything:
                    new = [(x, Model(x.model.path, None, dev, self.threads)) for x in self.hands.values()]
                    face = FaceTracker(dev, self.threads).marks if self.face else None
                p.marks = self._wrap_model('pose', p.marks)  # rigmesh or lent chip; never double-wrapped
                p.roi, p.hold, p.last, p.lost = self.pose.roi, self.pose.hold, self.pose.last, self.pose.lost
                self.pose = p
                if everything:
                    for x, m in new:
                        old.append(x.model)
                        x.model = self._wrap_model('hand', m)
                    if face:
                        old.append(self.face.marks)
                        self.face.marks = self._wrap_model('face', face)
                    self.took, self.failed = 0.0, 0
            except Exception as e:
                self.metrics.event('warning', f'Tracking stays as it was: {str(e).splitlines()[0][:200] if str(e) else type(e).__name__}')
                self.device = self.pose.marks.device
            finally:
                self.moving = self.moving and not everything
            time.sleep(0.5)  # the picture being tracked right now may still read the old models' answers
            del old

    def recenter(self):
        self.solver.recenter()

    def _run(self):
        n, due = -1, 0.0
        while not self._stop:
            f = self.source.wait(n, 0.5)
            if f is None:
                if time.monotonic() - due > 1 and self.body is not None:
                    self.body = None
                    self.on_motion(self.name, None)
                continue
            if n >= 0 and f.n > n + 1:
                self.metrics.count('frames skipped', f.n - n - 1)
            n = f.n
            now = time.monotonic()
            if now < due - 0.004:  # the camera is faster than we need
                continue
            fps = self.fps * self.knobs['rate']
            due = max(due + 1 / fps, now - 0.5 / fps)
            try:
                m = self.step(f)
            except Exception as e:
                self.metrics.event('error', f'Tracking failed on one picture: {type(e).__name__}: {e}')
                self.metrics.count('tracking errors')
                self.failed += 1
                time.sleep(0.05)
                continue
            self.failed = 0
            if m is not False:
                self.on_motion(self.name, m)

    def step(self, f):
        """Track one frame. Returns a Motion, or None when nobody is there."""
        t0, pic = time.perf_counter(), f.image
        thumb = pic.thumb(72)
        light = float(thumb.mean())
        self.dark = light if self.dark == 255.0 else self.dark + 0.1 * (light - self.dark)
        self.quality['light'] = round(self.dark)
        same = self.last_thumb is not None and self.last_thumb.shape == thumb.shape and not changed(thumb, self.last_thumb)
        if self.body is not None and same and self.still < 15 and self.cfg.get('skip_still', True):
            self.still += 1  # nothing in the picture changed: the last answer still holds
            self.metrics.count('still frames reused')
            return self._finish(f, t0)
        self.still, self.last_thumb = 0, thumb.copy()
        if self.pose.roi is None and self.body is None:  # looking for a person is slow, so do it 4 times a second
            if time.monotonic() < self.next_find:
                return False
            self.next_find = time.monotonic() + 0.25
        fix = brighten(self.dark) if self.cfg.get('brighten', True) else None
        lent, t = self.helper('pose') if self.helper else None, time.perf_counter()
        every = max(self.knobs['hand_every'], 2 if lent and lent.light else 1)
        if lent and self.body is not None and not self.team:  # face and hands go along with the body, in one trip
            due = lambda n, k=0: n == 1 or (self.turn + 1) % n == k % n
            if self.face and self.found.get('face') and due(self.knobs['face_every']):
                self.face.ahead(pic, fix, self.pool)
            for k, (s, h) in enumerate(self.hands.items()):
                if self.found.get(s) and due(every, k):
                    h.ahead(pic, fix, self.pool)
        body = self.pose.track(pic, fix)
        self.metrics.time('body', (time.perf_counter() - t) * 1000)
        self.metrics.count('body')
        if body is None:
            if self.body is not None:
                self.metrics.event('info', 'The person left the picture.')
            self.body, self.found = None, {}
            if self.team and not self.team.gone(self.name):
                return False
            return None
        if self.body is None:
            self.metrics.event('info', 'Found a person.')
            self.solver.neutral['root'] = None
        self.body = body
        if self.team:
            if not self.team.leads(self.name, f.t, body):  # another camera is in charge; this one only helps it
                self.found = {}
                self.metrics.count('helper pictures')
                return False
            self.solver.frame = self.team.frame(self.name)
        self.turn += 1
        jobs, keep = {}, {}

        def timed(name, fn, *a):
            t = time.perf_counter()
            r = fn(*a)
            self.metrics.time(name, (time.perf_counter() - t) * 1000)
            self.metrics.count(name)
            return r
        if self.face and (self.knobs['face_every'] == 1 or self.turn % self.knobs['face_every'] == 0 or not self.found.get('face')):
            jobs['face'] = self.pool.submit(timed, 'face', self.face.track, pic, body, fix)
        for k, (s, h) in enumerate(self.hands.items()):
            # A hand that is out of sight is looked for every fourth frame only.
            if self.found.get(s) and every > 1 and self.turn % every != k % every:
                keep[s] = self.found[s]
            elif self.found.get(s) or self.turn % 4 == k * 2:
                jobs[s] = self.pool.submit(timed, 'hand', h.track, pic, body, fix)
            else:
                jobs[s] = None
        if self.face and 'face' not in jobs:
            keep['face'] = self.found.get('face')
        self.found = {**{k: (j.result() if j else None) for k, j in jobs.items()}, **keep}
        if lent:
            lent.took((time.perf_counter() - t) * 1000)
        l, r = self.found.get('left'), self.found.get('right')
        if l and r and np.hypot(*(l.pix[0] - r.pix[0])) < 0.25 * l.roi.s:  # both locked onto the same hand
            s = 'left' if np.hypot(*(l.pix[0] - body.pix[15, :2])) > np.hypot(*(r.pix[0] - body.pix[16, :2])) else 'right'
            self.found[s], self.hands[s].roi = None, None
        return self._finish(f, t0)

    def _finish(self, f, t0):
        pic, body = f.image, self.body
        t = time.perf_counter()
        m = self.solver.solve(f.t, (pic.w, pic.h), body, {s: self.found.get(s) for s in self.hands}, self.found.get('face'))
        self.metrics.time('bones', (time.perf_counter() - t) * 1000)
        took = (time.perf_counter() - t0) * 1000
        self.took = self.took + 0.05 * (took - self.took) if self.took else took
        self.metrics.time('tracking total', took)
        self.metrics.time('camera to pose', (time.monotonic() - f.t) * 1000)
        self.metrics.count('poses')
        self._measure(body, m)
        return m

    def _measure(self, body, m):
        q, face = self.quality, self.found.get('face')
        q['person_pixels'] = round(float(body.roi.s / 1.25))
        q['face_pixels'] = round(face.size) if face else 0
        q['hand_pixels'] = round(max((h.roi.s / 2 for h in (self.found.get('left'), self.found.get('right')) if h), default=0))
        q['seen'] = round(float(body.vis[11:29].mean()), 2)
        q['face'], q['left_hand'], q['right_hand'] = bool(face), bool(self.found.get('left')), bool(self.found.get('right'))
        if m.extra:
            q['how'], q['confidence'] = m.extra.get('how'), m.extra.get('confidence')
        if self.solver.still.noise is not None:
            q['jitter_mm'] = round(float(np.median(self.solver.still.noise[11:29])) * 1000, 1)
