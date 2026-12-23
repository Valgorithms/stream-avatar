"""One command that says what this computer can do: `python -m streamavatar bench`."""
import json
import os
import platform
import sys
import threading
import time

from . import __version__, choose, runtime
from .choose import PARTS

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
    """Time and processor time of each tracking model on one chip, and how far its answers are from the processor's.
    A model that fails is listed with its full error, and the others are measured all the same."""
    c = choose.check(device, True, n)
    out = {k: {x: r[x] for x in ('ms', 'cpu_ms', 'off', 'worst', 'farthest', 'pictures', 'why', 'trouble') if r.get(x) not in (None, '')} for k, r in c['parts'].items()}
    return {**out, 'usable': c['ok'], 'why': c['why'], 'picture_ms': c.get('picture_ms'), 'processor_ms': c.get('cpu_ms')}


def moving(devices, clip, seconds=4):
    """Track a video while the work moves from chip to chip, and measure the longest wait for a new pose."""
    from .config import DEFAULTS
    from .metrics import Metrics
    from .sources import Source
    from .tracker import Tracker
    mt, got, out = Metrics(), [], []
    s = Source(clip, name='test')
    t = Tracker(s, {**DEFAULTS['tracking'], 'device': devices[0]}, mt, lambda n, m: got.append(time.monotonic()))
    s.start()
    t.start()
    try:
        end = time.monotonic() + 15
        while len(got) < 30 and time.monotonic() < end:
            time.sleep(0.05)
        for old, new in zip(devices, devices[1:] + devices[:1]):
            start, n, errors = time.monotonic(), len(got), mt.counts.get('tracking errors', 0)
            t.move(new)
            while t.moving and time.monotonic() < start + 60:
                time.sleep(0.02)
            ready = time.monotonic() - start
            time.sleep(seconds)
            at = got[max(0, n - 1):]
            out.append({'from': old, 'to': new, 'ready_after_s': round(ready, 1), 'longest_wait_ms': round(1000 * max((b - a for a, b in zip(at, at[1:])), default=0)),
                        'errors': mt.counts.get('tracking errors', 0) - errors, 'worked': t.pose.marks.device == new and len(at) > 5})
    finally:
        t.stop()
        s.stop()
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
    c = choose.Chips(Metrics())
    r['auto_picks'] = c.choose('auto')
    r['why'], r['moves'] = c.because, []
    usable = [x['id'] for x in d if x['id'] == 'CPU' or r['models'][x['id']]['usable']]
    for x in ([r['auto_picks']] if quick else usable):
        if clip:
            r['tracking'][x] = whole(x, clip, 6 if quick else 12)
    if clip and len(usable) > 1 and not quick:
        r['moves'] = moving(usable, clip)
    return r


def text(r):
    L = [f"{r['chip']}, {r['cores']} threads, {r['system']}", '']
    for x in r['devices']:
        m = r['models'][x['id']]
        L.append(f"{x['id']}: {x['name']}")
        for k in PARTS:
            if 'ms' in m[k]:
                off = '' if x['id'] == 'CPU' else f", points {m[k]['off']:.1f} {choose.UNIT.get(k, 'mm')} from the processor's, the worst {m[k]['worst']:.1f}"
                L.append(f"  {k:13} {m[k]['ms']:7.2f} ms a picture, {m[k]['cpu_ms']:7.2f} ms of CPU{off}{' (too far off)' if 'why' in m[k] else ''}")
            else:
                L += [f'  {k:13} failed, so the processor would do it:', *('      ' + line for line in m[k].get('trouble', '').splitlines())]
        L.append(f"  Together {m['picture_ms']} ms a picture, {m['processor_ms']} ms of CPU" if m['usable'] else f"  Not used for tracking: {m['why']}")
    L += ['', f"The app picks: {r['auto_picks']}, because {r['why']}"]
    for k, v in r['tracking'].items():
        L.append(f"Whole tracking on {k}: {v['poses_a_second']} poses a second from a {v['video_a_second']} a second video, {v['cpu_percent_of_one_core']}% of one CPU core ({v['cpu_percent_of_computer']}% of the computer), "
                 f"{v['camera_to_pose_ms'].get('middle')} ms from picture to pose")
    for v in r['moves']:
        L.append(f"Moving from {v['from']} to {v['to']} while tracking: {'worked' if v['worked'] else 'FAILED'}, ready after {v['ready_after_s']} s, longest wait for a pose {v['longest_wait_ms']} ms, {v['errors']} errors")
    return '\n'.join(L)


def free():
    import socket
    with socket.create_server(('127.0.0.1', 0)) as s:
        return s.getsockname()[1]


