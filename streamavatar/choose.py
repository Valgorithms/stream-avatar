"""Picks where the tracking models run, and moves them when that chip can't keep up.

An NPU comes first when there is one, because it uses the least power. When it can't hold the picture rate or the delay
you asked for, cameras move to a graphics chip that measured faster, and go back later. Without an NPU, every chip is
measured and the best one is taken. A chip that gives wrong answers is only used if you name it, and the app says so.
"""
import json
import os
import threading
import time

import numpy as np

from . import models, runtime
from .compare import compare

MEASURED = 'v2'  # goes up when measuring changes, so that results kept from an older version are measured again
# part: (folder, file, answers kept, runs in one picture, answer to compare, millimetres or pixels a unit, how far the typical point and the usual worst point may be off)
PARTS = {'body': ('pose_full', 'pose_landmarks_detector.tflite', [0, 1, 3, 4], 1, 3, 1000, (10, 25)), 'body (light)': ('pose_lite', 'pose_landmarks_detector.tflite', [0, 1, 3, 4], 0, 3, 1000, (12, 40)),
         'hand': ('hand', 'hand_landmarks_detector.tflite', None, 2, 3, 1000, (8, 20)), 'face': ('face', 'face_landmarks_detector.tflite', None, 1, 0, 1, (4, 10))}
UNIT = {'face': 'pixels'}  # the others are in millimetres
OVERHEAD = 6  # ms a picture for cutting out, bones and the small face model, on any chip
_checks, _busy = {}, threading.Lock()


def _key(device):
    core = runtime.core()
    out = [device['id'], device['name']]
    for p in ('DRIVER_VERSION', 'NPU_DRIVER_VERSION', 'GPU_DEVICE_ID'):
        try:
            out.append(str(core.get_property(device['id'], p)))
        except Exception:
            pass
    import openvino
    return ' | '.join([*out, openvino.__version__, MEASURED])


def check(device, fresh=False, n=25):
    """Run every tracking model on a chip: speed, processor time, and how far its answers are from the CPU's.

    {'device', 'name', 'ok', 'why', 'runs', 'parts': {part: {ms, cpu_ms, off, worst} or {note, trouble}}, 'picture_ms', 'cpu_ms'}.
    ok: its answers are right. runs: it can do the work at all, so you may still name it.
    A model that fails or answers wrongly will run on the CPU instead, and the sums count it that way."""
    d = next((x for x in runtime.devices() if x['id'] == device), None)
    if d is None:
        return {'device': device, 'name': device, 'ok': False, 'why': f'there is no {device} in this computer', 'parts': {}}
    with _busy:
        key = _key(d)
        old = _load().get(key) if device != 'CPU' and not fresh else _checks.get(key) if not fresh else None
        if old is None:
            old = _measure(d, n)
            _checks[key] = old
            if old['ok'] and device != 'CPU':
                _save(key, old)
        for part, r in old['parts'].items():
            at = (device, PARTS[part][1])
            if 'why' in r:
                runtime.unfit[at] = r['why']
        return old


def _measure(d, n):
    device, out = d['id'], {}
    for part, (kind, file, keep, _, at, unit, limit) in PARTS.items():
        p = models.path(kind, file)
        runtime.unfit.pop((device, file), None)
        m = runtime.Model(p, keep, device)
        if m.device != device:
            out[part] = {'note': m.note, 'trouble': m.trouble, 'why': m.note}
            continue
        ms, cpu = m.time(n)
        out[part] = {'ms': round(ms, 2), 'cpu_ms': round(cpu, 2), 'off': 0.0, 'worst': 0.0}
        if device != 'CPU':
            r = compare(part, m, runtime.Model(p, keep, 'CPU'), at, unit, limit)
            out[part].update({k: round(v, 2) for k, v in r.items() if k != 'wrong'})
            if r['wrong']:
                out[part]['why'] = r['wrong']
    good = lambda k: 'why' not in out[k]
    r = {'device': device, 'name': d['name'], 'kind': d['kind'], 'rank': d['rank'], 'parts': out, 'ok': good('body') and good('body (light)'), 'runs': 'ms' in out['body'] and 'ms' in out['body (light)'], 'why': ''}
    if not r['ok']:
        r['why'] = next(out[k]['why'] for k in ('body', 'body (light)') if not good(k))
    else:
        r['why'] = '; '.join(out[k]['why'] for k in out if not good(k))
    if not r['runs']:
        return r
    mine = lambda k: good(k) or k.startswith('body')
    slow = out if all(map(mine, out)) else check_cpu()['parts']
    use = {k: out[k] if mine(k) else slow[k] for k in out}
    body, face, hand = use['body']['ms'], use['face']['ms'], use['hand']['ms']
    # The processor does face and hands side by side; another chip takes them one after the other.
    r['picture_ms'] = round(body + (max(face, hand) if device == 'CPU' else face + 2 * hand), 2)
    r['cpu_ms'] = round(sum(use[k]['cpu_ms'] * PARTS[k][3] for k in use), 2)
    return r


