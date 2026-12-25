"""Moves the avatar without a camera: idle life, and commands from an AI or any other program.

Commands are high level (wave, smile, look left, say this), because a language model is far too slow to
send joints. They are played here as smooth movement. A program that is fast enough can send raw poses.
"""
import math
import re
import threading
import time

import numpy as np

from . import quat as Q
from .motion import GROUP_OF, GROUPS, Motion, relaxed
from .moves import Library, Recorder, Script, between, euler, parse, play_sound, slot

X, Y, Z = (1, 0, 0), (0, 1, 0), (0, 0, 1)
SIDES = ('left', 'right')


def arm(side, down=68, forward=0, bend=14, swing=0, roll=0, hand=None):
    """One arm in degrees. down: 90 hangs, 0 is out to the side, -90 is straight up. forward: across the front.
    bend: elbow. swing: where a bent forearm goes, 0 forward, 90 up. roll: wrist."""
    s = 1 if side == 'left' else -1
    r = math.radians
    up = Q.mul(Q.axis(Y, -s * r(forward)), Q.axis(Z, -s * r(down)))
    up = Q.mul(up, Q.axis(X, -r(swing)))
    out = {f'{side}UpperArm': up, f'{side}LowerArm': Q.axis(Y, -s * r(bend)), f'{side}Hand': Q.axis(X, r(roll)) if hand is None else hand}
    return out


def fingers(side, shape):
    """Finger shapes: open, relaxed, fist, point, peace, thumbs_up."""
    d = -1 if side == 'left' else 1
    curls = {'open': (0, 0, 0, 0, 0), 'relaxed': (.2, .25, .3, .35, .4), 'fist': (.8, 1, 1, 1, 1), 'point': (.8, 0, 1, 1, 1), 'peace': (.8, 0, 0, 1, 1), 'thumbs_up': (-.2, 1, 1, 1, 1)}[shape]
    out = {}
    for f, c in zip(('Thumb', 'Index', 'Middle', 'Ring', 'Little'), curls):
        if f == 'Thumb':
            for j, k in (('Metacarpal', .35), ('Proximal', .6), ('Distal', .7)):
                out[f'{side}Thumb{j}'] = Q.axis((0, d, 0), c * k)
        else:
            for j, k in (('Proximal', 1.35), ('Intermediate', 1.6), ('Distal', 1.0)):
                out[f'{side}{f}{j}'] = Q.axis((0, 0, d), c * k + .04)
    return out


def head(yaw=0, pitch=0, tilt=0):
    """Degrees. yaw + is the avatar's left, pitch + is up."""
    q = Q.mul(Q.mul(Q.axis(Y, math.radians(yaw)), Q.axis(X, -math.radians(pitch))), Q.axis(Z, math.radians(tilt)))
    n = Q.scale(q, 0.4)
    return {'neck': n, 'head': Q.mul(Q.conj(n), q)}


def torso(bend=0, turn=0, lean=0):
    q = Q.mul(Q.mul(Q.axis(Y, math.radians(turn)), Q.axis(X, math.radians(bend))), Q.axis(Z, math.radians(lean)))
    return {'spine': Q.scale(q, 0.5), 'chest': Q.scale(q, 0.5)}


def _both(**k):
    return {**arm('left', **k), **arm('right', **k)}


# Each gesture: [(seconds from the start, turns)], played with easing. 'side' gestures take either hand.
def _wave(s):
    a, b = ({**arm(s, down=20, forward=15, bend=100, swing=80, roll=x), **fingers(s, 'open')} for x in (0, 0))
    a[f'{s}LowerArm'], b[f'{s}LowerArm'] = (Q.axis(Y, (-1 if s == 'left' else 1) * math.radians(x)) for x in (75, 115))
    return [(.45, a), (.7, b), (.95, a), (1.2, b), (1.45, a), (1.7, b), (2.0, a), (2.5, {})]


