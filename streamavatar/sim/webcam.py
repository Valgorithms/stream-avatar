"""A pretend webcam: the bundled films of a person whose movement is known, made as bad as you like, picture by picture."""
import os
import time

import cv2
import numpy as np

from .person import DATA

# light: 1 good, 0.3 a dim room, 0.1 nearly dark. noise: grain, in shades of 255. blur: out of focus, in pixels.
# focus_hunting: the lens keeps looking for the right distance. smear: how much of a movement one picture holds, 0 to 1.
# width: pixels. jpeg: 100 good, 10 very poor. fps: pictures a second. drop: share of pictures that get lost.
# freeze: seconds the picture stands still, once every 8 seconds. late_ms: from the lens to the app. hide: what is out of
# view: legs (behind a desk), leftArm, rightArm, head, or person (left the room).
GOOD = {'light': 1.0, 'noise': 0.0, 'blur': 0.0, 'focus_hunting': False, 'smear': 0.0, 'width': 640, 'jpeg': 100, 'fps': 24.0, 'drop': 0.0, 'freeze': 0.0, 'late_ms': 60.0, 'hide': []}
RANGE = {'light': (0.02, 1.5), 'noise': (0, 60), 'blur': (0, 20), 'smear': (0, 1), 'width': (80, 640), 'jpeg': (5, 100), 'fps': (1, 60), 'drop': (0, 0.95), 'freeze': (0, 6), 'late_ms': (0, 1000)}
HIDE = ('legs', 'leftArm', 'rightArm', 'head', 'person')


def faults(new, old=None):
    """Checked camera settings."""
    out = dict(old or GOOD)
    if not isinstance(new, dict):
        raise ValueError('"camera" is a group of settings, such as {"light": 0.3}.')
    for k, v in new.items():
        if k == 'hide':
            v = [v] if isinstance(v, str) else v
            if not isinstance(v, list) or any(x not in HIDE for x in v):
                raise ValueError(f'"hide" is a list of: {", ".join(HIDE)}.')
        elif k == 'focus_hunting':
            v = bool(v)
        elif k not in RANGE:
            raise ValueError(f'The pretend camera has no "{k}". It has: {", ".join(GOOD)}.')
        elif isinstance(v, bool) or not isinstance(v, (int, float)) or not RANGE[k][0] <= v <= RANGE[k][1]:
            raise ValueError(f'"{k}" is a number from {RANGE[k][0]} to {RANGE[k][1]}.')
        out[k] = v
    return out


class Film:
    """All pictures of one video, kept small in memory."""
    kept = {}

    @classmethod
    def load(cls, name):
        if name not in cls.kept:
            cls.kept[name] = cls(os.path.join(DATA, name + '.mp4'))
        return cls.kept[name]

    def __init__(self, path):
        import av
        self.pictures = []
        with av.open(path) as box:
            for f in box.decode(video=0):
                x = f.to_ndarray(format='bgr24')
                self.pictures.append(cv2.imencode('.jpg', x, [cv2.IMWRITE_JPEG_QUALITY, 95])[1])
        a, b = (196, 448) if path.endswith('front.mp4') else (232, 412)  # the person never leaves these columns; wall and floor beside them fill the gap
        k = np.linspace(0, 1, b - a)[None, :, None]
        self.empty = x.copy()
        self.empty[:, a:b] = x[:, a - 4:a - 3] * (1 - k) + x[:, b + 4:b + 5] * k

    def picture(self, i):
        return cv2.imdecode(self.pictures[int(np.clip(i, 0, len(self.pictures) - 1))], cv2.IMREAD_COLOR)


class Lens:
    """Where a true place shows up in the picture. camera: place, what it looks at, and its angle up and down."""

    def __init__(self, camera, size):
        eye, to, (self.w, self.h) = np.array(camera[:3], float), np.array(camera[3:6], float), size
        z = (eye - to) / np.linalg.norm(eye - to)
        x = np.cross((0, 1, 0), z)
        x /= np.linalg.norm(x)
        self.eye, self.turn, self.f = eye, np.array([x, np.cross(z, x), z]), self.h / 2 / np.tan(np.radians(camera[6]) / 2)

    def __call__(self, p):
        x, y, z = self.turn @ (np.asarray(p, float) - self.eye)
        return self.w / 2 - self.f * x / z, self.h / 2 + self.f * y / z