def check_cpu():
    d = next(x for x in runtime.devices() if x['id'] == 'CPU')
    key = _key(d)
    if key not in _checks:
        _checks[key] = _measure(d, 25)
    return _checks[key]


def _file():
    return os.path.join(models.root(), 'chips.json')


def _kept():
    """Results from earlier starts. Those from an older version of the check, or older than two weeks, don't count."""
    try:
        with open(_file(), encoding='utf-8') as f:
            return {k: v for k, v in json.load(f).items() if k.endswith(f' | {MEASURED}') and time.time() - v['when'] < 14 * 86400 and set(v['parts']) == set(PARTS)}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def _load():
    return {**_kept(), **_checks}


def _save(key, r):
    try:
        old = {**_kept(), key: {**r, 'when': time.time()}}
        tmp = _file() + f'.{os.getpid()}'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(old, f, indent=1)
        os.replace(tmp, _file())
    except OSError:
        pass


def score(c):
    """Lower is better: a millisecond of waiting and a millisecond of processor time count the same."""
    return c['picture_ms'] + c['cpu_ms']


def best(checks):
    """The best chip of those that work. One that runs hotter has to be at least a fifth better."""
    good, top = sorted((c for c in checks if c['ok']), key=lambda c: c['rank']), None
    for c in good:
        if top is None or score(c) < 0.8 * score(top):
            top = c
    return top


def share(c, fps, cameras=1):
    """How much of the chip's time tracking takes. 1.0 is all of it. Extra cameras only look for the body."""
    return (c['picture_ms'] + OVERHEAD + (cameras - 1) * c['parts']['body'].get('ms', c['picture_ms'])) * fps / 1000