GESTURES = {
    'wave': (True, _wave, 'Wave with one hand.'),
    'raise_hand': (True, lambda s: [(.5, {**arm(s, down=-75, bend=8), **fingers(s, 'open')}), (2.0, {**arm(s, down=-75, bend=8), **fingers(s, 'open')}), (2.5, {})], 'Hold one hand up.'),
    'point': (True, lambda s: [(.4, {**arm(s, down=12, forward=72, bend=6), **fingers(s, 'point')}), (1.5, {**arm(s, down=12, forward=72, bend=6), **fingers(s, 'point')}), (2.0, {})], 'Point at the viewer.'),
    'thumbs_up': (True, lambda s: [(.4, {**arm(s, down=60, forward=40, bend=95, swing=25, roll=-80), **fingers(s, 'thumbs_up')}), (1.7, {**arm(s, down=60, forward=40, bend=95, swing=25, roll=-80), **fingers(s, 'thumbs_up')}), (2.2, {})], 'Give a thumbs up.'),
    'nod': (False, lambda s: [(.2, head(pitch=-16)), (.4, head(pitch=4)), (.6, head(pitch=-14)), (.85, head(pitch=2)), (1.1, {})], 'Nod yes.'),
    'shake_head': (False, lambda s: [(.2, head(yaw=22)), (.5, head(yaw=-22)), (.8, head(yaw=18)), (1.1, head(yaw=-10)), (1.4, {})], 'Shake the head no.'),
    'shrug': (False, lambda s: [(.35, {**_both(down=62, forward=25, bend=95, swing=5), 'leftShoulder': Q.axis(Z, .3), 'rightShoulder': Q.axis(Z, -.3), **head(tilt=9)}),
                                (1.1, {**_both(down=62, forward=25, bend=95, swing=5), 'leftShoulder': Q.axis(Z, .3), 'rightShoulder': Q.axis(Z, -.3), **head(tilt=9)}), (1.6, {})], 'Shrug.'),
    'bow': (False, lambda s: [(.7, {**torso(bend=42), **head(pitch=-12)}), (1.4, {**torso(bend=42), **head(pitch=-12)}), (2.1, {})], 'Bow politely.'),
    'cheer': (False, lambda s: [(.35, {**_both(down=-62, bend=25), **fingers('left', 'fist'), **fingers('right', 'fist')}), (.6, _both(down=-40, bend=60)), (.85, _both(down=-65, bend=20)),
                                (1.1, _both(down=-40, bend=60)), (1.35, _both(down=-65, bend=20)), (1.9, {})], 'Throw both arms up.'),
    'think': (True, lambda s: [(.6, {**arm(s, down=70, forward=48, bend=138, swing=42), **fingers(s, 'point'), **head(yaw=12, pitch=8, tilt=5)}), (2.6, {**arm(s, down=70, forward=48, bend=138, swing=42), **fingers(s, 'point'), **head(yaw=12, pitch=8, tilt=5)}), (3.2, {})], 'Hand to the chin, looking up.'),
}
POSES = {'relaxed': dict, 'hands_on_hips': lambda: _both(down=48, forward=-28, bend=105, swing=-25), 'arms_up': lambda: _both(down=-70, bend=12),
         't_pose': lambda: {**_both(down=0, bend=0), **fingers('left', 'open'), **fingers('right', 'open')}, 'arms_open': lambda: _both(down=35, forward=25, bend=35)}
EMOTIONS = ('neutral', 'happy', 'sad', 'angry', 'relaxed', 'surprised')
LETTERS = [('oo', 'ou'), ('ou', 'ou'), ('ow', 'oh'), ('ee', 'ih'), ('ea', 'ih'), ('ai', 'ee'), ('ay', 'ee'), ('a', 'aa'), ('e', 'ee'), ('i', 'ih'), ('o', 'oh'), ('u', 'ou'), ('y', 'ih'), ('w', 'ou')]


