"""Settings: one file, with every value checked and a default for all of it."""
import copy
import json
import os
import re
import shutil

from .models import home

DEFAULTS = {
    'sources': [],
    'avatar': '',
    'window': True,
    'width': 1280, 'height': 720, 'fps': 60,
    'framing': 'half', 'yaw': 0.0, 'zoom': 1.0, 'raise': 0.0, 'background': '',
    'mirror': True,
    'port': 8765,
    'tracking': {'device': 'auto', 'model': 'full', 'threads': 1, 'track_fps': 30, 'face': True, 'hands': True, 'smoothing': 1.0, 'height': 1.7, 'skip_still': True, 'brighten': True,
                 'lower_body': 'auto', 'people': 'auto', 'deadzone': {'head': 1.0, 'arms': 1.0, 'legs': 1.0},
                 'strength': {'head': 1.0, 'torso': 1.0, 'leftArm': 1.0, 'rightArm': 1.0, 'legs': 1.0}},
    'audio': {'input': 'off', 'mix': 'auto', 'delay_ms': 0, 'gain': 1.0},
    'outputs': {
        'spout': {'on': True, 'name': 'Stream Avatar'},
        'raw': {'on': True, 'port': 9550},
        'vmc': {'on': False, 'host': '127.0.0.1', 'port': 39539},
        'vrchat': {'on': False, 'host': '127.0.0.1', 'port': 9000, 'trackers': True, 'elbows': False, 'align': 'stream', 'walk': False, 'face': False, 'fingers': False},
        'steamvr': {'on': False, 'host': '127.0.0.1', 'port': 39570, 'headless': False, 'hands': 'auto', 'skeleton': 'scalar'},
    },
    'osc_in': {'on': False, 'port': 39600},
    'hybrid': {'on': False, 'prefer': {p: 'auto' for p in ('torso', 'head', 'leftArm', 'rightArm', 'legs', 'leftFingers', 'rightFingers')}, 'devices': {}},
    'link': {'on': False, 'port': 8766, 'code': '', 'screen_mbps': 18.0, 'priority': True},
    'rigmesh': {'on': False, 'state_dir': '', 'workloads': 'all', 'jpeg_quality': 90, 'timeout_ms': 250, 'control': False, 'control_port': 0},
    'subtitles': {'on': False, 'input': 'same', 'whisper_folder': '', 'whisper_device': 'CPU', 'words': {}, 'block': [], 'hold_seconds': 0.0, 'say': True, 'save': False,
                  'lines': 2, 'size': 44, 'show_seconds': 4.0, 'position': 'bottom', 'font': '', 'color': '#ffffff', 'back': 'rgba(0,0,0,0.75)',
                  'obs': {'on': False, 'host': '127.0.0.1', 'port': 4455, 'password': ''},
                  'twitch': {'on': False, 'when': 'always', 'prefix': '[CC]', 'gap_seconds': 4.0, 'account': 'mine'}},
    'phones': {'on': False, 'port': 8768},
    'idle': True,
    'auto_setup': True,
    'limits': {'adjust': True, 'cpu_percent': 0, 'gpu_percent': 0, 'delay_ms': 0, 'battery': 'save'},
    'hotkeys': {},
    'chat': {'on': False, 'client_id': '', 'queue': 5, 'gap_seconds': 1.0, 'person_seconds': 15.0, 'actions': []},
    'control': {'on': False, 'into_vrchat': False},
}
LIMITS = {'tracking.height': (0.5, 2.5), 'hold_seconds': (0, 60), 'lines': (1, 6), 'size': (10, 200), 'show_seconds': (1, 60), 'twitch.gap_seconds': (2, 60), 'queue': (1, 50), 'gap_seconds': (0, 60), 'person_seconds': (0, 3600), 'width': (64, 3840), 'height': (64, 2160), 'fps': (5, 144), 'zoom': (0.2, 6), 'raise': (-1, 1), 'yaw': (-180, 180), 'port': (1024, 65535),
          'track_fps': (2, 120), 'threads': (1, 16), 'smoothing': (0.05, 5), 'delay_ms': (-1000, 2000), 'gain': (0.05, 20), 'cpu_percent': (0, 100), 'gpu_percent': (0, 100), 'limits.delay_ms': (0, 5000), 'screen_mbps': (0.5, 200), 'rigmesh.jpeg_quality': (0, 100), 'rigmesh.timeout_ms': (10, 5000), 'rigmesh.control_port': (0, 65535), 'strength.head': (0, 3), 'torso': (0, 3), 'leftArm': (0, 3), 'rightArm': (0, 3), 'strength.legs': (0, 3), 'head': (0, 10), 'arms': (0, 10), 'legs': (0, 10)}