class Webcam:
    def __init__(self, world, view='front', seed=1):
        self.world, self.view, self.film, self.rng = world, view, Film.load(view), np.random.default_rng(seed)
        self.lens = Lens(world.person.camera, world.person.size) if view == 'front' else None
        self.grain = self.rng.normal(0, 1, (720, 900)).astype(np.float32)
        self.shown = 0

    def look(self, t):
        """The picture of one moment, with this camera's faults."""
        c, P = self.world.camera, self.world.person
        i = P.place(t)
        x = self.film.picture(round(i))
        if 'person' in c['hide']:
            x = self.film.empty.copy()
        elif c['smear'] > 0:  # the shutter stays open, so several moments land on one picture
            far = 0.6 * c['smear'] * P.fps / c['fps']
            xs = [x] + [self.film.picture(round(P.place(t - far * k / 2 / P.fps))) for k in (1, 2)]
            x = np.mean(xs, axis=0).astype(np.uint8)
        self._cover(x, P.at(t).joints, c['hide'])
        k = c['width'] / x.shape[1]
        if k < 1:
            x = cv2.resize(x, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
        blur = c['blur'] + (3.0 * max(0.0, np.sin(t * 0.9)) ** 4 if c['focus_hunting'] else 0.0)
        if blur > 0.2:
            x = cv2.GaussianBlur(x, (0, 0), blur * max(k, 0.25))
        if c['light'] != 1 or c['noise']:
            h, w = x.shape[:2]
            a, b = self.rng.integers(0, 720 - h + 1), self.rng.integers(0, 900 - w + 1)
            # A webcam in the dark turns its gain up: greyer, flatter, and with more grain.
            grain = c['noise'] + 9 * max(0.0, 1 - c['light']) ** 2
            x = np.clip(x.astype(np.float32) * c['light'] ** 0.8 + 10 * (1 - min(1.0, c['light'])) + self.grain[a:a + h, b:b + w, None] * grain, 0, 255).astype(np.uint8)
        if c['jpeg'] < 100:
            x = cv2.imdecode(cv2.imencode('.jpg', x, [cv2.IMWRITE_JPEG_QUALITY, int(c['jpeg'])])[1], cv2.IMREAD_COLOR)
        return cv2.cvtColor(x, cv2.COLOR_BGR2RGB)

    def _cover(self, x, at, hide):
        h, w = x.shape[:2]
        if 'legs' in hide:
            if self.lens:
                y = int(self.lens(at['hips'])[1]) - 8
            else:
                y = int(h * 0.55)
            x[max(0, y):] = (60, 84, 112)
        if not self.lens:
            return
        for part, names in (('leftArm', ('leftElbow', 'leftWrist')), ('rightArm', ('rightElbow', 'rightWrist')), ('head', ('head',))):
            if part in hide:
                p = np.array([self.lens(at[n]) for n in names])
                far = 30 if part == 'head' else 26
                (a, b), (c, d) = p.min(0) - far - (0, far if part == 'head' else 0), p.max(0) + far
                x[max(0, int(b)):max(0, int(d)), max(0, int(a)):max(0, int(c))] = (120, 122, 90)

    def run(self, push, stopped):
        """Sends pictures at the camera's own speed until told to stop."""
        due, frozen_until, last = time.monotonic(), 0.0, None
        while not stopped():
            c, now = self.world.camera, time.monotonic()
            if c['freeze'] and now > frozen_until and (now - self.world.t0) % 8 < 0.5 and now - self.world.t0 > 4:
                frozen_until = now + c['freeze']
            if now >= frozen_until and self.rng.random() >= c['drop']:
                x = self.look(self.world.time(now) - c['late_ms'] / 1000)
                push(x)
                self.shown += 1
            due = max(due + 1 / c['fps'], now - 0.1)
            while (left := due - time.monotonic()) > 0 and not stopped():
                time.sleep(min(left, 0.05))