def spoken(text):
    """A plain guess at the mouth shapes of written English: [(shape or None, seconds)]."""
    out = []
    for w in re.findall(r"[a-zA-Z']+|[.,!?;:]", text.lower()):
        if not w[0].isalpha():
            out.append((None, .28 if w in '.!?' else .16))
            continue
        i = 0
        while i < len(w):
            for k, v in LETTERS:
                if w.startswith(k, i) and not (k == 'e' and i == len(w) - 1 and len(w) > 3):
                    out.append((v, .115))
                    i += len(k)
                    break
            else:
                out.append((None if w[i] in 'mbp' else 'ih' if w[i] in 'sz' else '-', .05))
                i += 1
        out.append((None, .03))
    return out[:4000]


def holds(k, x):
    """The body parts a playing command is using."""
    if k in ('emotion', 'say'):
        return {'face'}
    if k == 'look':
        return {'head', 'face'}
    if k == 'walk':
        return {'legs'}
    if 'frames' in x:
        return {g for _, m in x['frames'][:1] for g in m.live}
    turns = [x.get('turns') or {}] + [t for _, t in x.get('keys', ())]
    return {GROUP_OF[b] for t in turns for b in t} | ({'face'} if x.get('expr') else set())


class Performer:
    """Plays commands. Every command says how long it lasts, so nothing sticks if the sender disappears.

    by: 'you' for your own buttons and keys, 'chat' for viewers, or 'ai' for programs. Yours win: nobody else can
    replace a movement you started, and your stop button shuts everybody else out until you allow them again.
    """
    RANK = {'chat': 0, 'ai': 1, 'rigmesh': 1, 'you': 2}

    def __init__(self, library=None):
        self.lock, self.moves, self.halted, self.log = threading.RLock(), {}, False, []
        self.raw, self.raw_t, self.raw_by, self.strength = None, 0.0, 'ai', 1.0
        self.t0, self.lib, self.recorder, self.changed = time.monotonic(), library or Library(), None, 0
        self.on_skin = self.on_say = self.on_subtitles = lambda x: None
        self.on_show = self.on_param = lambda name, value: None  # the app connects these
        self.hear = None

    # ---- commands
    def _allowed(self, by):
        if self.halted and by != 'you':
            raise ValueError('The person has stopped outside control. Only they can turn it back on.')

    def _add(self, slot, by='ai', **k):
        self._allowed(by)
        with self.lock:
            now, old = time.monotonic(), self.moves.get(slot)
            if old and self.RANK[old.get('by', 'ai')] > self.RANK[by] and now - old['t'] < old['seconds']:
                raise ValueError('Something more important is playing there right now.')
            self.moves[slot] = {'t': now, 'by': by, **k}
            self.changed += 1
        self.log = (self.log + [{'time': round(time.time(), 2), 'by': by, 'command': slot, **{a: b for a, b in k.items() if isinstance(b, (str, int, float))}}])[-50:]
        return {'seconds': round(k.get('seconds', 0), 2)}

    def run(self, text, by='ai', mode='once', depth=0):
        """Any command as one line of text. mode: once, toggle (again to let go), or hold (until release)."""
        d = parse(text) if isinstance(text, str) else text
        k, s = d['do'], slot(d)
        if by == 'chat' and k in ('strength', 'param', 'subtitles'):  # also from inside a script that a viewer started
            raise ValueError(f'"{k}" is not for viewers.')
        if k == 'subtitles' and d['value'] == 'on' and (by != 'you' or depth):
            raise ValueError('Only you can turn your subtitles back on.')
        if k == 'stop':
            return self.clear(by)
        if mode == 'toggle' and s in self.moves and self.moves[s].get('text_') == str(text):
            return self.release(text, by)
        long = {'seconds': 3600.0} if mode in ('toggle', 'hold') and 'seconds' not in d else {}
        o = {x: d[x] for x in ('seconds', 'ease') if x in d} | long
        if k == 'gesture':
            r = self.gesture(d['name'], d.get('side', 'right'), by=by)
        elif k == 'pose':
            r = self.pose(d['name'], **o, by=by)
        elif k == 'emotion':
            r = self.emotion(d['name'], d['strength'], **o, by=by)
        elif k == 'look':
            r = self.look(d['yaw'], d['pitch'], **o, by=by)
        elif k == 'hand':
            r = self.hand(d['side'], d['shape'], **o, by=by)
        elif k == 'say':
            r = self.say(d['text'], o.get('seconds') if not long else None, by=by)
        elif k == 'walk':
            r = self.walk(d['forward'], d['turn'], o.get('seconds', 2), by=by)
        elif k == 'turn':
            r = self._add(s, by, name=d['bone'], turns={d['bone']: Q.mul(euler(d['xyz']), relaxed(d['bone']))}, seconds=o.get('seconds', 5), ease=o.get('ease', .3))
        elif k in ('show', 'hide'):
            self._allowed(by)
            self.on_show(d['name'], k == 'show')
            r = {}
        elif k == 'skin':
            self._allowed(by)
            self.on_skin(d['name'])
            r = {}
        elif k == 'param':
            self._allowed(by)
            self.on_param(d['name'], d['value'])
            r = {}
        elif k == 'subtitles':
            self._allowed(by)
            self.on_subtitles(d['value'])
            r = {}
        elif k == 'strength':
            self._allowed(by)
            self.strength, r = d['value'], {'strength': d['value']}
        elif k == 'sound':
            self._allowed(by)
            r = self._sound(d['name'], by)
        else:
            if depth > 3:
                raise ValueError('Scripts are playing each other in a circle.')
            r = self.play(d['name'], by, depth, loop=mode in ('toggle', 'hold'))
        self.changed += 1
        if s in self.moves:
            self.moves[s]['text_'] = str(text)
        return r

    def release(self, text, by='ai'):
        """Let go of what a command started."""
        s = slot(parse(text))
        with self.lock:
            m = self.moves.get(s)
            if m and self.RANK[m.get('by', 'ai')] <= self.RANK[by]:
                del self.moves[s]
                for c in m.get('mine', ()):
                    self.moves.pop(c, None)
                self.changed += 1
        return {}

    def play(self, name, by='ai', depth=0, loop=False):
        """A saved script or recording."""
        x = self.lib.play(name)
        if isinstance(x, Script):
            n = 0 if loop else x.loop
            return self._add('play', by, name=name, script=x, seconds=min(3600.0, x.length * n) if n else 3600.0, next=0, round=0, depth=depth, mine=set(), rounds=n)
        return self._add('play', by, name=name, frames=x, seconds=3600.0 if loop else x[-1][0])

    def _sound(self, name, by):
        path, key = self.lib.sound(name), self._add('sound', by, name=name, seconds=600.0)
        mine = self.moves['sound']['t']
        stopped = lambda: self.moves.get('sound', {}).get('t') != mine

        def go():
            try:
                play_sound(path, self.hear, stopped)
            except Exception as e:
                self.log.append({'time': round(time.time(), 2), 'by': by, 'command': 'sound', 'problem': str(e)[:120] or type(e).__name__})
            if not stopped():
                self.moves.pop('sound', None)
        threading.Thread(target=go, name='sound out', daemon=True).start()
        return key

    def gesture(self, name, side='right', by='ai'):
        if name not in GESTURES:
            raise ValueError(f'The gestures are {", ".join(GESTURES)}.')
        keys = GESTURES[name][1](side)
        return self._add('gesture', by, name=name, keys=keys, seconds=keys[-1][0])

    def pose(self, name, seconds=10, ease=.35, by='ai'):
        saved = None if name in POSES else self.lib.pose(name)
        if name not in POSES and saved is None:
            raise ValueError(f'There is no pose "{name}". Ready ones: {", ".join(POSES)}. Yours: {", ".join(self.lib.names()["poses"]) or "none yet"}.')
        return self._add('pose', by, name=name, turns=saved.bones if saved else POSES[name](), expr=saved.expr if saved else {}, seconds=min(3600, float(seconds)), ease=ease)

    def emotion(self, name, strength=1.0, seconds=6, ease=.2, by='ai'):
        if name not in EMOTIONS:
            raise ValueError(f'The emotions are {", ".join(EMOTIONS)}.')
        return self._add('emotion', by, name=name, strength=min(1, max(0, float(strength))), seconds=min(3600, float(seconds)))

    def look(self, yaw=0, pitch=0, seconds=4, ease=.2, by='ai'):
        return self._add('look', by, yaw=min(60, max(-60, float(yaw))), pitch=min(35, max(-35, float(pitch))), seconds=min(3600, float(seconds)))

    def hand(self, side, shape, seconds=5, ease=.15, by='ai'):
        return self._add(f'{side}Fingers', by, turns=fingers(side, shape), name=shape, seconds=min(3600, float(seconds)), ease=ease)

    def say(self, text, seconds=None, by='ai'):
        s = spoken(text)
        total = sum(x[1] for x in s)
        k = min(3600.0, max(0.0, float(seconds))) / total if seconds and total else 1.0
        at, line = 0.0, []
        for v, d in s:
            line.append((at, v))
            at += d * k
        r = self._add('say', by, text=text[:200], line=line, seconds=at)
        self.on_say(text)
        return r

    def walk(self, forward=1.0, turn=0.0, seconds=2, by='ai'):
        return self._add('walk', by, forward=min(1, max(-1, float(forward))), turn=min(1, max(-1, float(turn))), seconds=min(30, float(seconds)))

    def pose_raw(self, d, by='ai'):
        self._allowed(by)
        self.raw, self.raw_t, self.raw_by = Motion.parse(d), time.monotonic(), by
        if not self.raw.live:
            self.raw.live = {g: 1.0 for g, bs in GROUPS.items() if any(b in self.raw.bones for b in bs)}
            if self.raw.expr or self.raw.arkit:
                self.raw.live['face'] = 1.0
        return {}

    def clear(self, by='you'):
        """Everything stops, except that a program's or viewer's stop leaves your own movements alone."""
        with self.lock:
            self.moves = {k: m for k, m in self.moves.items() if self.RANK[m.get('by', 'ai')] > self.RANK[by]}
            self.raw = None
            self.changed += 1
        return {}

    def halt(self, on=True):
        self.halted = on
        if on:
            self.clear()
        return {'stopped': on}

    # ---- saving
    def record(self, name, by='you'):
        if self.recorder:
            raise ValueError('A recording is running already.')
        self.recorder = Recorder(self.lib._p(name, '.rec.jsonl'))
        self.recorder.by = by
        return {'recording': name}

    def record_stop(self, by='you'):
        if self.recorder and self.recorder.by == 'you' != by:
            raise ValueError('The person started this recording, so only they can stop it.')
        r, self.recorder = self.recorder, None
        if not r:
            raise ValueError('Nothing is being recorded.')
        return {'pictures': r.stop()}

    # ---- playing
    def motion(self, now):
        """The commanded parts right now, or None when there are none."""
        with self.lock:
            self._script(now)
            self.moves = {k: m for k, m in self.moves.items() if now - m['t'] < m['seconds'] + .3}
            mv = dict(self.moves)
        if self.raw is not None and now - self.raw_t > 1.0:
            self.raw = None  # a program that stops sending lets go by itself
        if not mv and self.raw is None:
            return None
        m = Motion(now)

        def put(turns, w=1.0):
            for b, q in turns.items():
                if self.strength != 1.0:
                    r = relaxed(b)
                    q = Q.mul(Q.scale(Q.mul(q, Q.conj(r)), self.strength), r)
                m.bones[b] = Q.slerp(m.bones.get(b, relaxed(b)), q, w)
                m.live[GROUP_OF[b]] = 1.0

        def ramp(x):
            e, at = max(.001, x.get('ease', .3)), now - x['t']
            k = min(1.0, at / e, max(0.0, (x['seconds'] - at) / e))
            return k * k * (3 - 2 * k)
        face = {}
        if 'frames' in mv.get('play', ()) and now - mv['play']['t'] < mv['play']['seconds']:
            p = mv['play']
            r = between(p['frames'], (now - p['t']) % max(.05, p['frames'][-1][0]))
            put(r.bones)
            m.live, m.root, m.look, m.arkit = dict(r.live), r.root, r.look, dict(r.arkit)
            face.update(r.expr)
        if 'pose' in mv and now - mv['pose']['t'] < mv['pose']['seconds']:
            put(mv['pose']['turns'], ramp(mv['pose']))
            if mv['pose']['expr']:
                face.update(mv['pose']['expr'])
                m.live['face'] = 1.0
        for k in ('leftFingers', 'rightFingers'):
            if k in mv and now - mv[k]['t'] < mv[k]['seconds']:
                put(mv[k]['turns'], ramp(mv[k]))
        for k, x in mv.items():
            if k.startswith('turn ') and now - x['t'] < x['seconds']:
                put(x['turns'], ramp(x))
        if 'look' in mv and now - mv['look']['t'] < mv['look']['seconds']:
            put(head(mv['look']['yaw'] * .7, mv['look']['pitch'] * .7))
            m.look = np.array([mv['look']['yaw'] * .3, mv['look']['pitch'] * .3])
            m.live['face'] = max(m.live.get('face', 0), .99)
        if 'gesture' in mv:
            g, at = mv['gesture'], now - mv['gesture']['t']
            if at < g['seconds']:
                names = {b for _, k in g['keys'] for b in k}
                before, t0 = {}, 0.0
                for t1, k in g['keys']:
                    if at < t1:
                        x = (at - t0) / max(1e-6, t1 - t0)
                        x = x * x * (3 - 2 * x)
                        base = lambda b: m.bones.get(b, relaxed(b))
                        put({b: Q.slerp(before.get(b, base(b)), k.get(b, before.get(b, base(b)) if k else base(b)), x) for b in names})
                        break
                    before = {**before, **k} if k else {}
                    t0 = t1
        if 'walk' in mv and now - mv['walk']['t'] < mv['walk']['seconds']:
            w = mv['walk']
            p = (now - w['t']) * 7
            a = min(1, abs(w['forward']) + abs(w['turn']) * .5)
            for s, k in (('left', math.sin(p)), ('right', -math.sin(p))):
                put({f'{s}UpperLeg': Q.axis(X, -.5 * a * max(0, k) + .12 * a * max(0, -k)), f'{s}LowerLeg': Q.axis(X, .75 * a * max(0, k)), f'{s}Foot': Q.ID})
            m.extra['walk'] = (w['forward'], w['turn'])
        if 'emotion' in mv and now - mv['emotion']['t'] < mv['emotion']['seconds'] and mv['emotion']['name'] != 'neutral':
            face[mv['emotion']['name']] = mv['emotion']['strength']
        if 'emotion' in mv:
            m.live['face'] = 1.0
        if 'say' in mv and now - mv['say']['t'] < mv['say']['seconds']:
            at, v = now - mv['say']['t'], None
            for t, s in mv['say']['line']:
                if t > at:
                    break
                v = s
            if v:
                face['ih' if v == '-' else v] = .2 if v == '-' else .8
            m.live['face'] = 1.0
        m.expr = face
        if not m.live and self.raw is None:
            return None
        if m.live.get('face') and not m.expr.get('blinkLeft'):
            m.expr['blinkLeft'] = m.expr['blinkRight'] = blink(now)
        if self.raw is not None:
            r, held = self.raw, set() if self.raw_by == 'you' else {g for k, x in mv.items() if x['by'] == 'you' and now - x['t'] < x['seconds'] for g in holds(k, x)}
            m.bones.update({b: q for b, q in r.bones.items() if GROUP_OF[b] not in held})
            if 'face' not in held:
                m.expr.update(r.expr)
                m.arkit, m.look = r.arkit, r.look if r.look is not None else m.look
            if 'legs' not in held:
                m.root = r.root
            m.live.update({g: v for g, v in r.live.items() if g not in held})
        return m

    def _script(self, now):
        """Send the lines of a playing script that are due."""
        p = self.moves.get('play')
        x = p and p.get('script')
        if not x:
            return
        for _ in range(200):
            at = now - p['t'] - p['round'] * x.length
            if p['next'] < len(x.steps) and x.steps[p['next']][0] <= at:
                d = x.steps[p['next']][1]
                p['next'] += 1
                try:
                    self.run(d, p['by'], depth=p['depth'] + 1)
                    s = slot(d)
                    if s in self.moves:
                        self.moves[s]['by'] = p['by']
                        p['mine'].add(s)
                except ValueError as e:
                    self.log.append({'time': round(time.time(), 2), 'by': p['by'], 'command': 'play ' + p['name'], 'problem': str(e)})
                if self.moves.get('play') is not p:
                    return  # the script started another one
            elif p['next'] >= len(x.steps) and at >= x.length and (p['rounds'] == 0 or p['round'] + 1 < p['rounds']):
                p['round'], p['next'] = p['round'] + 1, 0
            else:
                break
        if p['rounds'] and now - p['t'] >= p['seconds'] and x.end == 'release':
            for s in p['mine']:
                self.moves.pop(s, None)

    def status(self):
        now = time.monotonic()
        return {'stopped': self.halted, 'recording': self.recorder is not None, 'strength': self.strength, 'playing': {k: {'name': m.get('name') or m.get('text', ''), 'by': m.get('by'), 'seconds_left': round(max(0, m['t'] + m['seconds'] - now), 1)} for k, m in dict(self.moves).items()},
                'raw_pose': self.raw is not None, 'recent': self.log[-10:]}