CHOICES = {'when': ('always', 'asked'), 'account': ('mine', 'other'), 'position': ('bottom', 'top'), 'people': ('auto', 'hold'), 'battery': ('save', 'ignore'), 'lower_body': ('auto', 'stand', 'sit'), 'framing': ('full', 'half', 'face'), 'model': ('lite', 'full', 'heavy'), 'align': ('stream', 'once', 'off'), 'mix': ('auto', 'audio', 'camera'), 'hands': None, 'skeleton': ('scalar', 'bones'), 'workloads': ('all', 'hand', 'pose,face,hand', 'pose,hand', 'pose', 'face', 'off')}


class ConfigError(ValueError):
    pass


def merge(base, new, where=''):
    out = copy.deepcopy(base)
    for k, v in new.items():
        at = f'{where}{k}'
        if k not in base:
            raise ConfigError(f'There is no setting called "{at}".')
        d = base[k]
        if isinstance(d, dict) and k not in ('hotkeys', 'words') and at != 'hybrid.devices':
            if not isinstance(v, dict):
                raise ConfigError(f'"{at}" needs a group of settings.')
            out[k] = merge(d, v, at + '.')
        elif k == 'sources':
            if not isinstance(v, list) or len(v) > 8:
                raise ConfigError('"sources" is a list of up to 8 inputs.')
            out[k] = [source(x) for x in v]
        elif at == 'hybrid.devices':
            out[k] = devices(d, v)
        elif k == 'actions':
            from .chat import actions
            out[k] = actions(v)
        elif k == 'words':
            if not isinstance(v, dict) or len(v) > 500 or not all(isinstance(a, str) and isinstance(b, str) and 0 < len(a) < 80 and len(b) < 80 for a, b in v.items()):
                raise ConfigError('"words" is a list of wrong and right words, such as {"mick a": "Mika"}.')
            out[k] = dict(v)
        elif k == 'block':
            if not isinstance(v, list) or len(v) > 500 or not all(isinstance(a, str) and a.strip() and len(a) < 80 for a in v):
                raise ConfigError('"block" is a list of words.')
            out[k] = list(v)
        elif k == 'hotkeys':
            out[k] = hotkeys(v)
        elif isinstance(d, bool):
            if not isinstance(v, bool) and k != 'hands':
                raise ConfigError(f'"{at}" is on or off (true or false).')
            out[k] = v
        elif isinstance(d, (int, float)):
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                raise ConfigError(f'"{at}" needs a number.')
            lo, hi = LIMITS.get('.'.join(at.split('.')[-2:]), LIMITS.get(k, (-1e6, 1e6)))
            if not lo <= v <= hi:
                raise ConfigError(f'"{at}" must be between {lo} and {hi}.')
            if at == 'rigmesh.control_port' and v != 0 and v < 1024:
                raise ConfigError('"rigmesh.control_port" must be 0 (automatic) or between 1024 and 65535.')
            out[k] = type(d)(v) if isinstance(d, float) else int(v)
        else:
            if not isinstance(v, str) or len(v) > 2000:
                raise ConfigError(f'"{at}" needs text.')
            if at.startswith('hybrid.prefer.') and v not in ('auto', 'devices', 'camera'):
                raise ConfigError(f'"{at}" is one of: auto, devices, camera.')
            if at == 'outputs.steamvr.hands' and v not in ('auto', 'on', 'off', 'fingers'):
                raise ConfigError(f'"{at}" is one of: auto, on, off, fingers.')
            if CHOICES.get(k) and v not in CHOICES[k]:
                raise ConfigError(f'"{at}" is one of: {", ".join(CHOICES[k])}.')
            out[k] = v
    return out


def devices(old, new):
    """Choices for single headsets, controllers and trackers. None forgets one; what isn't named stays."""
    from .trackers.hybrid import PART
    allowed = {'use': ('auto', 'off'), 'part': ('auto', *(p for p in PART if p not in ('head', 'leftHand', 'rightHand')), 'leftHand', 'rightHand'), 'guess': ('auto', 'yes', 'no')}
    if not isinstance(new, dict):
        raise ConfigError('"hybrid.devices" is a list of devices, such as {"tracker-1a2b": {"part": "hips"}}.')
    out = dict(old)
    for id, c in new.items():
        if c is None:
            out.pop(id, None)
            continue
        if not re.fullmatch(r'[a-z]+-\w{1,20}', str(id)) or not isinstance(c, dict):
            raise ConfigError(f'"{str(id)[:40]}" is not a device name. The names are on the control page and in "trackers".')
        for k, v in c.items():
            if v not in allowed.get(k, ()):
                raise ConfigError(f'For a device, "{str(k)[:20]}" is one of: {", ".join(allowed[k])}.' if k in allowed else f'A device has "use", "part" and "guess", not "{str(k)[:20]}".')
        out[id] = {**out.get(id, {}), **c}
    if len(out) > 64:
        raise ConfigError('That is more than 64 devices.')
    return out


