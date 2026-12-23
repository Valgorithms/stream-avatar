"""How tracking holds up on poor cameras: makes worse copies of a test video and measures each one.
python tests/poor.py <video> <truth.json> [names...]   (needs the ffmpeg program)"""
import json
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
from truth import run  # noqa: E402

from streamavatar.presets import PLACE  # noqa: E402

LOW = PLACE['low_light'][1]['tracking']
WORSE = {
    'as recorded': ('null', {}),
    '320 x 240': ('scale=320:240', {}),
    '160 x 120': ('scale=160:120', {}),
    'out of focus': ('gblur=sigma=4', {}),
    'dark and noisy': ('eq=brightness=-0.35:contrast=0.45,noise=alls=14:allf=t', {}),
    'dark and noisy, low_light preset': ('eq=brightness=-0.35:contrast=0.45,noise=alls=14:allf=t', LOW),
    '10 pictures a second': ('fps=10', {}),
    'badly compressed': ('null', {'_crf': '42'}),
    '320 x 240, dark, noisy, compressed': ('scale=320:240,eq=brightness=-0.3:contrast=0.5,noise=alls=12:allf=t', {'_crf': '36'}),
    'light body model': ('null', {'model': 'lite'}),
}


def one(a):
    name, video, truth = a
    vf, o = WORSE[name]
    o = dict(o)
    crf = o.pop('_crf', '18')
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, 'v.mp4')
        subprocess.run(['ffmpeg', '-v', 'error', '-i', video, '-vf', vf, '-c:v', 'libx264', '-preset', 'veryfast', '-crf', crf, '-pix_fmt', 'yuv420p', p], check=True)
        r = run(p, truth, o)
    return name, r


if __name__ == '__main__':
    names = sys.argv[3:] or list(WORSE)
    print('| Picture | Limbs off, middle | worst tenth | Body seen | Hands seen | Face seen | Face width | Blinks seen | Mouth match |\n|---|---|---|---|---|---|---|---|---|')
    out = {}
    with ProcessPoolExecutor(3) as ex:
        for n, r in ex.map(one, [(n, sys.argv[1], sys.argv[2]) for n in names]):
            s, q = r['seen_percent'], r['quality']
            out[n] = r
            print(f"| {n} | {r['all_limbs'][0]}° | {r['all_limbs'][1]}° | {s['body']}% | {(s['left'] + s['right']) // 2}% | {s['face']}% | {q['face_pixels']} px | {r.get('blink_seen', '-')} | {r.get('mouth_open_match', '-')} |", flush=True)
    if os.environ.get('POOR_JSON'):
        with open(os.environ['POOR_JSON'], 'w') as f:
            json.dump(out, f, indent=1)
