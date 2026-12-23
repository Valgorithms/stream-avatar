"""Rebuilds streamavatar/vowels.json, the vowel samples for lip sync, from the espeak-ng speech synthesiser.
Only averaged tone colours are kept: 26 numbers per vowel and voice. Needs espeak-ng installed."""
import json
import os
import subprocess
import sys
import tempfile

import av
import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from streamavatar import lips  # noqa: E402

SAY = {'aa': ('A:', 'a'), 'ih': ('i:', 'I'), 'ee': ('E', 'e'), 'oh': ('O:', 'o'), 'ou': ('u:', 'U')}
VOICES = ('en-us+m1', 'en-us+f1', 'en-us+f5', 'en-gb-scotland', 'en-gb-x-rp+f3', 'en-us+m3', 'fr+m2', 'pt+f2', 'ja', 'nl+m4', 'en-us+m7', 'sv+f4')


def pieces(voice, sound):
    with tempfile.TemporaryDirectory() as d:
        f = os.path.join(d, 'v.wav')
        subprocess.run(['espeak-ng', '-v', voice, '-s', '110', '-w', f, f'[[{sound * 3}]]'], check=True, stderr=subprocess.DEVNULL)
        r = av.AudioResampler(format='flt', layout='mono', rate=lips.RATE)
        a = np.concatenate([x.to_ndarray().ravel() for q in av.open(f).decode(audio=0) for x in r.resample(q)])
    w = lips.HOP + 80
    return [a[i:i + w] for i in range(0, len(a) - w, lips.HOP) if np.sqrt(np.mean(a[i:i + w] ** 2)) > 0.04]


if __name__ == '__main__':
    out = {k: [] for k in SAY}
    for v in VOICES:
        for k, sounds in SAY.items():
            for s in sounds:
                p = pieces(v, s)
                if len(p) > 6:
                    c = np.mean([lips.colour(x) for x in p[2:-2]], 0)
                    out[k].append([round(float(q), 4) for q in c / np.linalg.norm(c)])
    with open(os.path.join(os.path.dirname(lips.__file__), 'vowels.json'), 'w') as f:
        json.dump(out, f)
    print({k: len(v) for k, v in out.items()})
