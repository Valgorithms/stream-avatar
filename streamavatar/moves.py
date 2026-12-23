"""Scripted movement: a one-line command language, scripts made of those lines, saved poses, and recordings.

Stream decks, hotkeys, OSC, scripts and AI all use the same commands, so they share one path and one set of rules.
Scripts only list movements. They can't read other files, run programs or send anything out, so shared ones are safe to try.
"""
import json
import math
import os
import re
import shlex
import threading
import time

from . import quat as Q
from .models import home
from .motion import BONES, GROUP_OF, GROUPS, Motion

EMOTIONS = ('neutral', 'happy', 'sad', 'angry', 'relaxed', 'surprised')
SHAPES = ('open', 'relaxed', 'fist', 'point', 'peace', 'thumbs_up')
HELP = {
    'gesture': 'gesture wave right', 'pose': 'pose hands_on_hips for 5 ease 0.4', 'emotion': 'emotion happy 0.8 for 4', 'look': 'look 25 5 for 2', 'hand': 'hand left peace for 3',
    'say': 'say "Hello there" for 1.2', 'walk': 'walk 1 0 for 2', 'turn': 'turn leftUpperArm 0 0 -40 for 2 ease 0.3', 'show': 'show Hat', 'hide': 'hide Hat', 'skin': 'skin night',
    'param': 'param Tail 1', 'sound': 'sound hello.wav', 'play': 'play my_dance', 'strength': 'strength 0.8', 'subtitles': 'subtitles hide', 'stop': 'stop',
}
MAX_LINES, MAX_FOR = 2000, 3600.0


class MoveError(ValueError):
    pass


def _num(x, what, lo, hi):
    try:
        v = float(x)
    except ValueError:
        raise MoveError(f'{what} needs a number, not "{x}".') from None
    if not (lo <= v <= hi):
        raise MoveError(f'{what} must be between {lo:g} and {hi:g}.')
    return v


def _name(x):
    if not re.fullmatch(r'[\w][\w \-]{0,39}', x):
        raise MoveError('A name has up to 40 letters, numbers, spaces, - or _.')
    return x


def parse(line):
    """One command to a dictionary. Raises MoveError with a plain reason."""
    try:
        w = shlex.split(line, comments=True)
    except ValueError:
        raise MoveError('A quotation mark is missing.') from None
    if not w:
        raise MoveError('There is no command here.')
    k, a, opt = w[0].lower(), w[1:], {}
    if k not in HELP:
        raise MoveError(f'There is no command "{w[0]}". Commands: {", ".join(HELP)}.')
    while len(a) >= 2 and a[-2] in ('for', 'ease') and k in ('pose', 'emotion', 'look', 'hand', 'say', 'walk', 'turn'):
        opt['seconds' if a[-2] == 'for' else 'ease'] = _num(a[-1], a[-2], 0, MAX_FOR if a[-2] == 'for' else 10)
        a = a[:-2]
    most = {'gesture': (1, 2), 'pose': (1, 1), 'emotion': (1, 2), 'look': (1, 2), 'hand': (2, 2), 'say': (1, 1), 'walk': (0, 2), 'turn': (4, 4), 'show': (1, 1), 'hide': (1, 1), 'skin': (1, 1), 'param': (2, 2),
            'sound': (1, 1), 'play': (1, 1), 'strength': (1, 1), 'subtitles': (1, 1), 'stop': (0, 0)}[k]
    if not most[0] <= len(a) <= most[1]:
        raise MoveError(f'"{k}" is written like this: {HELP[k]}')
    d = {'do': k, **opt}
    if k == 'gesture':
        d['name'] = a[0]
        if len(a) > 1:
            if a[1] not in ('left', 'right'):
                raise MoveError('The side is left or right.')
            d['side'] = a[1]
    elif k in ('pose', 'play', 'skin'):
        d['name'] = _name(a[0])
    elif k == 'emotion':
        if a[0] not in EMOTIONS:
            raise MoveError(f'The emotions are {", ".join(EMOTIONS)}.')
        d.update(name=a[0], strength=_num(a[1], 'The strength', 0, 1) if len(a) > 1 else 1.0)
    elif k == 'look':
        d.update(yaw=_num(a[0], 'Sideways', -60, 60), pitch=_num(a[1], 'Up', -35, 35) if len(a) > 1 else 0.0)
    elif k == 'hand':
        if a[0] not in ('left', 'right') or a[1] not in SHAPES:
            raise MoveError(f'"hand" needs left or right, then one of {", ".join(SHAPES)}.')
        d.update(side=a[0], shape=a[1])
    elif k == 'say':
        d['text'] = a[0][:500]
    elif k == 'walk':
        d.update(forward=_num(a[0], 'Forward', -1, 1) if a else 1.0, turn=_num(a[1], 'Turn', -1, 1) if len(a) > 1 else 0.0)
    elif k == 'turn':
        if a[0] not in GROUP_OF:
            raise MoveError(f'There is no bone "{a[0]}". Bones: {", ".join(b for b in BONES if "Index" not in b and "Middle" not in b and "Ring" not in b and "Little" not in b)}, and fingers.')
        d.update(bone=a[0], xyz=[_num(x, 'A turn', -180, 180) for x in a[1:]])
    elif k in ('show', 'hide'):
        d['name'] = a[0][:80]
    elif k == 'param':
        if not re.fullmatch(r'[\w/ .\-]{1,80}', a[0]) or '..' in a[0]:
            raise MoveError('That is not an avatar parameter name.')
        d.update(name=a[0], value={'on': True, 'true': True, 'off': False, 'false': False}.get(a[1].lower()) if a[1].lower() in ('on', 'off', 'true', 'false') else _num(a[1], 'The value', -1000, 1000))
    elif k == 'sound':
        if not re.fullmatch(r'[\w][\w \-]{0,60}\.(wav|mp3|ogg|flac|m4a)', a[0], re.I):
            raise MoveError('A sound is a file in the moves folder, such as hello.wav.')
        d['name'] = a[0]
    elif k == 'subtitles':
        if a[0] not in ('on', 'off', 'hide'):
            raise MoveError('"subtitles" needs on, off or hide.')
        d['value'] = a[0]
    elif k == 'strength':
        d['value'] = _num(a[0], 'Strength', 0, 1.5)
    return d