def hotkeys(v):
    from .hotkeys import read
    from .moves import parse
    if not isinstance(v, dict) or len(v) > 60:
        raise ConfigError('"hotkeys" is a list of keys and commands, such as {"ctrl+alt+1": "gesture wave"}.')
    out = {}
    for key, text in v.items():
        text = str(text)
        read(key)  # raises a plain reason when it can't be used
        parse(text.split(' ', 1)[1] if text.split(' ', 1)[0] == 'toggle' and ' ' in text else text)
        out[key.lower().replace(' ', '')] = text
    return out


SOURCE = {'input': '', 'name': '', 'rotate': 0, 'fov': 60.0, 'tilt': None, 'delay_ms': 0, 'loop': True}


def source(x):
    if isinstance(x, (str, int)):
        x = {'input': str(x)}
    if not isinstance(x, dict) or not str(x.get('input', '')).strip():
        raise ConfigError('Each source needs an "input": a camera number, a file or an address.')
    bad = set(x) - set(SOURCE)
    if bad:
        raise ConfigError(f'A source has no setting called "{sorted(bad)[0]}".')
    out = {**SOURCE, **x, 'input': str(x['input'])}
    if out['rotate'] not in (0, 90, 180, 270):
        raise ConfigError('"rotate" is 0, 90, 180 or 270.')
    number = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)
    if not number(out['delay_ms']) or not -1000 <= out['delay_ms'] <= 5000:
        raise ConfigError('"delay_ms" is a number from -1000 to 5000.')
    if out['tilt'] is not None and not (number(out['tilt']) and -90 <= out['tilt'] <= 90):
        raise ConfigError('"tilt" is -90 to 90 degrees, or empty.')
    if not isinstance(out['name'], str) or len(out['name']) > 60 or not isinstance(out['loop'], bool):
        raise ConfigError('"name" is a short text, and "loop" is true or false.')
    from .sources import SourceError, parse
    try:
        parse(out['input'])
    except SourceError as e:
        raise ConfigError(str(e)) from None
    if not number(out['fov']) or not 20 <= out['fov'] <= 150:
        raise ConfigError('"fov" is the camera\'s wide angle in degrees, 20 to 150.')
    return out


class Config:
    def __init__(self, path=None):
        self.path, self.history = path or os.path.join(home(), 'settings.json'), []
        self.data, self.fresh = copy.deepcopy(DEFAULTS), not os.path.exists(self.path)
        self.problem = ''
        if os.path.exists(self.path):
            try:
                with open(self.path, encoding='utf-8-sig') as f:  # some editors put a mark at the start
                    d = json.load(f)
                if not isinstance(d, dict):
                    raise ConfigError('it holds no settings.')
                bad = []
                for k, v in d.items():  # one bad setting must not cost the person all the others
                    try:
                        self.data = merge(self.data, {k: v})
                    except (ValueError, TypeError, AttributeError) as e:
                        bad.append(str(e))
                if bad:
                    self.problem = f'Some of settings.json was left out: {" ".join(bad)} The file as it was is in settings.json.bad.'
            except (ValueError, OSError) as e:
                self.problem = f'settings.json could not be used, so the defaults are on: {e} The file as it was is in settings.json.bad.'
            if self.problem:
                try:
                    shutil.copyfile(self.path, self.path + '.bad')
                except OSError:
                    pass

        self.kept = self.data  # what the file holds; settings from the command line are for this run only

    def __getitem__(self, k):
        return self.data[k]

    def change(self, new, who='you', save=True):
        """Apply and save changes, keeping what they replaced so it can be undone."""
        after = merge(self.data, new)
        if save:
            self.history = (self.history + [{'who': who, 'before': self.data, 'kept': self.kept, 'changed': new}])[-20:]
            self.kept = merge(self.kept, new)
        self.data = after
        if save:
            self.save()
        return after

    def undo(self):
        if not self.history:
            raise ConfigError('There is nothing to undo.')
        h = self.history.pop()
        self.data, self.kept = h['before'], h['kept']
        self.save()
        return h

    def save(self):
        tmp = self.path + '.new'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(self.kept, f, indent=2)
        os.replace(tmp, self.path)
