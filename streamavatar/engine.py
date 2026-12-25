"""Ties it together: sources -> tracking -> mixing -> outputs."""
import importlib
import json
import os
import sys
import threading
import time

import numpy as np

from . import __version__, frames, lipfix, quat as Q, rigmesh_bridge
from .api import Keys
from .browser import Renderer
from .config import DEFAULTS, Config
from .filters import Settle
from .fusion import Fusion
from .choose import Chips
from .governor import Governor, Meter
from .hotkeys import Hotkeys
from .lips import MOUTH, Lips
from .metrics import Metrics
from .motion import GROUPS, Mixer, Motion, joints_from, relaxed
from .oscin import OscIn
from .performer import Performer, idle
from .priority import full_speed
from .plugins import PLUGINS, Bus, load as load_plugin
from .models import home
from .server import ROOT, Server
from .sources import Source
from .solve import mirrored
from .tracker import Tracker


def scaled(m, strength, height):
    """Movement made smaller or bigger, per body part. 0 holds the relaxed pose."""
    if all(v == 1.0 for v in strength.values()):
        return m
    out = Motion(m.t)
    for k in Motion.__slots__[1:]:
        setattr(out, k, getattr(m, k))
    out.bones = dict(m.bones)
    for g, k in strength.items():
        if k == 1.0:
            continue
        for b in GROUPS[g]:
            if b in out.bones:
                r = relaxed(b)
                out.bones[b] = Q.mul(Q.scale(Q.mul(out.bones[b], Q.conj(r)), k), r)
    if m.joints is not None:  # trackers must show the changed pose too
        out.joints = joints_from(out.bones, height)
    return out