def slot(d):
    """What a command occupies, so pressing a button again can let go of just that."""
    return {'hand': f"{d.get('side')}Fingers", 'play': 'play', 'turn': 'turn ' + str(d.get('bone'))}.get(d['do'], d['do'])


class Script:
    """Lines of `time command`. A time is seconds from the start, or +seconds after the line before. No time: together with the line before."""

    def __init__(self, text, name='script'):
        self.name, self.steps, self.loop, self.end = name, [], 1, 'release'
        lines = text.replace('\r', '').split('\n')
        if len(lines) > MAX_LINES:
            raise MoveError(f'A script has at most {MAX_LINES} lines.')
        at, last = 0.0, 0.0
        for i, line in enumerate(lines, 1):
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            try:
                m = re.match(r'(\+?)(\d+(?:\.\d+)?)\s+(.*)', line)
                if m:
                    at = at + float(m[2]) if m[1] else float(m[2])
                    if at < last:
                        raise MoveError('This line is earlier than the one before it.')
                    if at > MAX_FOR:
                        raise MoveError('A script lasts at most an hour.')
                    last, line = at, m[3]
                w = line.split()
                if w[0] == 'loop' and len(w) == 2:
                    self.loop = 0 if w[1] == 'forever' else int(_num(w[1], 'loop', 1, 10000))
                elif w[0] == 'end' and len(w) == 2 and w[1] in ('hold', 'release'):
                    self.end = w[1]
                elif w[0] == 'wait' and len(w) == 1:
                    pass  # only here to give the script its length
                else:
                    self.steps.append((at, parse(line)))
            except MoveError as e:
                raise MoveError(f'Line {i}: {e}') from None
        self.length = max(at, max((t + d.get('seconds', 0) for t, d in self.steps), default=0), 0.1)
        if not self.steps:
            raise MoveError('The script has no commands in it.')