class Chips:
    """Chooses the chip at the start, then watches it. `tick` is called once a second."""

    def __init__(self, metrics):
        self.metrics, self.lock = metrics, threading.Lock()
        self.want, self.home, self.because, self.checks, self.fps, self.cameras = 'auto', 'CPU', '', {}, 30, 1
        self.trackers, self.bad, self.all_known = [], set(), False
        self.over = self.calm = None
        self.moved, self.returned, self.patience, self.left = -1e9, -1e9, 30.0, {}

    # ---- the choice
    def _check(self, d, named=False):
        try:
            r = check(d['id'])
        except Exception as e:
            r = {'device': d['id'], 'name': d['name'], 'ok': False, 'why': f'{type(e).__name__}: {e}'.splitlines()[0][:200], 'parts': {}}
        if r['why'] and self.checks.get(d['id']) != r and not (named and r.get('runs') and not r['ok']):  # one you named says it in its own words
            self.metrics.event('warning', f"{d['name']} ({d['id']}) {'needs the processor for some of the work' if r['ok'] else 'was skipped'}: {r['why']}")
        self.checks[d['id']] = r
        return r

    def _all(self):
        for d in runtime.devices():
            if d['id'] not in self.checks:
                self._check(d)
        self.all_known = True

    def _set(self, id, why):
        self.home, self.because = id, why
        self.metrics.event('info', f"Tracking runs on {self.name(id)}: {why}.")
        return id

    def name(self, id):
        n = self.checks.get(id, {}).get('name') or next((d['name'] for d in runtime.devices() if d['id'] == id), id)
        return n if id.split('.')[0] in n else f'{n} ({id})'

    def choose(self, want='auto', fps=30, cameras=1):
        """The chip to start on. A chip you name is kept as long as it is there and runs.

        If its answers are wrong it is still used, since you may know better, and the app warns. Its hands and face go to the processor then, if those are wrong."""
        want = (want or 'auto').strip()
        self.want, self.fps, self.cameras = want, fps, max(1, cameras)
        self.over = self.calm = None
        self.patience, self.bad, self.left = 30.0, set(), {}
        have, lead = runtime.devices(), ''
        if want.lower() != 'auto':
            w = want.upper()
            fit = [d for d in have if d['id'].upper() == w] if '.' in w or w == 'CPU' else [d for d in have if d['kind'] == w]
            fit = fit or [d for d in have if w in d['name'].upper()]
            if any(d['id'] == 'CPU' for d in fit):
                return self._set('CPU', 'you picked it')
            got = best([self._check(d, True) for d in fit])
            if got:
                return self._set(got['device'], 'you picked it')
            got = next((c for c in (self.checks[d['id']] for d in fit) if c.get('runs')), None)
            if got:
                runtime.unfit.pop((got['device'], PARTS['body'][1]), None)
                self.metrics.event('warning', f"{got['name']} tracks because you picked it, but {got['why']}. The avatar may move wrongly.")
                return self._set(got['device'], f"you picked it, although {got['why']}")
            why = self.checks[fit[0]['id']]['why'] if fit else f"this computer has no {want}"
            lead = f'you picked {want}, but {why}'
            self.metrics.event('warning', f'{want} can\'t be used for tracking: {why}. The app chooses by itself.')
        npu = next((c for c in (self._check(d) for d in have if d['kind'] == 'NPU') if c['ok']), None)
        if npu and share(npu, fps, self.cameras) <= 0.9:
            return self._set(npu['device'], lead or 'it uses the least power and is fast enough')
        self._all()
        got = best(self.checks.values())
        if npu:
            quick = min((c for c in self.checks.values() if c['ok']), key=lambda c: c['picture_ms'])
            if quick is npu or quick['picture_ms'] > 0.8 * npu['picture_ms']:
                return self._set(npu['device'], lead or 'it uses the least power, and no other chip here is clearly faster')
            return self._set(quick['device'], lead or f'the NPU is too slow for {fps:g} pictures a second')
        if got is None:
            return self._set('CPU', lead or 'nothing else here can do it')
        n = sum(c['ok'] for c in self.checks.values())
        return self._set(got['device'], lead or ('it measured best of the chips here' if n > 1 else 'it is the only chip here that can do it'))

    # ---- while it runs
    def watch(self, trackers):
        self.trackers = trackers
        if self.want.lower() == 'auto' and not self.all_known and len(runtime.devices()) > 2:
            def later():  # so the others are known before they are needed
                time.sleep(8)
                if self.trackers is trackers:
                    self._all()
            threading.Thread(target=later, name='chip check', daemon=True).start()

    def _others(self, t):
        return [c for c in list(self.checks.values()) if c['ok'] and c['device'] != t.device and c['device'] not in self.bad]

    def _guess(self, c, t):
        """Milliseconds one picture would take there, with the cameras that already are."""
        more = sum(c['parts']['body'].get('ms', 0) for o in self.trackers if o is not t and o.device == c['device'])
        return c['picture_ms'] + OVERHEAD + more

    def _move(self, t, id, why, now):
        self.over = self.calm = None
        self.moved = now
        self.because = why
        self.metrics.event('info', f"Tracking of {t.name} moves to {self.name(id)}: {why}.")
        t.move(id)
        return True

    def tick(self, m, now=None, settled=True):
        """m: 'busy' (1.0: no time left), 'delay' and 'delay_limit' ms, 'gpu' and 'gpu_limit' %, 'cpu' and 'cpu_limit' %.
        settled: quality is not lowered. Returns True when a camera moved, so quality can wait for what that brings."""
        now = time.monotonic() if now is None else now
        for t in self.trackers:
            if t.failed >= 5 and t.device != 'CPU':
                self.bad.add(t.device)
                gone, others = self.name(t.device), self._others(t)
                self.metrics.event('error', f'{gone} stopped working while tracking.')
                to = best(others)
                t.failed = 0
                return self._move(t, to['device'] if to else 'CPU', f'{gone} stopped working', now)
        if self.want.lower() != 'auto' or not self.trackers or any(t.moving for t in self.trackers):
            return False
        limit = lambda k: m.get(k) or 0
        nv = [t for t in self.trackers if 'NVIDIA' in self.name(t.device).upper()]
        room = limit('gpu_limit') or 95
        why = ''
        if (m.get('busy') or 0) > 0.95:
            why = 'speed'
        elif limit('delay_limit') and (m.get('delay') or 0) > limit('delay_limit'):
            why = 'delay'
        elif nv and (m.get('gpu') or 0) > room:
            why = 'graphics'
        elif limit('cpu_limit') and (m.get('cpu') or 0) > limit('cpu_limit'):
            why = 'processor'
        if why:
            self.calm = None
            self.over = now if self.over is None else self.over
            if now - self.over < 2 or now - self.moved < 5:
                return False
            return self._away(why, m, nv, room, now)
        self.over = None
        away = [t for t in self.trackers if t.device != self.home]
        c = self.checks.get(self.home)
        if not away or not settled or self.home in self.bad or not c or not c['ok']:
            self.calm = None
            return False
        t = away[0]
        if self._guess(c, t) * self.fps / 1000 > 0.85 or 'NVIDIA' in c['name'].upper() and (m.get('gpu') or 0) > room - 15:
            self.calm = None
            return False
        self.calm = now if self.calm is None else self.calm
        if now - self.calm < self.patience:
            return False
        self.returned = now
        return self._move(t, self.home, 'it is free again' if len(away) > 1 or self.cameras > 1 else 'it can keep up again', now)

    def _away(self, why, m, nv, room, now):
        t = nv[-1] if why == 'graphics' else max(self.trackers, key=lambda x: (sum(o.device == x.device for o in self.trackers), x.took, self.trackers.index(x)))
        # A chip it just left did no better, so it is not tried again for five minutes. Then only quality can give way.
        others = [c for c in self._others(t) if now - self.left.get((t.name, c['device']), -1e9) > 300]
        if why != 'graphics' and m.get('gpu') is not None:  # a card that is busy with a game or the avatar is no help
            others = [c for c in others if 'NVIDIA' not in c['name'].upper() or m['gpu'] + c['picture_ms'] * self.fps / 10 < room]
        others = [(self._guess(c, t), c) for c in others]
        here = self.checks.get(t.device)
        if why == 'graphics':
            others = [(g, c) for g, c in others if g * self.fps < 900]
        elif why == 'processor':
            others = [(g, c) for g, c in others if here and here['ok'] and c['cpu_ms'] < 0.7 * here['cpu_ms'] and g * self.fps < 900]
        else:
            others = [(g, c) for g, c in others if g < 0.8 * t.took]
        if not others:
            return False
        c = min(others, key=lambda x: x[0])[1]
        if now - self.returned < 60:  # going back was too early
            self.patience = min(600.0, self.patience * 2)
        old, self.left[t.name, t.device] = self.name(t.device), now
        return self._move(t, c['device'], {'speed': f'{old} can\'t keep up with {self.fps:g} pictures a second', 'delay': f'the delay on {old} was over your limit', 'graphics': f'{old} is needed for other work',
                                           'processor': 'it needs less of the processor'}[why], now)

    def lend_room(self, delay=None, limit=0, fps=None):
        """For a chip lent by another computer: the most milliseconds a whole picture may take there and back, and why not more.

        It may be somewhat slower than this computer, since it leaves this one free for the avatar and a game."""
        c = self.checks.get(self.home)
        if not c or not c['ok']:
            c = check_cpu()
        if c['kind'] == 'NPU' and share(c, self.fps, self.cameras) <= 0.9 and self.home not in self.bad:
            return 0, "this computer's own NPU does the work"
        fps = max(10, min(self.fps, fps or self.fps))  # a camera that sends fewer pictures leaves more time for each
        frame, here = 900 / fps - OVERHEAD, c['picture_ms']
        if limit and delay and delay > limit and here < frame:
            return here, f'the delay is over your limit, while this computer needs {here:.0f} ms'
        if here + 20 < frame:
            return here + 20, f'this computer needs only {here:.0f} ms'
        return frame, f'{fps:.0f} pictures a second leave {frame:.0f} ms for it'

    def status(self):
        now = [t.device for t in self.trackers] or [self.home]
        return {'setting': self.want, 'first_choice': self.home, 'in_use': now, 'name': ' and '.join(dict.fromkeys(self.name(d) for d in now)), 'because': self.because,
                'measured': [{k: c.get(k) for k in ('device', 'name', 'ok', 'why', 'picture_ms', 'cpu_ms')} for c in list(self.checks.values())]}


def pick(want, metrics, fps=30):
    """The chip to use, for a program that doesn't move its work."""
    return Chips(metrics).choose(want, fps)
