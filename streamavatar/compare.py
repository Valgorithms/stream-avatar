"""Tells a good chip from a wrong one: the tracking models' answers on real cut-outs of a person, beside the processor's.

No two kinds of chip give exactly the same numbers. An NPU works with shorter ones and lands within about a centimetre, which
nobody sees on the avatar. A chip that is truly wrong is off by tens of centimetres on every picture. So the typical point and
the usual worst point count, and one odd picture doesn't. Cut-outs without a person would say nothing: what a model answers
there has no meaning, and good chips differ by 30 cm. So only those count in which the processor itself sees one.
"""
import os
import threading

import numpy as np

from . import models
from .detect import FaceTracker, HandTracker, PoseTracker, sigmoid
from .picture import Picture
from .runtime import Model

FILMS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'tests', 'data')
FRAMES = {'front.mp4': (10, 70, 122, 146, 218, 264), 'side.mp4': (28, 62, 118, 156)}  # in these the models see the body, and in most a hand or the face
LEAST = 3  # pictures that a comparison needs
_cut, _lock = {}, threading.Lock()


class _Keep:
    """A model that remembers the last cut-out it got."""

    def __init__(self, model):
        self.model, self.last = model, None

    def picture(self, crop):
        self.last = crop.copy()
        return self.model.picture(crop)


def cutouts():
    """{'body', 'hand', 'face': [cut-outs]} from the bundled films, cut the way the app does it. Made once, in one to four seconds."""
    with _lock:
        if not _cut:
            import av
            body, face = PoseTracker(), FaceTracker()
            hands = [HandTracker(s, Model(models.path('hand', 'hand_landmarks_detector.tflite'))) for s in ('left', 'right')]
            body.marks, face.marks = _Keep(body.marks), _Keep(face.marks)
            for h in hands:
                h.model = _Keep(h.model)
            out = {'body': [], 'hand': [], 'face': []}
            for name, wanted in FRAMES.items():
                if not os.path.isfile(os.path.join(FILMS, name)):
                    continue
                with av.open(os.path.join(FILMS, name)) as film:
                    for i, f in enumerate(film.decode(video=0)):
                        if i in wanted:
                            pic, body.roi, face.roi = Picture.from_av(f), None, None
                            b = body.track(pic) and body.track(pic)  # the second look is centred, as in a running film
                            if b:
                                out['body'].append(body.marks.last)
                                if face.track(pic, b) and face.track(pic, b):
                                    out['face'].append(face.marks.last)
                                for h in hands:
                                    h.roi = h.last = None
                                    if h.track(pic, b):
                                        out['hand'].append(h.model.last)
                        if i >= wanted[-1]:
                            break
            _cut.update(out)
        return _cut


def seen(part, answers):
    """How sure a model is that there is something to see, 0 to 1."""
    x = float(answers[1].ravel()[0])
    return float(sigmoid(x)) if part == 'face' else x


def compare(part, chip, cpu, at, unit, limit):
    """chip, cpu: models. at: which answer holds the points. limit: (typical, usual worst).

    {'off': the typical point's distance, 'worst': the farthest point in the usual picture, 'farthest': in any picture,
    'pictures': how many counted, 'wrong': '' or what is wrong}"""
    kind, points, missed = part.split()[0], [], 0
    for crop in cutouts()[kind]:
        want = [a.copy() for a in cpu.picture(crop)]
        if seen(kind, want) < 0.5:
            continue
        got = chip.picture(crop)
        points.append(np.linalg.norm((got[at] - want[at]).reshape(-1, 3), axis=1) * unit)
        missed += not seen(kind, got) >= 0.5  # also counts answers that are not numbers
    if len(points) < LEAST:
        return {'pictures': len(points), 'wrong': f'its {part} answers could not be compared: the test pictures are missing'}
    points = np.array(points)
    r = {'off': float(np.median(points)), 'worst': float(np.median(points.max(1))), 'farthest': float(points.max()), 'pictures': len(points), 'wrong': ''}
    what = 'pixels' if kind == 'face' else 'mm'
    if not (r['off'] <= limit[0] and r['worst'] <= limit[1]):
        r['wrong'] = f"its {part} points were {r['worst']:.0f} {what} off"
    elif missed > len(points) // 4:
        r['wrong'] = f'it missed the {kind} in {missed} of {len(points)} pictures'
    return r