class Library:
    """Everything saved, as plain text files in data/moves."""

    def __init__(self, folder=None):
        self.dir = folder or os.path.join(home(), 'moves')
        os.makedirs(self.dir, exist_ok=True)

    def _p(self, name, end):
        return os.path.join(self.dir, _name(name) + end)

    def names(self):
        out = {'poses': [], 'scripts': [], 'recordings': [], 'sounds': []}
        for f in sorted(os.listdir(self.dir)):
            for end, k in (('.pose.json', 'poses'), ('.txt', 'scripts'), ('.rec.jsonl', 'recordings')):
                if f.endswith(end):
                    out[k].append(f[:-len(end)])
            if f.lower().endswith(('.wav', '.mp3', '.ogg', '.flac', '.m4a')):
                out['sounds'].append(f)
        return out

    def save_pose(self, name, m, parts=None):
        bones = [b for g, bs in GROUPS.items() if not parts or g in parts for b in bs]
        d = {'bones': {b: [round(float(x), 4) for x in m.bones[b]] for b in bones if b in m.bones}, 'expr': {k: round(float(v), 3) for k, v in m.expr.items() if v > .02 and not k.startswith('blink')} if not parts or 'face' in parts else {}}
        with open(self._p(name, '.pose.json'), 'w', encoding='utf-8') as f:
            json.dump(d, f, indent=1)
        return {'saved': name, 'bones': len(d['bones'])}

    def pose(self, name):
        try:
            with open(self._p(name, '.pose.json'), encoding='utf-8') as f:
                return Motion.parse(json.load(f))
        except OSError:
            return None
        except (ValueError, AttributeError):
            raise MoveError(f'The pose "{name}" can\'t be read.') from None

    def save_script(self, name, text):
        s = Script(text, name)
        with open(self._p(name, '.txt'), 'w', encoding='utf-8', newline='\n') as f:
            f.write(text)
        return {'saved': name, 'steps': len(s.steps), 'seconds': round(s.length, 2)}

    def play(self, name):
        """A Script, or a list of (time, Motion)."""
        p = self._p(name, '.txt')
        if os.path.exists(p):
            with open(p, encoding='utf-8') as f:
                return Script(f.read(200_000), name)
        p = self._p(name, '.rec.jsonl')
        if os.path.exists(p):
            out = []
            with open(p, encoding='utf-8') as f:
                for line in f:
                    try:
                        m = Motion.parse(json.loads(line))
                    except (ValueError, AttributeError):
                        continue
                    if len(out) < 60 * 60 * 30:
                        out.append((m.t, m))
            if len(out) > 1:
                return out
        raise MoveError(f'There is no script or recording called "{name}".')

    def sound(self, name):
        p = os.path.join(self.dir, name)
        if not os.path.isfile(p):
            raise MoveError(f'The sound {name} is not in the moves folder.')
        return p


class Recorder:
    def __init__(self, path):
        self.f, self.t0, self.n, self.lock = open(path, 'w', encoding='utf-8'), None, 0, threading.Lock()

    def add(self, m, now, limit=600):
        with self.lock:
            if self.f.closed:
                return False
            self.t0 = now if self.t0 is None else self.t0
            if now - self.t0 > limit:
                self.f.close()
                return False
            d = m.message()
            d = {'t': round(now - self.t0, 3), **{k: d[k] for k in ('bones', 'root', 'expr', 'arkit', 'look', 'live')}}
            self.f.write(json.dumps(d, separators=(',', ':')) + '\n')
            self.n += 1
            return True

    def stop(self):
        with self.lock:
            self.f.close()
        return self.n


def play_sound(path, feed=None, stopped=lambda: False):
    """Play a sound file on the normal speakers. feed also gets the sound, so the lips can follow it."""
    import av
    import numpy as np
    import soundcard as sc
    re_, ear = av.AudioResampler(format='flt', layout='mono', rate=48000), av.AudioResampler(format='flt', layout='mono', rate=16000)
    with av.open(path) as box, sc.default_speaker().player(48000, channels=1, blocksize=1024) as out:
        for f in box.decode(audio=0):
            if stopped():
                return
            if feed:
                for r in ear.resample(f):
                    feed(r.to_ndarray().ravel())
            for r in re_.resample(f):
                out.play(np.asarray(r.to_ndarray().ravel()))


def euler(xyz):
    x, y, z = (math.radians(v) for v in xyz)
    return Q.mul(Q.mul(Q.axis((0, 1, 0), y), Q.axis((1, 0, 0), x)), Q.axis((0, 0, 1), z))


def between(frames, at):
    """The recorded movement at a moment, blended between its two nearest pictures."""
    import bisect
    ts = [t for t, _ in frames]
    i = min(len(frames) - 1, max(1, bisect.bisect_right(ts, at)))
    (t0, a), (t1, b) = frames[i - 1], frames[i]
    k = min(1.0, max(0.0, (at - t0) / max(1e-3, t1 - t0)))
    m = Motion(time.monotonic())
    m.bones = {n: Q.slerp(q, b.bones[n], k) if n in b.bones else q for n, q in a.bones.items()}
    near = b if k > .5 else a
    m.root = a.root * (1 - k) + b.root * k if a.root is not None and b.root is not None else near.root
    m.expr, m.arkit, m.look, m.live = dict(near.expr), dict(near.arkit), near.look, dict(near.live)
    return m
