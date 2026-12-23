"""Measures tracking against the test videos, where the right answer is known.
python tests/truth.py <video> <truth.json> [more settings as key=value]"""
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import av  # noqa: E402

from streamavatar import quat as Q  # noqa: E402
from streamavatar.metrics import Metrics  # noqa: E402
from streamavatar.motion import world_turns  # noqa: E402
from streamavatar.picture import Picture  # noqa: E402
from streamavatar.sources import Frame  # noqa: E402
from streamavatar.tracker import Tracker  # noqa: E402

DIRS = {'left upper arm': ('leftUpperArm', (1, 0, 0)), 'left forearm': ('leftLowerArm', (1, 0, 0)), 'right upper arm': ('rightUpperArm', (-1, 0, 0)), 'right forearm': ('rightLowerArm', (-1, 0, 0)),
        'left thigh': ('leftUpperLeg', (0, -1, 0)), 'left shin': ('leftLowerLeg', (0, -1, 0)), 'right thigh': ('rightUpperLeg', (0, -1, 0)), 'right shin': ('rightLowerLeg', (0, -1, 0)),
        'chest': ('chest', (1, 0, 0)), 'back': ('chest', (0, 1, 0)), 'head': ('head', (0, 0, 1))}


def run(video, truth, opts=None, fuse=None):
    with open(truth) as f:
        T = json.load(f)
    M = Metrics()
    tr = Tracker(None, {'track_fps': 1000, **(opts or {})}, M, None)
    if fuse:
        tr.fuse = fuse
    err, finger, mouth, blink, seen, n = {k: [] for k in DIRS}, [], [], [], {'face': 0, 'left': 0, 'right': 0, 'body': 0}, 0
    with av.open(video) as box:
        for i, fr in enumerate(box.decode(video=0)):
            at = fr.time
            j = min(len(T['frames']) - 1, round(at * T['fps']))
            g = T['frames'][j]
            m = tr.step(Frame(Picture.from_av(fr), 100 + at, i))
            n += 1
            if not m or at < 0.7:
                continue
            seen['body'] += 1
            a, b = world_turns(m.bones), world_turns({k: np.array(v) for k, v in g['bones'].items()})
            for k, (bone, d) in DIRS.items():
                if bone in m.bones and (m.live.get('legs') or 'Leg' not in bone):
                    c = np.clip(Q.rot(a[bone], np.array(d, float)) @ Q.rot(b[bone], np.array(d, float)), -1, 1)
                    err[k].append(np.degrees(np.arccos(c)))
            for s in ('left', 'right'):
                if m.live.get(s + 'Fingers'):
                    seen[s] += 1
                    x, y = (sum(Q.angle(np.array(q[s + 'Middle' + p])) for p in ('Proximal', 'Intermediate', 'Distal')) for q in (m.bones, g['bones']))
                    finger.append(np.degrees(abs(x - y)) / 3)
            if m.live.get('face'):
                seen['face'] += 1
                mouth.append((sum(m.expr[v] for v in ('aa', 'ih', 'ou', 'ee', 'oh')), g['open'] if g['viseme'] in ('aa', 'oh') else 0))
                blink.append((m.expr['blinkLeft'], g['blink']))
    r = {'frames': n, 'seen_percent': {k: min(100, round(100 * v / max(1, n * (1 - 0.7 / (len(T['frames']) / T['fps']))))) for k, v in seen.items()},
         'degrees_off': {k: (round(float(np.median(v)), 1), round(float(np.percentile(v, 90)), 1)) for k, v in err.items() if v}}
    al = np.concatenate([v for v in err.values() if v]) if any(err.values()) else np.array([np.nan])
    r['all_limbs'] = (round(float(np.median(al)), 1), round(float(np.percentile(al, 90)), 1))
    if finger:
        r['finger_joint_degrees_off'] = round(float(np.median(finger)), 1)
    if len(mouth) > 20:
        a = np.array(mouth)
        r['mouth_open_match'] = round(float(np.corrcoef(a[:, 0], a[:, 1])[0, 1]), 2) if a.std(0).min() > 0 else 0.0
        b = np.array(blink)
        r['blink_seen'], r['blink_false'] = round(float((b[b[:, 1] > .5, 0] > .5).mean()), 2) if (b[:, 1] > .5).any() else None, round(float((b[b[:, 1] < .5, 0] > .5).mean()), 2)
    r['ms'] = {k: v['middle'] for k, v in M.snapshot()['timings_ms'].items()}
    r['quality'] = tr.quality
    return r


if __name__ == '__main__':
    o = {}
    for x in sys.argv[3:]:
        k, v = x.split('=')
        o[k] = json.loads(v) if v[0] in '0123456789tf-' and not v.startswith('full') else v
    print(json.dumps(run(sys.argv[1], sys.argv[2], o), indent=1))
