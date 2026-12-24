"""Plays one scene through a running app, measures it, and puts everything back the way it was."""
import copy
import sys
import threading
import time

from .. import sim
from ..config import merge
from . import headset, laptop, receivers, webcam
from .person import Acted, Filmed
from .room import Room
from .scenes import SCENES
from .score import Score

EVENTS = ('camera', 'unplug', 'plug_in', 'steamvr_quits', 'steamvr_starts', 'laptop', *headset.WHAT)


class World:
    def __init__(self, person, camera):
        self.person, self.room, self.camera, self.gone, self.vr, self.t0 = person, Room(person), camera, set(), None, time.monotonic()

    def time(self, now):
        return now - self.t0

    def webcam(self, view, push, stopped):
        """The pretend camera called sim:front or sim:side, for sources.py."""
        if view in self.gone:
            raise OSError('unplugged')
        webcam.Webcam(self, view).run(push, lambda: stopped() or view in self.gone)
        if view in self.gone and not stopped():
            raise OSError('unplugged')


class Simulation:
    def __init__(self, app, name='webcam', seconds=None, camera=None, devices=None):
        if name not in SCENES:
            raise ValueError(f'The scenes are: {", ".join(SCENES)}.')
        if sim.WORLD is not None:
            raise ValueError('A simulation is running already.')
        self.app, self.name, self.scene = app, name, copy.deepcopy(SCENES[name])
        s = self.scene
        if devices is not None:
            if not isinstance(devices, dict) or any(r not in headset.ROLES or not isinstance(m, str) for r, m in devices.items()):
                raise ValueError(f'"devices" is a list such as {{"head": "meta", "hips": "vive"}}. The places are: {", ".join(headset.ROLES)}.')
            s['devices'] = devices
            s['settings'] = merge_deep(s['settings'], {'hybrid': {'on': bool(devices)}})
        self.own = bool(camera or devices is not None or seconds is not None)  # changed by hand, so the limits don't count
        self.seconds = s['seconds'] if seconds is None else max(0, min(3600, seconds))
        self.world = World(Filmed() if s['sources'] else Acted(1.69), webcam.faults(s['camera'] | (camera or {})))
        self.t0 = self.world.t0
        self.log, self.score, self.report, self._stop, self.ended = [], Score(self.world), None, threading.Event(), threading.Event()
        self.chat, self.vmt, self.obs, self.spout, self.laptop, self.good_at = None, None, None, None, None, None

    # ---- start and end
    def start(self):
        app, s, W = self.app, self.scene, self.world
        try:
            sim.WORLD = W
            if s['devices'] is not None:
                W.vr = headset.Vr(W, s['devices'])
            out = {'sources': [{'input': x} for x in s['sources']], 'mirror': False, 'idle': False, 'auto_setup': False, 'audio': {'input': 'off'}, 'link': {'on': False}, 'hybrid': {'on': False},
                   'tracking': {'height': round(W.person.height, 3)}, 'outputs': {k: {'on': False} for k in ('vrchat', 'steamvr', 'vmc')}}
            new = merge(merge(app.cfg.data, out), s['settings'])
            # Nothing pretend may reach a real VRChat or SteamVR.
            self.chat, self.vmt = receivers.VrChat(W, W.vr is not None or s['settings'].get('outputs', {}).get('vrchat', {}).get('trackers')), receivers.Vmt(W)
            new = merge(new, {'outputs': {'vrchat': {'host': '127.0.0.1', 'port': self.chat.port}, 'steamvr': {'host': '127.0.0.1', 'port': self.vmt.port}}})
            self.before, self.hook = app.cfg, app.on_mixed
            cfg = copy.copy(app.cfg)
            cfg.data, cfg.history, cfg.fresh, cfg.save = new, [], False, lambda: None  # for this run only
            app.simulation = self
            app.swap(cfg)
        except Exception:
            self._close()
            raise
        W.t0 = self.t0 = time.monotonic()
        app.on_mixed = self._mixed
        if s['laptop']:
            self.lend, app.lend_room = app.lend_room, lambda: (150, 'this is a simulation')  # both ends share one processor, so the real test for speed would send it home
            self.laptop = laptop.Laptop(app, s['laptop'])
        if new['outputs']['raw']['on'] and new['avatar'] != 'off':
            self.obs = receivers.Obs(new['outputs']['raw']['port'])
        if new['outputs']['spout']['on'] and new['avatar'] != 'off':
            self.spout = receivers.SpoutIn(new['outputs']['spout']['name'])
        app.metrics.event('info', f'Simulation "{self.name}" started. Settings go back when it ends.')
        threading.Thread(target=self._run, name='simulation', daemon=True).start()
        return self

    def _mixed(self, m):
        a = self.app
        self.score.pictured = lambda: 0.0 if a.hybrid and a.hybrid.active else a.settle.t
        self.score.take(m)
        if self.hook:
            self.hook(m)

    def _run(self):
        todo = sorted(self.scene['timeline'], key=lambda x: x[0]) if self.scene['timeline'] else []
        while not self._stop.is_set() and (not self.seconds or time.monotonic() - self.t0 < self.seconds):
            t = time.monotonic() - self.t0
            while todo and todo[0][0] <= t:
                _, what, who, value = todo.pop(0)
                try:
                    self.do(what, who, value)
                except (ValueError, OSError) as e:
                    self.app.metrics.event('error', f'Simulation: {e}')
            h = self.app.hybrid
            if self.good_at is None and h and h.align.good:
                self.good_at = t
            self._stop.wait(0.05)
        self.finish()

    def do(self, what, who=None, value=None):
        """Something happens to the pretend devices."""
        if isinstance(value, str) and what in ('slip', 'drift', 'shake', 'battery'):
            try:
                value = float(value)
            except ValueError:
                raise ValueError(f'"{what}" needs a number.') from None
        if what == 'camera':
            self.world.camera = webcam.faults(value or {}, self.world.camera)
        elif what in ('unplug', 'plug_in'):
            views = [x.split(':')[-1] for x in ([who] if who else self.scene['sources'])]
            (self.world.gone.update if what == 'unplug' else self.world.gone.difference_update)(views)
        elif what == 'laptop':
            if not self.laptop:
                raise ValueError('This scene has no laptop.')
            self.laptop.do(value)
        elif what in headset.WHAT or what.startswith('steamvr_'):
            if not self.world.vr:
                raise ValueError('This scene has no SteamVR.')
            if what == 'steamvr_quits':
                self.world.vr.quit()
            elif what == 'steamvr_starts':
                self.world.vr.back()
            else:
                self.world.vr.do(what, who, value)
        else:
            raise ValueError(f'What can happen: {", ".join(EVENTS)}.')
        self.log.append((time.monotonic(), ' '.join(str(x) for x in (what, who, value) if x is not None)))

    def finish(self):
        if self.ended.is_set() or self.report is not None:
            return
        self.report = self.measure(True)
        app = self.app
        app.metrics.event('info', f'Simulation "{self.name}" ended.')
        self._close()
        if self.chat and self.report.get('vrchat'):
            time.sleep(0.2)  # what the output says when it is switched off
            after = self.chat.status()
            self.report['vrchat']['after'] = {'still_walking': after['still_walking'], 'fingers_enabled': after['fingers_enabled']}
        self.report['checks'] = self._checks(self.report)
        self.report['passed'] = all(c['ok'] for c in self.report['checks']) if self.report['checks'] else None
        for x in (self.chat, self.vmt):
            x.stop()
        app.simulated = self.report
        app.simulation = None
        self.ended.set()

    def _close(self):
        app = self.app
        for x in (self.obs, self.spout, self.laptop):
            if x:
                x.stop()
        if self.laptop:
            del app.lend_room
        if hasattr(self, 'before'):
            app.on_mixed = self.hook
            app.swap(self.before)
        sim.WORLD = None
        if app.simulation is self and self.report is None:
            app.simulation = None

    def stop(self):
        self.own = self.own or time.monotonic() - self.t0 < self.seconds - 0.5  # half a scene has no limits to keep
        self._stop.set()
        self.ended.wait(20)
        return self.report

    # ---- results
    def measure(self, end=False):
        now, app, s = time.monotonic(), self.app, self.scene
        t0 = self.t0 + s['settle']
        out = {'scene': self.name, 'simulated': True, 'note': sim.NOTE, 'running': not end, 'seconds': round(now - self.t0, 1), 'of': self.seconds or None}
        out['result'] = self.score.between(t0, now) if now > t0 + 1 else {'poses': 0}
        marks = [t0] + [t for t, _ in self.log if t > t0] + [now]
        names = ['start'] + [n for t, n in self.log if t > t0]
        if end and len(marks) > 2:
            out['phases'] = [{'after': n, 'seconds': round(b - a, 1), **{k: v for k, v in self.score.between(a, b).items() if k in ('degrees_off', 'delay_ms', 'jumps', 'biggest_jump_degrees', 'longest_pause_ms', 'headset_space')}} for n, a, b in zip(names, marks, marks[1:]) if b - a > 1]
        if end:
            out['end'] = self.score.between(max(t0, now - 4), now)
        h = app.hybrid
        if h:
            st = h.status()
            out['lined_up'] = {**st['lined_up'], 'after_seconds': round(self.good_at, 1) if self.good_at is not None else None}
            out['devices'] = {f"{d['name']}, {d['worn_on']}": d['state'] for d in st['devices']}
            out['devices_read'] = len(st['devices'])
            out['moved_by'] = {k: v['from'] for k, v in st['parts'].items()}
        real = {d_joint for t in (self.world.vr.things if self.world.vr else ()) if t.here and t.kind == 'tracker' for d_joint in [_joint(t.role)]}
        o = app.cfg['outputs']
        if o['vrchat']['on']:
            out['vrchat'] = self._parts(self.chat.status(real))
        if o['steamvr']['on']:
            out['steamvr'] = self._parts(self.vmt.status(real))
        if self.obs:
            out['obs'] = self.obs.status()
        if self.spout:
            out['spout2'] = self.spout.status()
        if self.laptop:
            c = app.metrics.counts
            out['laptop'] = {'pictures_done_there': c.get('done on another computer', 0), 'taken_back': c.get('taken back from another computer', 0), 'now': [{k: p.get(k) for k in ('in_use', 'why_not', 'whole_picture_ms', 'network')} for p in (app.link.status() if app.link else [])]}
        snap = app.metrics.snapshot()
        out['tracking_one_picture_ms'] = snap['timings_ms'].get('tracking total', {}).get('middle')
        out['errors'] = [e['text'] for e in app.metrics.events if e['kind'] == 'error'][-5:]
        return out

    @staticmethod
    def _parts(d):
        d['parts'] = len(d['body_parts'])
        d['worst_part_cm'] = max((v['off_cm'] for v in d['body_parts'].values()), default=None)
        return d

    def _checks(self, r):
        out = []
        for path, (lo, hi) in ({} if self.own else self.scene['expect']).items():
            v = r
            for k in path.split('.'):
                v = v.get(k) if isinstance(v, dict) else None
            x = len(v) if isinstance(v, (list, dict)) else int(v) if isinstance(v, bool) else v
            out.append({'what': path, 'is': v, 'least': lo, 'most': hi, 'ok': x is not None and (lo is None or x >= lo) and (hi is None or x <= hi)})
        s = r.get('spout2')
        if s and self.scene['draw'] and not self.own and sys.platform == 'win32' and 'no OpenGL' not in s['state']:
            out.append({'what': 'spout2.frames', 'is': s['frames'], 'least': 20, 'most': None, 'ok': s['frames'] >= 20})
            out.append({'what': 'spout2.see_through_percent', 'is': s['see_through_percent'], 'least': 20, 'most': 99, 'ok': 20 <= (s['see_through_percent'] or 0) <= 99})
        if not self.own:
            out.append({'what': 'errors', 'is': r['errors'], 'least': 0, 'most': 0, 'ok': not r['errors']})
        return out


def merge_deep(a, b):
    return {**a, **{k: merge_deep(a.get(k, {}), v) if isinstance(v, dict) else v for k, v in b.items()}}


def _joint(role):
    from ..trackers.hybrid import JOINT
    return JOINT[role]