def pair(clip=None, seconds=15, wait=90, code=None):
    """On the main computer: track a video with the chip another computer lends, then without it, and compare.

    code: a pairing code for this test only. Nothing is saved, and a real pairing stays as it is."""
    import psutil

    from .config import Config
    from .engine import App
    from .governor import Meter
    from .link import clean
    c = Config()
    if code and len(clean(code)) < 12:
        raise RuntimeError('A code for one test has at least 12 letters and digits.')
    if not code and not c['link']['code']:
        raise RuntimeError('No computer is paired yet. Start the app, tick "Let my other computers join", and pair the laptop once.')
    c.change({'sources': [{'input': clip or CLIP}], 'avatar': 'off', 'auto_setup': False, 'port': free(), 'link': {'on': True, **({'code': code} if code else {})}, 'phones': {'on': False}, 'chat': {'on': False}, 'osc_in': {'on': False},
              'outputs': {k: {'on': False} for k in c['outputs']}}, save=False)
    a = App(c).start()
    if not a.link:
        a.stop()
        raise RuntimeError('The port for other computers is taken. Close Stream Avatar on this computer first.')
    me, meter = psutil.Process(), Meter()

    def other():
        return next((p for p in list(a.link.peers) if p.role == 'worker'), None)

    def part(first=None):
        p = other()
        if p and first is not None:  # with and without the mark that asks the network to go first, on both sides
            p.pipe.prioritise(first)
            p.pipe.send({'do': 'priority', 'on': first})
            time.sleep(1)
        if p:
            [x.clear() for x in (p.pings, p.net, p.done)]
        lost = p.lost if p else 0
        a.metrics.values.clear()
        cpu, t, n, gpu = sum(me.cpu_times()[:2]), time.monotonic(), a.metrics.counts.get('poses', 0), []
        while time.monotonic() - t < seconds:
            time.sleep(1)
            gpu.append(meter.read()['gpu'])
        k, w = a.metrics.snapshot()['timings_ms'], time.monotonic() - t
        gpu = [x for x in gpu if x is not None]
        there = {}
        if p and first is not None:
            v = sorted(p.net)
            at = lambda q: round(v[min(len(v) - 1, int(len(v) * q))], 1) if v else None
            there = {'done_there_percent': round(100 * p.done['pose'] / max(1, a.metrics.counts.get('poses', 0) - n)), 'network_while_working_ms': {'middle': at(0.5), 'slowest_5_percent': at(0.95), 'slowest': at(1)},
                     'late_answers': p.lost - lost, 'whole_picture_ms': round(p.whole(), 1) if p.whole() else None, 'chip_ms': {k: round(x, 1) for k, x in p.work.items()}, 'priority_here': p.pipe.priority(), 'priority_there': p.there, 'hands_take_turns': p.light, 'why_not': p.why}
        return {**there, 'poses_a_second': round((a.metrics.counts.get('poses', 0) - n) / w, 1), 'picture_to_pose_ms': k.get('camera to pose', {}), 'cpu_percent_of_one_core': round(100 * (sum(me.cpu_times()[:2]) - cpu) / w, 1),
                'graphics_percent': round(sum(gpu) / len(gpu), 1) if gpu else None}
    try:
        print(f'Waiting up to {wait:g} seconds for the other computer. ' + ('Start `python -m streamavatar help --once --code` there, with the same code.' if code else 'Start help-main-computer.bat there.'), flush=True)
        end = time.monotonic() + wait
        while not (a.metrics.counts.get('poses', 0) > 30 and any(p.role == 'worker' and p.whole() for p in a.link.peers)):
            if time.monotonic() > end:
                raise RuntimeError('No other computer lent its chip.')
            time.sleep(0.2)
        time.sleep(4)
        used, r = a.helper('pose') is not None, {'with_it': part(True)}
        r['other_computer'] = next((s for s in a.link.status() if s['role'] == 'worker'), {})
        r['used'] = used and a.helper('pose') is not None
        r['without_priority'] = part(False)
        a.link.helper = lambda kind: None
        time.sleep(2)
        r['alone'], r['this_computer'] = part(), a.chips.name(a.trackers[0].device)
        r['advice'] = [f"{f['problem']} {f['suggestion']}" for f in a.diagnose()['findings'] if r['other_computer'].get('name', '?') in f['problem']]
    finally:
        a.stop()
    return r


def pair_text(r):
    o, L = r['other_computer'], []
    if not o:
        return 'The other computer left during the test.'
    n = o['network']
    L.append(f"{o['name']} lends {o['lends']['kind']} ({o['lends']['name']}). {'It did the work.' if r['used'] else 'It was not used all the time: ' + (o['why_not'] or 'it dropped out in between')}")
    L.append(f"Network: best {n['best_ms']} ms, usually {n['usual_ms']} ms, one in twenty over {n['often_ms']} ms. Here {n['here']}, there {n['there']}.")
    L.append(f"A whole picture there and back: {o['whole_picture_ms']} ms. The chip's part: {o['chip_ms']}. Late answers: {o['lost']}")
    L.append('Asking the network to go first: here ' + r['with_it'].get('priority_here', 'unknown') + ', there ' + r['with_it'].get('priority_there', 'unknown') + '.')
    for k, name in (('with_it', f"With {o['name']}"), ('without_priority', f"With {o['name']}, not asking to go first"), ('alone', f"This computer alone, on {r['this_computer']}")):
        x = r[k]
        L.append(f"{name}: {x['picture_to_pose_ms'].get('middle')} ms from picture to pose (one in twenty over {x['picture_to_pose_ms'].get('slowest_5_percent')}), {x['poses_a_second']} poses a second, "
                 f"{x['cpu_percent_of_one_core']}% of one CPU core here" + (f", graphics card at {x['graphics_percent']}%" if x['graphics_percent'] is not None else ''))
        if 'done_there_percent' in x:
            w = x['network_while_working_ms']
            L.append(f"  {x['done_there_percent']}% of the pictures done there, {x['whole_picture_ms']} ms there and back, of it the chip {x['chip_ms']}. The network's part of one answer: {w['middle']} ms, one in twenty over {w['slowest_5_percent']}. Late answers: {x['late_answers']}")
    return '\n'.join(L + r['advice'])


def main(a):
    if a.helper:
        try:
            r = pair(a.video, wait=a.wait, code=a.code)
        except RuntimeError as e:
            sys.exit(str(e))
        print(pair_text(r))
        if a.json:
            with open(a.json, 'w', encoding='utf-8') as f:
                json.dump(r, f, indent=1)
        return
    r = run(a.video, a.quick)
    print(text(r))
    if a.json:
        with open(a.json, 'w', encoding='utf-8') as f:
            json.dump(r, f, indent=1)
        print(f'\nSaved to {a.json}')