def blink(t):
    """Natural blinking: irregular, now and then double."""
    n = int(t / 3.7)
    at = t - n * 3.7 - (math.sin(n * 12.9898) * 43758.5453 % 1) * 2.6
    return max(0.0, 1 - abs(at - .09) / .09) if 0 < at < .18 else 0.0


def idle(t):
    """Breathing, small shifts of weight and blinking, for whatever nobody is driving."""
    m = Motion(t)
    b, s = math.sin(t * 1.5), math.sin(t * .43)
    m.bones = {'hips': Q.axis(Z, .012 * s), 'spine': Q.mul(Q.axis(X, .012 * b), Q.axis(Z, -.01 * s)), 'chest': Q.axis(X, -.014 * b), **head(yaw=3 * math.sin(t * .31), pitch=1.2 * math.sin(t * .23), tilt=1.2 * s)}
    for side, k in (('left', -1), ('right', 1)):
        m.bones[f'{side}UpperArm'] = Q.mul(relaxed(f'{side}UpperArm'), Q.axis(Z, k * .012 * b))
        m.bones[f'{side}LowerArm'], m.bones[f'{side}Hand'] = relaxed(f'{side}LowerArm'), Q.ID
    m.live = {'torso': 1.0, 'head': 1.0, 'leftArm': 1.0, 'rightArm': 1.0, 'face': 1.0}
    m.expr = {'blinkLeft': blink(t), 'blinkRight': blink(t)}
    m.look = np.array([1.5 * math.sin(t * .7), 0.8 * math.sin(t * .5)])
    return m