class App:
    def __init__(self, cfg=None, software=False):
        self.cfg, self.metrics, self.software = cfg or Config(), Metrics(), software
        if self.cfg.problem:
            self.metrics.event('warning', self.cfg.problem)
        self.hub, self.mixer, self.true_mixer = frames.Hub(self.metrics), Mixer(), Mixer()
        self.preview, self.picture_outs = frames.Preview(self.hub), {}  # picture_outs: the picture outputs that are on
        self.sources, self.trackers, self.outputs, self.layers = [], [], {}, {}
        self.reopened = []
        self.renderer, self.cond, self.fresh, self._stop, self.last = None, threading.Condition(), False, False, None
        self.device, self.team, self.link, self.on_mixed, self.chips, self.hybrid = 'CPU', None, None, None, Chips(self.metrics), None
        self.rigmesh_client = None
        self.rigmesh_control = None
        self.simulation, self.simulated, self.settle = None, None, Settle()
        self.lock = threading.RLock()
        self.performer, self.osc, self.keys = Performer(), None, Keys()
        self.bus, self.plugins = Bus(self.metrics), {}
        self.lips = self._ears()
        self.server, self.shown, self.hotkeys, self.chat, self.phones = None, {}, None, None, None
        self.performer.on_show, self.performer.on_param = self._show, self._param
        self.skin, self.performer.on_skin = '', self._skin
        self.performer.on_say, self.performer.on_subtitles = lambda text: self.bus.emit('say', text), self._subtitles
        self.performer.hear = lambda x: self.lips.ear.feed(x) if self.lips.on else None
        self.draw = {'draw': 1.0, 'scale': 1.0}
        self.governor = Governor(self.cfg['limits'], self.metrics, self._tune)

    # ---- start and stop
    def start(self):
        full_speed()
        self.server = Server(self).start()
        self._outputs()
        self._link()
        self._rigmesh_control()
        self._osc_in()
        self._hotkeys()
        self._chat()
        self._phones()
        self._plugins(PLUGINS)
        self._hybrid()
        self._sources()
        threading.Thread(target=self._watch, name='governor', daemon=True).start()
        threading.Thread(target=self._loop, name='mixer', daemon=True).start()
        if self.cfg['avatar'] != 'off':
            self._draw()
        return self

    def stop(self):
        if self.simulation:
            self.simulation.stop()
        self._stop = True
        self.lips.stop()
        if self.hybrid:
            self.hybrid.stop()
        if self.hotkeys:
            self.hotkeys.stop()
        if self.chat:
            self.chat.stop()
        if self.phones:
            self.phones.stop()
        for x in self.plugins.values():
            x.stop()
        if self.osc:
            self.osc.stop()
        for x in self.trackers + self.sources:
            x.stop()
        if self.renderer:
            self.renderer.stop()
        self.hub.stop()
        for o in self.outputs.values():
            o.stop()
        if self.link:
            self.link.stop()
        if self.rigmesh_control is not None:
            self.rigmesh_control.stop()
            self.rigmesh_control = None
        if self.rigmesh_client is not None:
            try:
                self.rigmesh_client.close()
            except OSError:
                pass
            self.rigmesh_client = None
        if self.server:
            self.server.stop()

    def _draw(self):
        c = self.cfg
        try:
            self.renderer = Renderer(f'{self.server.address}/stage?k={self.server.token}', c['window'], (c['width'], c['height']), self.software).start()
        except (RuntimeError, OSError) as e:
            self.metrics.event('error', str(e))

    def _outputs(self):
        o = self.cfg['outputs']
        show = self.cfg['avatar'] != 'off'
        want = {('spout', o['spout']['name']): show and o['spout']['on'], ('raw', o['raw']['port']): show and o['raw']['on']}
        for k in [k for k, x in self.picture_outs.items() if not want.get(k) or not x.status()['on']]:
            self.picture_outs.pop(k).stop()
        for (kind, x), on in want.items():  # one that stays the same goes on, so OBS notices nothing
            if on and (kind, x) not in self.picture_outs:
                self.picture_outs[kind, x] = frames.Spout(self.hub, x) if kind == 'spout' else frames.RawStream(self.hub, port=x)
        self.hub.sinks = [self.preview, *self.picture_outs.values()] + [x for x in self.hub.sinks if getattr(x, 'role', '') == 'screen']  # other computers' screens stay
        for x in self.outputs.values():
            x.stop()
        self.outputs = {}
        for key, kind in (('vmc', 'vmc.Vmc'), ('vrchat', 'vrchat.VrChat'), ('steamvr', 'steamvr.SteamVr')):
            if o[key]['on']:
                mod, cls = kind.split('.')
                try:
                    self.outputs[key] = getattr(importlib.import_module(f'.outputs.{mod}', __package__), cls)(o[key])
                except OSError as e:
                    self.metrics.event('error', f"{key}: the address {o[key]['host']} was not found ({e}).")

    def _sources(self):
        with self.lock:
            for x in self.trackers + self.sources:
                x.stop()
            self.sources, self.trackers, self.layers = [], [], {}
            self.chips.watch([])
            if self.rigmesh_client is not None:
                try:
                    self.rigmesh_client.close()
                except OSError:
                    pass
                self.rigmesh_client = None
            if not self.cfg['sources']:
                return
            rcfg = self.cfg['rigmesh'] if self.cfg['rigmesh']['on'] else None
            if rcfg is not None:
                self.rigmesh_client = rigmesh_bridge.create_rigmesh_client(rcfg)
            self.device = self.chips.choose(self.cfg['tracking']['device'], self.cfg['tracking']['track_fps'], len(self.cfg['sources']))
            if self.cfg.fresh and self.cfg['auto_setup']:
                self.auto_setup()
            names = [s['name'] or f'camera {i + 1}' for i, s in enumerate(self.cfg['sources'])]
            names = [n if names.index(n) == i else f'{n} ({i + 1})' for i, n in enumerate(names)]
            self.team = Fusion(names[0]) if len(names) > 1 else None
            for name, s in zip(names, self.cfg['sources']):
                src = Source(s['input'], s['rotate'], name, s['loop'], delay=s['delay_ms'] / 1000,
                             on_audio=self.lips.av_frame if self.cfg['audio']['input'].lower() == 'stream' and name == names[0] else None)
                tr = Tracker(src, {**self.cfg['tracking'], 'device': self.device, 'fov': s['fov'], 'tilt': s['tilt']}, self.metrics, lambda _, m: self.on_camera(m), name, self.team, self.helper, rigmesh=self.rigmesh_client, rigmesh_cfg=rcfg)
                self.sources.append(src)
                tr.tune(self.governor.knobs())
                self.trackers.append(tr)
                src.start()
                tr.start()
            self.chips.watch(self.trackers)

    # ---- quality
    def auto_setup(self):
        """Measure this computer and take the settings that fit it. Runs by itself the first time."""
        from . import presets
        self.cfg.fresh = False
        name, ms = presets.measure(self.metrics, self.device)
        mine = self.cfg.data
        self.cfg.change(presets.POWER[name][1], 'the app')
        for k in ('width', 'height', 'fps'):  # what the command line asked for stays
            if mine[k] != DEFAULTS[k]:
                self.cfg.data[k] = mine[k]
        return {'preset': name, 'one_picture_ms': ms}

    def preset(self, name, who='you'):
        from . import presets
        if name == 'auto':
            r = self.auto_setup()
            self._apply({**self.cfg.data, 'tracking': None}, self.cfg.data)
            return r
        if name not in presets.ALL:
            raise ValueError(f'The presets are auto, {", ".join(presets.ALL)}.')
        if who != 'you' and presets.ALL[name][1].get('link', {}).get('on'):
            raise PermissionError('That preset lets other computers join, so only the person at the control page can pick it.')
        self.change(presets.ALL[name][1], who)
        return {'preset': name}

    def _tune(self, k):
        for t in self.trackers:
            t.tune(k)
        d = {'draw': k['draw'], 'scale': k['scale']}
        if d != self.draw:
            self.draw = d
            if self.server:
                self.server.to_stage({'type': 'quality', **d})

    def _reopen(self, now):
        """OBS would show a frozen avatar after its window is closed by mistake."""
        r = self.renderer
        if r is None or r.running or self.server.stage is not None or self._stop or self.cfg['avatar'] == 'off':
            return
        self.reopened = [t for t in self.reopened if now - t < 120]
        if len(self.reopened) < 3:
            self.reopened.append(now)
            self.metrics.event('warning', 'The avatar window was closed, so it was opened again. To stop the app, close its black window.')
            self._draw()

    def _watch(self):
        import psutil
        meter, me, seen, last = Meter(), psutil.Process(), {}, time.monotonic()
        was, changed = None, -1e9
        while not self._stop:
            time.sleep(1)
            now, used = time.monotonic(), 0.0
            self._reopen(now)
            try:
                procs = [me, *me.children(recursive=True)]
            except psutil.Error:
                procs = [me]
            for p in procs:
                try:
                    c = sum(p.cpu_times()[:2])
                except psutil.Error:
                    continue
                used += max(0.0, c - seen.get(p.pid, c))
                seen[p.pid] = c
            k = self.governor.knobs()
            T = self.metrics
            recent = lambda n: (lambda v: sorted(v)[len(v) // 2] if v else None)(list(T.values.get(n, ()))[-40:])
            live = any(s.state == 'live' for s in self.sources) and T.rate('poses') > 0
            one = max((t.took for t in self.trackers), default=0) if live else None
            fps = min(self.cfg['tracking']['track_fps'] * k['rate'], max((s.fps or 1e9 for s in self.sources), default=1e9))
            m = {**meter.read(), 'cpu': 100 * used / (now - last) / (os.cpu_count() or 1), 'delay': recent('camera to picture' if T.rate('frames out') else 'camera to pose') if live else None,
                 'busy': one * fps / 1000 if one else None}
            last, self.load = now, m
            L = self.cfg['limits']
            # Another chip is tried before quality goes down. While a lent one works, the link watches the speed.
            lent = self.helper('pose')
            if lent is not was:
                was, changed = lent, now
            c = {**m, 'busy': None, 'delay': None} if lent else m
            if self.chips.tick({**c, 'delay_limit': L['delay_ms'], 'gpu_limit': L['gpu_percent'], 'cpu_limit': L['cpu_percent']}, now, self.governor.settled()) or any(t.moving for t in self.trackers) or now - changed < 3:
                self.governor.wait()
            self.governor.tick(m, now)

    def helper(self, kind):
        return self.link.helper(kind) if self.link else None

    @property
    def body_model(self):
        return self.cfg['tracking']['model']

    def lend_room(self):
        return self.chips.lend_room(getattr(self, 'load', {}).get('delay'), self.cfg['limits']['delay_ms'], max((s.fps or 0 for s in self.sources), default=0) or None)

    def chip(self):
        """Which chip tracks, and why. 'lent' is there while another computer's does the work and the rest of it stands by."""
        s, p = self.chips.status(), self.helper('pose')
        if p:
            n = p.network()
            s['lent'] = {'from': p.name, 'kind': p.lends.get('kind') or 'chip', 'name': p.lends.get('name') or '', 'whole_picture_ms': round(p.whole(), 1), 'network_ms': n['usual_ms'], 'here_ms': next((c['picture_ms'] for c in s['measured'] if c['device'] == s['first_choice'] and c['picture_ms']), None)}
        return s

    def _link(self):
        c = self.cfg['link']
        if self.link:
            self.link.stop()
            self.link = None
        if c['on']:
            from .link import LinkServer, new_code
            if not c['code']:
                self.cfg.change({'link': {'code': new_code()}}, 'the app')
            try:
                self.link = LinkServer(self, c['port'], self.cfg['link']['code'])
            except OSError as e:
                self.metrics.event('error', f"Other computers can't join: port {c['port']} is not free ({e.strerror}).")

    def on_link_motion(self, peer, d):
        m = None
        if d:
            m = Motion.parse(d)
            m.t = min(time.monotonic(), peer.clock.ours(m.t))
            self.metrics.count('poses from another computer')
            self.metrics.time(f'camera to pose ({peer.name})', (time.monotonic() - m.t) * 1000)
        self.on_motion(f'computer {peer.name}', m, 9)

    def _osc_in(self):
        if self.osc:
            self.osc.stop()
            self.osc = None
        if self.cfg['osc_in']['on']:
            try:
                self.osc = OscIn(self.cfg['osc_in']['port'], self.metrics)
            except OSError:
                self.metrics.event('error', f"OSC input is off: port {self.cfg['osc_in']['port']} is taken by another program.")

    def _hotkeys(self):
        if self.hotkeys:
            self.hotkeys.stop()
        self.hotkeys = Hotkeys(self.cfg['hotkeys'], lambda text, mode: self.performer.run(text, 'you', mode), self.metrics)

    def _plugins(self, names):
        for n in names:
            if n in self.plugins:
                self.plugins.pop(n).stop()
            if self.cfg[n]['on']:
                try:
                    self.plugins[n] = load_plugin(n, self, self.cfg[n]).start()
                except Exception as e:
                    self.metrics.event('error', f'{n} could not start: {str(e)[:200]}')

    def _subtitles(self, what):
        p = self.plugins.get('subtitles')
        if not p:
            raise ValueError('Subtitles are off.')
        p.command(what)

    def _phones(self):
        if self.phones:
            self.phones.stop()
            self.phones = None
        if self.cfg['phones']['on']:
            from .phones import Phones
            try:
                self.phones = Phones(self.cfg['phones']['port'], self.metrics)
            except OSError as e:
                self.metrics.event('error', str(e))

    def _chat(self):
        if self.chat:
            self.chat.stop()
            self.chat = None
        if self.cfg['chat']['on']:
            from .chat.twitch import Twitch
            self.chat = Twitch(self.cfg['chat'], self.performer, self.metrics, captions=self.cfg['subtitles']['twitch'])

    # ---- commands that reach outside the performer
    def _show(self, name, on):
        have = {n.lower(): n for n in self.server.stage_info.get('parts', [])} if self.server else {}
        if name.lower() not in have:
            raise ValueError(f'The avatar has no part called "{name}". It has: {", ".join(list(have.values())[:40]) or "none loaded yet"}.')
        self.shown[have[name.lower()]] = on
        self.server.to_stage({'type': 'show', 'shown': self.shown})

    def _skin(self, name):
        """Swap textures: pictures in data/skins/<name>/, each named after the material it goes on. 'off' puts them back."""
        if name != 'off' and not self.skin_files(name):
            have = sorted(os.listdir(os.path.join(home(), 'skins'))) if os.path.isdir(os.path.join(home(), 'skins')) else []
            raise ValueError(f'There is no skin "{name}". Yours: {", ".join(have) or "none yet"}.')
        self.skin = '' if name == 'off' else name
        self.server.to_stage({'type': 'skin', 'skin': self.skin_message()})

    def skin_files(self, name):
        d = os.path.join(home(), 'skins', name)
        return {os.path.splitext(f)[0]: os.path.join(d, f) for f in sorted(os.listdir(d)) if f.lower().endswith(('.png', '.jpg', '.jpeg', '.webp'))} if name and os.path.isdir(d) else {}

    def skin_message(self):
        from urllib.parse import quote
        return {m: f'/skin?m={quote(m)}&s={quote(self.skin)}&v={int(os.path.getmtime(p))}&k={self.server.token}' for m, p in self.skin_files(self.skin).items()}

    def _param(self, name, value):
        o = self.outputs.get('vrchat')
        if not o:
            raise ValueError('Turn the VRChat output on first.')
        if not self.cfg['control']['into_vrchat']:
            raise ValueError('Commands stay out of VRChat until you allow them with control.into_vrchat.')
        o.param(name, value)

    # ---- sound
    def _rigmesh_control(self):
        if self.rigmesh_control is not None:
            self.rigmesh_control.stop()
            self.rigmesh_control = None
        rc = self.cfg['rigmesh']
        if not rc.get('control'):
            return
        import secrets
        from .rigmesh_control import RigmeshControlServer
        token = os.environ.get('RIGMESH_CONTROL_TOKEN') or os.environ.get('RIGMESH_IPC_TOKEN') or secrets.token_urlsafe(24)
        try:
            self.rigmesh_control = RigmeshControlServer(self, token=token, host='127.0.0.1', port=int(rc.get('control_port', 0))).start()
        except OSError as e:
            self.metrics.event('error', f"Rigmesh control is off: port {rc.get('control_port', 0)} is not free ({e.strerror}).")

    def _ears(self):
        lips = Lips(self.cfg['audio'], self.metrics, rigmesh_cfg=self.cfg['rigmesh'])
        lips.tap = lambda x: self.bus.emit('sound', x)
        try:
            with open(os.path.join(home(), 'voice.json')) as f:
                for k, v in json.load(f).items():
                    if k in MOUTH and v:
                        lips.ear.samples[k] = np.array(v, float)
        except (OSError, ValueError):
            pass
        return lips

    def teach(self, vowel):
        got = self.lips.teach(vowel)
        p = os.path.join(home(), 'voice.json')
        try:
            with open(p) as f:
                d = json.load(f)
        except (OSError, ValueError):
            d = {}
        d.update(got)
        with open(p, 'w') as f:
            json.dump(d, f)
        return {'learned': vowel}

    def microphones(self):
        from .lips import microphones
        return {'inputs': [{'setting': a, 'name': b} for a, b in microphones()]}

    # ---- avatar
    def avatar_report(self):
        i = self.server.stage_info
        if not i:
            return {'loaded': False, 'note': 'The avatar has not been drawn yet.'}
        prof = lipfix.load(self.avatar_path())
        return {'loaded': bool(i.get('ok')), **{k: v for k, v in i.items() if k not in ('type', 'shapes', 'measured', 'ok')}, 'shape_key_names': sorted(i.get('shapes') or {}),
                'connected': prof.get('map', {}), 'boosted': prof.get('gain', {}), 'lip_sync_problems': lipfix.report(i, prof) if i.get('ok') else []}

    def fix_lips(self):
        i = self.server.stage_info
        if not i.get('ok'):
            raise ValueError('Load an avatar first.')
        before = len(lipfix.report(i, lipfix.load(self.avatar_path())))
        prof = lipfix.propose(i)
        lipfix.save(self.avatar_path(), prof)
        self.server.to_stage(self.stage_config())
        self.metrics.event('info', 'Lip sync was matched to this avatar.')
        return {'profile': prof, 'problems_before': before, 'problems_now': lipfix.report(i, prof)}

    # ---- for programs
    def safe_settings(self):
        from .sources import redact
        d = json.loads(json.dumps(self.cfg.data))
        d['link']['code'] = '(hidden)' if d['link']['code'] else ''
        for s in d['sources']:
            s['input'] = redact(s['input'])
        for k in ('audio', 'subtitles'):
            d[k]['input'] = redact(d[k]['input'])
        d['subtitles']['obs']['password'] = '(hidden)' if d['subtitles']['obs']['password'] else ''
        d['subtitles'].update(words=len(d['subtitles']['words']), block=len(d['subtitles']['block']))
        d['chat']['client_id'] = '(hidden)' if d['chat']['client_id'] else ''
        return {'settings': d}

    def save_report(self):
        import re
        s = self.status()
        for p in s['plugins'].values():
            p.pop('last', None)
        if s['chat']:
            s['chat'].update(code=None, channel='(hidden)', state=re.sub('listening to .*', 'listening', s['chat']['state']))
        d = {'version': __version__, 'status': s, 'findings': self.diagnose()['findings'], 'events': list(self.metrics.events), 'settings': self.safe_settings()['settings']}
        # Addresses and file paths say where someone lives on their network and what their account is called.
        for x in d['settings']['sources'] + d['status']['cameras'] + [d['settings']['audio'], d['settings']['subtitles'], d['status']['sound']]:
            for k in ('input', 'source'):
                if k in x:
                    x[k] = re.sub(r'(?<=://).*', '(hidden)', x[k]) if '://' in x[k] else re.sub(r'.*[\\/]', '(folder)/', x[k])
        t = json.dumps(d, indent=1, default=str)
        t = re.sub(r'\b\d{1,3}(\.\d{1,3}){3}\b', '(address)', t)
        t = re.sub(r'[A-Za-z]:\\\\[^"]*\\\\|/(home|Users)/[^"]*/', '(folder)/', t)
        t = re.sub(r'\w+://[^\s"]+', '(address)', t)
        for n in {c['name'] for c in s['other_computers']} | {x.name for x in (self.link.known if self.link else ())}:
            t = t.replace(json.dumps(n)[1:-1], '(computer)')
        p = os.path.join(home(), 'reports', time.strftime('report-%Y%m%d-%H%M%S.json'))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, 'w') as f:
            f.write(t)
        return {'file': p}

    # ---- motion
    def on_camera(self, m):
        if m is not None:
            m = self.settle(m, time.monotonic())
        else:
            self.settle.forget()
        h = self.hybrid
        h.camera(m) if h else self.on_motion('camera', m)

    def _hybrid(self):
        """Headset, controllers and trackers from SteamVR, combined with the cameras."""
        old, self.hybrid = self.hybrid, None
        if old:
            old.stop()
            self.on_motion('camera', None)
        if self.cfg['hybrid']['on']:
            from .trackers.hybrid import Hybrid
            from .trackers.reader import SteamVr
            vr = self.simulation.world.vr if self.simulation else None
            self.hybrid = Hybrid(self.cfg['hybrid'], self.cfg['tracking'], lambda m: self.on_motion('camera', m), self.metrics, lambda take: SteamVr(take, self.metrics, vr), min(60, self.cfg['fps'])).start()

    def on_motion(self, name, m, priority=10, camera=True):
        with self.cond:
            self.layers[name] = (priority, m, camera)
            self.fresh = True
            self.cond.notify()

    def _loop(self):
        last = ''
        while not self._stop:
            try:
                self._step()
            except Exception as e:  # one bad moment must not freeze the avatar for good
                text = f'A picture of movement was skipped: {type(e).__name__}: {str(e)[:120]}'
                self.metrics.count('mixing errors')
                if text != last:
                    self.metrics.event('error', text)
                last = text
                time.sleep(0.02)

    def _step(self):
        osc = self.osc
        with self.cond:
            self.cond.wait_for(lambda: self.fresh or self._stop, 0.016 if self.settle.busy else 0.033 if self.lips.on or self.performer.moves or self.performer.raw or self.osc else 0.05 if self.cfg['idle'] else 0.25)
            self.fresh = False
        more = self.settle.more(time.monotonic())
        if more and self.hybrid:
            self.hybrid.eased_camera(more)
        with self.cond:
            have = self.layers.get('camera')
            if more and not self.hybrid and have and have[1] and more.t >= have[1].t:
                self.layers['camera'] = (have[0], more, have[2])
            layers = [(n, p, m, cam) for n, (p, m, cam) in self.layers.items()]
        t, now = time.perf_counter(), time.monotonic()
        if self.cfg['idle']:
            layers.append(('idle', 0, idle(now), False))
        hands = {}
        if osc:
            o = osc.motion(now)
            hands = o.extra.get('hands', {}) if o else {}
            layers.append(('osc', 15, o, False))
        st, tall = self.cfg['tracking']['strength'], self.cfg['tracking']['height']
        layers = [(n, p, scaled(x, st, tall) if x and cam else x, cam) for n, p, x, cam in layers]
        ai = self.performer.motion(now)
        layers.append(('ai', 20, ai, False))
        flip = self.cfg['mirror']  # for viewers only: a camera's left becomes the picture's left
        m = self.mixer.mix([(n, p, mirrored(x) if x and cam and flip else x) for n, p, x, cam in layers], now)
        m.bones.update(hands)
        self.lips.apply(m, max((t.quality['face_pixels'] for t in self.trackers), default=0))
        self.last = m
        rec = self.performer.recorder
        if rec:
            try:
                if not rec.add(m, now):
                    self.performer.recorder = None
            except (OSError, ValueError) as e:
                self.performer.recorder = None
                self.metrics.event('error', f'The recording stopped: {e}')
        self.metrics.time('mixing', (time.perf_counter() - t) * 1000)
        self.server.to_stage(m.message())
        if self.on_mixed:
            self.on_mixed(m)
        outs = list(self.outputs.values())
        body = m
        if self.server.wants('avatar'):
            self.server.to_readers('avatar', m)
        if any(o.name != 'VMC' for o in outs) or self.server.wants('you'):
            # VRChat and SteamVR get the real you, not the mirror image, and no AI commands unless you allow it.
            into = self.cfg['control']['into_vrchat']
            body = self.true_mixer.mix([x[:3] for x in layers if x[0] != 'idle' and (x[0] != 'ai' or into)], now)
            body.bones.update(hands)
            for k in MOUTH:
                body.expr[k] = m.expr.get(k, 0.0)
            body.extra = dict(body.extra)
            if into and ai:
                if body.joints is None:
                    body.joints = joints_from(body.bones, self.cfg['tracking']['height'])
                if 'walk' in ai.extra:
                    body.extra['walk'] = ai.extra['walk']
            if osc:
                body.extra['controls'] = osc.control(now)
            if self.server.wants('you'):
                self.server.to_readers('you', body)
        lining_up = self.hybrid and 'to_vr' not in body.extra and self.hybrid.around()
        for o in outs:
            if lining_up and o.name == 'SteamVR':
                continue  # trackers go into the headset's own space, once that is known
            try:
                o.send(m if o.name == 'VMC' else body)
            except (OSError, KeyError) as e:
                self.metrics.event('warning', f'{o.name}: {type(e).__name__} {e}')

    # ---- what the server asks
    def avatar_path(self):
        a = self.cfg['avatar']
        return a if a and a != 'off' and os.path.isfile(a) else os.path.join(ROOT, 'sample.vrm')

    def stage_config(self):
        p = self.avatar_path()
        c = self.cfg
        return {'type': 'config', 'avatar': f'/avatar.vrm?v={int(os.path.getmtime(p))}-{abs(hash(p)) % 10**8}&k={self.server.token}', **{k: c[k] for k in ('width', 'height', 'fps', 'framing', 'yaw', 'zoom', 'raise', 'background')}, 'profile': lipfix.load(p), 'shown': self.shown, 'skin': self.skin_message(), 'quality': self.draw}

    def on_stage(self, d):
        pass

    def change(self, d, who='you'):
        with self.lock:
            before = self.cfg.data
            after = self.cfg.change(d, who)
            self._apply(before, after)
            return {'config': self.cfg.data}  # with what the app adds by itself, such as a new pairing code

    def swap(self, cfg):
        """Run on other settings, as a simulation does."""
        with self.lock:
            before, self.cfg = self.cfg.data, cfg
            self._apply(before, cfg.data)

    def simulate(self, name, **how):
        from .sim.run import Simulation
        with self.lock:
            return Simulation(self, name, **how).start()

    def undo(self):
        with self.lock:
            before = self.cfg.data
            self.cfg.undo()
            self._apply(before, self.cfg.data)
            return {'config': self.cfg.data}

    def _apply(self, a, b):
        if a['avatar'] != b['avatar'] and b['avatar'] not in ('', 'off') and not os.path.isfile(b['avatar']):
            self.metrics.event('error', 'That avatar file is not there, so the sample avatar is showing.')
        if a['audio'] != b['audio'] or (b['audio']['input'].lower().startswith('rigmesh:') and a['rigmesh'] != b['rigmesh']):
            self.lips.stop()
            self.lips = self._ears()
        if any(a[k] != b[k] for k in ('sources', 'tracking', 'rigmesh')) or 'stream' in (a['audio']['input'], b['audio']['input']) and a['audio'] != b['audio']:
            self._sources()
        if a['rigmesh'].get('control') != b['rigmesh'].get('control') or a['rigmesh'].get('control_port') != b['rigmesh'].get('control_port'):
            self._rigmesh_control()
        if a['outputs'] != b['outputs']:
            self._outputs()
        if a['hybrid']['on'] != b['hybrid']['on'] or a['fps'] != b['fps'] and b['hybrid']['on']:
            self._hybrid()
        elif self.hybrid and (a['hybrid'] != b['hybrid'] or a['tracking'] != b['tracking']):
            self.hybrid.set(b['hybrid'], b['tracking'])
        if a['osc_in'] != b['osc_in']:
            self._osc_in()
        if a['hotkeys'] != b['hotkeys']:
            self._hotkeys()
        self._plugins([n for n in PLUGINS if a[n] != b[n]])
        if a['phones'] != b['phones']:
            self._phones()
        if a['chat'] != b['chat'] or a['subtitles']['twitch'] != b['subtitles']['twitch']:
            self._chat()
        if a['limits'] != b['limits']:
            self.governor.set(b['limits'])
        if a['link'] != b['link']:
            self._link()
        self.server.to_stage(self.stage_config())

    def action(self, d):
        if d.get('do') == 'recenter':
            for t in self.trackers:
                t.recenter()
            if self.hybrid:
                self.hybrid.recenter()
            return {}
        if d.get('do') in ('stop_control', 'allow_control'):
            return self.performer.halt(d['do'] == 'stop_control')
        if d.get('do') == 'subtitle_link':
            return {'link': f"{self.server.address}/subtitles?k={self.keys.keys['view']}"}
        if d.get('do') == 'deck_key':
            return {'key': self.keys.keys['deck']}
        if d.get('do') == 'phone_link':
            if not self.phones:
                raise ValueError('Turn phone cameras on first.')
            n = min(4, max(1, int(d.get('camera', 1))))
            return {'link': self.phones.link(n), 'qr': self.phones.qr(n)}
        if d.get('do', '').startswith('chat_'):
            if not self.chat:
                raise ValueError('Turn chat actions on first.')
            return {'chat_sign_in': self.chat.sign_in, 'chat_sign_in_captions': lambda: self.chat.sign_in(True), 'chat_sign_out': self.chat.sign_out, 'chat_pause': lambda: self.chat.director.pause(True), 'chat_go_on': lambda: self.chat.director.pause(False)}[d['do']]()
        raise ValueError('There is no action by that name.')

    # ---- looking inside
    def status(self):
        import psutil
        me = psutil.Process()
        if not hasattr(self, '_ps'):
            self._ps = {}
        procs = [me]
        try:
            procs += me.children(recursive=True)
        except psutil.Error:
            pass
        cpu, mem = {'app': 0.0, 'renderer': 0.0}, {'app': 0, 'renderer': 0}
        for p in procs:
            k = 'app' if p.pid == me.pid else 'renderer'
            q = self._ps.setdefault(p.pid, p)
            try:
                cpu[k] += q.cpu_percent()
                mem[k] += q.memory_info().rss
            except psutil.Error:
                self._ps.pop(p.pid, None)
        return {'cameras': [{**s.status(), 'tracking': t.quality, 'device': t.pose.marks.device} for s, t in zip(self.sources, self.trackers)], 'chip': self.chip(), 'trackers': self.hybrid.status() if self.hybrid else None,
                'camera_team': self.team.status() if self.team else {}, 'other_computers': self.link.status() if self.link else [],
                'rigmesh': self.rigmesh_status(),
                'sound': self.lips.status(), 'quality': self.governor.status(), 'load': {k: round(v, 1) if isinstance(v, float) else v for k, v in getattr(self, 'load', {}).items()},
                'chat': self.chat.status() if self.chat else None,
                'plugins': {n: p.status() for n, p in self.plugins.items()}, 'phones': self.phones.status() if self.phones else None,
                'hotkeys': self.hotkeys.state if self.hotkeys else 'off',
                'osc_input': self.osc.status() if self.osc else None, 'control': {**self.performer.status(), 'on': self.cfg['control']['on']},
                'parts': {k: round(v, 2) for k, v in (self.last.live if self.last else {}).items()},
                'avatar': {k: v for k, v in self.server.stage_info.items() if k not in ('shapes', 'measured')}, 'renderer': {'running': bool(self.renderer and self.renderer.running), 'connected': self.server.stage is not None, **{k: v for k, v in self.server.stage_stats.items() if k != 'type'}},
                'simulation': self.simulation.name if self.simulation else None, 'outputs': self.hub.status() + [o.status() for o in self.outputs.values()],
                'cpu_percent_of_one_core': {k: round(v, 1) for k, v in cpu.items()}, 'memory_mb': {k: round(v / 1e6) for k, v in mem.items()}, 'computer': {'cores': os.cpu_count(), 'system': sys.platform},
                **self.metrics.snapshot()}

    def rigmesh_status(self):
        """Sanitized Rigmesh offload status (no tokens, IPs, paths, or frame data)."""
        rc = self.cfg['rigmesh']
        models_out = []
        for t in self.trackers:
            for item in t.rigmesh_status():
                models_out.append({'camera': t.name, **item})
        configured = bool(self.rigmesh_client is not None or any(t.rigmesh is not None for t in self.trackers))
        connected = any(m.get('remote_runs', 0) > 0 and not m.get('cooling_down', False) for m in models_out)
        return {'on': bool(rc['on']), 'workloads': rc['workloads'], 'configured': configured, 'connected': connected, 'models': models_out,
                'control': self.rigmesh_control.status() if self.rigmesh_control is not None else {'on': bool(rc.get('control')), 'running': False, 'port': 0}}

    def diagnose(self):
        from .diagnose import findings
        a = self.avatar_report()
        return {'findings': findings(self.status(), self.cfg.data, self.metrics) + a.get('lip_sync_problems', [])}
