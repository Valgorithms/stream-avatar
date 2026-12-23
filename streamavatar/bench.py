"""One command that says what this computer can do: `python -m streamavatar bench`."""
import json
import os
import platform
import sys
import threading
import time

from . import __version__, choose, models, runtime

PARTS = {'body': ('pose_full', 'pose_landmarks_detector.tflite', [0, 1, 3, 4], 1), 'body (light)': ('pose_lite', 'pose_landmarks_detector.tflite', [0, 1, 3, 4], 0),
         'hand': ('hand', 'hand_landmarks_detector.tflite', None, 2), 'face': ('face', 'face_landmarks_detector.tflite', None, 1)}
CLIP = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'tests', 'data', 'front.mp4')


def chip():
    if sys.platform == 'win32':
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r'HARDWARE\DESCRIPTION\System\CentralProcessor\0') as k:
                return winreg.QueryValueEx(k, 'ProcessorNameString')[0].strip()
        except OSError:
            pass
    return next((d['name'] for d in runtime.devices() if d['kind'] == 'CPU'), platform.processor())


def models_on(device, n=40):
    """Middle time and CPU time per picture of each tracking model on one device."""
    out = {}
    for k, (kind, name, keep, _) in PARTS.items():
        m = runtime.Model(models.path(kind, name), keep, device)
        if m.device != device:
            return {'note': m.note}
        ms, cpu = m.time(n)
        out[k] = {'ms': round(ms, 2), 'cpu_ms': round(cpu, 2)}
    c = choose.check(device)
    out['difference_mm'] = c['difference_mm'] if c else None
    return out


def whole(device, clip, seconds=12):
    """Track a video at its normal speed, as in real use, and measure what that costs."""
    import psutil

    from .config import DEFAULTS
    from .metrics import Metrics
    from .sources import Source
    from .tracker import Tracker
    mt, got = Metrics(), []
    s = Source(clip, name='test')
    t = Tracker(s, {**DEFAULTS['tracking'], 'device': device}, mt, lambda n, m: got.append(m))
    s.start()
    t.start()
    try:
        end = time.monotonic() + 3
        while time.monotonic() < end or not got and time.monotonic() < end + 10:
            time.sleep(0.05)
        p, n = psutil.Process(), len(got)
        c, w = sum(p.cpu_times()[:2]), time.monotonic()
        threading.Event().wait(seconds)
        c, w, n = sum(p.cpu_times()[:2]) - c, time.monotonic() - w, len(got) - n
    finally:
        t.stop()
        s.stop()
    k = mt.snapshot()['timings_ms']
    return {'poses_a_second': round(n / w, 1), 'video_a_second': round(s.fps, 1), 'cpu_percent_of_one_core': round(100 * c / w, 1), 'cpu_percent_of_computer': round(100 * c / w / (os.cpu_count() or 1), 1),
            'one_picture_ms': k.get('tracking total', {}), 'camera_to_pose_ms': k.get('camera to pose', {}), 'memory_mb': round(p.memory_info().rss / 1e6)}


def run(clip=None, quick=False):
    clip = clip or (CLIP if os.path.exists(CLIP) else None)
    d = runtime.devices()
    r = {'version': __version__, 'when': time.strftime('%Y-%m-%d %H:%M'), 'system': f'{platform.system()} {platform.release()}', 'chip': chip(), 'cores': os.cpu_count(), 'devices': [{'id': x['id'], 'name': x['name']} for x in d], 'models': {}, 'tracking': {}}
    for x in d:
        r['models'][x['id']] = models_on(x['id'])
    from .metrics import Metrics
    r['auto_picks'] = choose.pick('auto', Metrics())
    for x in ([r['auto_picks']] if quick else dict.fromkeys(['CPU', r['auto_picks']])):
        if clip:
            r['tracking'][x] = whole(x, clip, 6 if quick else 12)
    return r


def text(r):
    L = [f"{r['chip']}, {r['cores']} threads, {r['system']}", '']
    for x in r['devices']:
        m = r['models'][x['id']]
        L.append(f"{x['id']}: {x['name']}")
        if 'note' in m:
            L.append(f"  can't be used: {m['note']}")
            continue
        for k in PARTS:
            L.append(f"  {k:13} {m[k]['ms']:7.2f} ms a picture, {m[k]['cpu_ms']:7.2f} ms of CPU")
        L.append(f"  answers differ from the CPU's by {m['difference_mm']} mm at most")
    L += ['', f"The app picks: {r['auto_picks']}"]
    for k, v in r['tracking'].items():
        L.append(f"Whole tracking on {k}: {v['poses_a_second']} poses a second from a {v['video_a_second']} a second video, {v['cpu_percent_of_one_core']}% of one CPU core ({v['cpu_percent_of_computer']}% of the computer), "
                 f"{v['camera_to_pose_ms'].get('middle')} ms from picture to pose")
    return '\n'.join(L)


def main(a):
    r = run(a.video, a.quick)
    print(text(r))
    if a.json:
        with open(a.json, 'w', encoding='utf-8') as f:
            json.dump(r, f, indent=1)
        print(f'\nSaved to {a.json}')
