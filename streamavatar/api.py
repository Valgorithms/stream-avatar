"""Everything outside programs can ask for, in one table. The web API, the MCP tools and docs/API.md all
come from it, so they can't drift apart.

Permission levels: read (look only), control (move the avatar), settings (change how the app is set up).
"""
import json
import math
import os
import secrets
import threading

from .models import home

LEVELS = ('read', 'control', 'settings')
WHO = threading.local()  # who the call being answered is for: 'you' or 'ai'
OPS = {}


def op(name, level, doc, example=None, /, **params):
    """params: name=(json type, required, text[, choices])"""
    def deco(fn):
        props, need = {}, []
        for k, v in params.items():
            props[k] = {'type': v[0], 'description': v[2], **({'enum': list(v[3])} if len(v) > 3 else {})}
            if v[1]:
                need.append(k)
        OPS[name] = {'level': level, 'doc': doc, 'fn': fn, 'example': example or {}, 'schema': {'type': 'object', 'properties': props, 'required': need, 'additionalProperties': False}}
        return fn
    return deco


def check(schema, d):
    if not isinstance(d, dict):
        raise ValueError('The request needs a JSON object.')
    kinds = {'string': str, 'number': (int, float), 'integer': int, 'boolean': bool, 'object': dict, 'array': list}
    for k in d:
        if k not in schema['properties']:
            raise ValueError(f'There is no "{k}" here. Allowed: {", ".join(schema["properties"]) or "nothing"}.')
    for k in schema['required']:
        if k not in d:
            raise ValueError(f'"{k}" is missing.')
    for k, v in d.items():
        p = schema['properties'][k]
        if not isinstance(v, kinds[p['type']]) or isinstance(v, bool) and p['type'] in ('number', 'integer'):
            raise ValueError(f'"{k}" needs a {p["type"]}.')
        if isinstance(v, float) and not math.isfinite(v):
            raise ValueError(f'"{k}" needs an ordinary number.')
        if 'enum' in p and v not in p['enum']:
            raise ValueError(f'"{k}" is one of: {", ".join(p["enum"])}.')
        if p['type'] == 'string' and len(v) > 5000:
            raise ValueError(f'"{k}" is too long.')
    return d


class Keys:
    """One key per permission level, kept in a file only this Windows account can use."""

    def __init__(self):
        self.path = os.path.join(home(), 'api-keys.json')
        try:
            with open(self.path) as f:
                self.keys = json.load(f)
            assert all(len(self.keys[k]) > 20 for k in (*LEVELS, 'deck', 'view'))
        except (OSError, ValueError, KeyError, AssertionError):
            self.keys = {k: secrets.token_urlsafe(24) for k in (*LEVELS, 'deck', 'view')}
            fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, 'w') as f:
                json.dump(self.keys, f, indent=2)

    def level(self, key):
        """0 read, 1 control, 2 settings, or -1 for a wrong key. The deck key is for your own buttons: it can
        move the avatar even while programs are shut out."""
        out = 1 if self.deck(key) else -1
        for i, k in enumerate(LEVELS):
            if key and secrets.compare_digest(key.encode(), self.keys[k].encode()):
                out = i
        return out


    def view(self, key):
        """For the subtitle page: it shows what viewers see and can do nothing else."""
        return bool(key) and secrets.compare_digest(key.encode(), self.keys['view'].encode())

    def deck(self, key):
        return bool(key) and secrets.compare_digest(key.encode(), self.keys['deck'].encode())


def _need_control(app):
    if WHO.by != 'you' and not app.cfg['control']['on']:
        raise ValueError('Outside control is off. The person can turn it on with the "control" setting.')


def _perform(app, fn, *a, **k):
    _need_control(app)
    return fn(*a, **k, by=WHO.by)


def _status(app):
    s = app.status()
    for p in s['plugins'].values():
        p.pop('last', None)  # what the person said is not a measurement
    if s.get('chat'):
        s['chat']['code'] = None  # the Twitch sign-in code is for the person's own screen
    return s


def _change(app, changes):
    # A program must not be able to give itself more power, or let other computers in.
    own = sorted({'control', 'link', 'rigmesh', 'chat', 'hotkeys', 'phones', 'subtitles'} & set(changes))
    if own:
        raise ValueError(f'Only the person can change "{own[0]}", on the control page or in settings.json.')
    from .sources import opens_port
    inputs = [x.get('input', '') if isinstance(x, dict) else x for x in changes.get('sources') or [] if isinstance(changes.get('sources'), list)] + [(changes.get('audio') or {}).get('input', '') if isinstance(changes.get('audio'), dict) else '']
    if any(opens_port(x) for x in inputs if x not in [s['input'] for s in app.cfg['sources']]):
        raise ValueError('Only the person can add an input that others send to, because anybody on the network could use it.')
    app.change(changes, 'a program')
    return app.safe_settings()


def _undo(app):
    if app.cfg.history and app.cfg.history[-1]['who'] != 'a program':
        raise ValueError('The last change was made by the person, so only they can undo it.')
    app.undo()
    return app.safe_settings()


from . import presets  # noqa: E402
from .motion import GROUPS  # noqa: E402
from .moves import HELP  # noqa: E402
from .performer import EMOTIONS, GESTURES, POSES  # noqa: E402
from .sim.headset import ROLES  # noqa: E402
from .sim.run import EVENTS  # noqa: E402
from .sim.scenes import SCENES  # noqa: E402
from .sim.webcam import GOOD  # noqa: E402


def _new(app, name, *kinds):
    """A program may add moves, not replace the ones your own buttons play."""
    if WHO.by != 'you':
        app.performer._allowed(WHO.by)
        if name.lower() in [n.lower() for k in kinds for n in app.performer.lib.names()[k]]:
            raise ValueError(f'"{name}" exists already. Only the person can replace it, so pick another name.')


def _save_pose(app, d):
    _new(app, d['name'], 'poses')
    bad = [p for p in d.get('parts') or [] if p not in GROUPS]
    if bad:
        raise ValueError(f'The parts are {", ".join(GROUPS)}.')
    if app.last is None:
        raise ValueError('Nothing is moving yet.')
    return app.performer.lib.save_pose(d['name'], app.last, d.get('parts'))


SIDE = ('string', False, 'Which hand: the avatar\'s own left or right.', ('left', 'right'))
SECS = ('number', False, 'How long it lasts.')

def _trackers(app):
    return app.hybrid.status() if app.hybrid else {'steamvr': 'off', 'devices': [], 'parts': {}, 'how': 'Turn on the "hybrid" setting to use a headset and trackers from SteamVR.'}


def _tracker(app, d):
    c = {k: d[k] for k in ('use', 'part', 'guess') if k in d}
    app.change({'hybrid': {'devices': {d['id']: c or None}}}, 'you' if WHO.by == 'you' else 'a program')
    return _trackers(app)


def _prefer(app, d):
    app.change({'hybrid': {'prefer': {d['part']: d['source']}}}, 'you' if WHO.by == 'you' else 'a program')
    return _trackers(app)


def _simulate(app, d):
    if WHO.by != 'you' and app.simulation is None and any(getattr(x, 'active', False) for x in app.hub.sinks if type(x).__name__ in ('Spout', 'RawStream')) and not d.get('while_streaming'):
        raise ValueError('OBS may be showing the avatar right now, and viewers would see the pretend person. Ask the person first, then send "while_streaming": true.')
    app.simulate(d['scene'], seconds=d.get('seconds'), camera=d.get('camera'), devices=d.get('devices'))
    return _simulation(app)


def _running(app):
    if app.simulation is None:
        raise ValueError('No simulation is running.')
    return app.simulation


def _happen(app, d):
    _running(app).do(d['what'], d.get('who'), d.get('value', d.get('camera')))
    return _simulation(app)


def _simulation(app, d=None):
    s = app.simulation
    return {'running': bool(s), 'now': s.measure() if s else None, 'last': app.simulated}


# ---- look
op('status', 'read', 'Everything measured right now: cameras, tracking quality, outputs, speed, CPU and memory.')(lambda app, d: _status(app))
op('diagnose', 'read', 'Problems found and what to do about each, in plain words. Some carry a setting_change that fixes them.')(lambda app, d: app.diagnose())
op('trackers', 'read', 'Headset, controllers and body trackers from SteamVR: what each is worn on, whether it leads, and which source moves each body part. Also how well they are lined up with the camera.')(lambda app, d: _trackers(app))
op('simulation', 'read', 'How the running simulation goes, and the full result of the last one: degrees off the true movement, jumps, delay, how well the spaces are lined up, and what the pretend VRChat, SteamVR and OBS received. Simulated results say nothing about real hardware.')(_simulation)
op('scenes', 'read', 'The situations that can be simulated, what each does, and what the app has to manage in it.')(
    lambda app, d: {'scenes': {k: {'what': v['doc'], 'seconds': v['seconds'], 'happens': v['timeline'], 'limits': v['expect']} for k, v in SCENES.items()}, 'things_that_can_happen': list(EVENTS), 'camera': GOOD, 'places_for_devices': list(ROLES)})
op('events', 'read', 'The last things that happened: cameras dropping, people found or lost, errors.')(lambda app, d: {'events': list(app.metrics.events)})
op('settings', 'read', 'All current settings. The pairing code is left out.')(lambda app, d: app.safe_settings())
op('avatar', 'read', 'What is known about the loaded avatar: format, mouth shapes, expressions, and problems found with its lip sync.')(lambda app, d: app.avatar_report())
op('control_status', 'read', 'What the avatar is playing on command, and whether outside control is stopped.')(lambda app, d: {**app.performer.status(), 'on': app.cfg['control']['on']})
op('microphones', 'read', 'Sound inputs that can be used for lip sync.')(lambda app, d: app.microphones())

# ---- move
op('gesture', 'control', 'Play one gesture: ' + ' '.join(f'{k}: {v[2]}' for k, v in GESTURES.items()), {'name': 'wave', 'side': 'right'}, name=('string', True, 'The gesture.', tuple(GESTURES)), side=SIDE)(
    lambda app, d: _perform(app, app.performer.gesture, d['name'], d.get('side', 'right')))
op('pose', 'control', 'Hold a pose for a while.', {'name': 'hands_on_hips', 'seconds': 5}, name=('string', True, 'The pose.', tuple(POSES)), seconds=SECS)(
    lambda app, d: _perform(app, app.performer.pose, d['name'], d.get('seconds', 10)))
op('emotion', 'control', 'Show an emotion on the face.', {'name': 'happy', 'strength': 0.8, 'seconds': 4}, name=('string', True, 'The emotion.', EMOTIONS), strength=('number', False, '0 to 1.'), seconds=SECS)(
    lambda app, d: _perform(app, app.performer.emotion, d['name'], d.get('strength', 1.0), d.get('seconds', 6)))
op('look', 'control', 'Turn the head and eyes.', {'yaw': 25, 'pitch': 5, 'seconds': 2}, yaw=('number', False, 'Degrees, + is the avatar\'s left.'), pitch=('number', False, 'Degrees, + is up.'), seconds=SECS)(
    lambda app, d: _perform(app, app.performer.look, d.get('yaw', 0), d.get('pitch', 0), d.get('seconds', 4)))
op('hand', 'control', 'Shape one hand.', {'side': 'left', 'shape': 'peace', 'seconds': 3}, side=('string', True, SIDE[2], SIDE[3]), shape=('string', True, 'The shape.', ('open', 'relaxed', 'fist', 'point', 'peace', 'thumbs_up')), seconds=SECS)(
    lambda app, d: _perform(app, app.performer.hand, d['side'], d['shape'], d.get('seconds', 5)))
op('say', 'control', 'Move the mouth as if saying a text. This makes no sound: play your speech yourself, and pass its length so both match.', {'text': 'Hello there!', 'seconds': 1.2}, text=('string', True, 'English text.'), seconds=('number', False, 'Length of your sound.'))(
    lambda app, d: _perform(app, app.performer.say, d['text'], d.get('seconds')))
op('walk', 'control', 'Walk on the spot. With VRChat or SteamVR output and walking on, the avatar moves through the world.', {'forward': 1, 'seconds': 2}, forward=('number', False, '-1 to 1.'), turn=('number', False, '-1 to 1, + turns right.'), seconds=SECS)(
    lambda app, d: _perform(app, app.performer.walk, d.get('forward', 1.0), d.get('turn', 0.0), d.get('seconds', 2)))
op('raw_pose', 'control', 'Send bone turns directly, up to 60 times a second. Turns are quaternions x, y, z, w against a T-pose. Lets go 1 second after the last one.', {'motion': {'bones': {'head': [0, 0.17, 0, 0.98]}}}, motion=('object', True, 'bones, root, expr, arkit, look and live, as in docs/ARCHITECTURE.md.'))(
    lambda app, d: _perform(app, app.performer.pose_raw, d['motion']))
op('stop', 'control', 'Drop every command now. Cameras or idle movement take over smoothly.')(lambda app, d: app.performer.clear(WHO.by))

op('do', 'control', 'Run one command written as text, the same as in scripts and on stream decks: ' + ', '.join(f'`{v}`' for v in HELP.values()) + '.', {'command': 'pose t_pose for 3', 'mode': 'once'}, command=('string', True, 'The command.'), mode=('string', False, 'once, toggle (again to let go) or hold (until release).', ('once', 'toggle', 'hold')))(
    lambda app, d: _perform(app, app.performer.run, d['command'], mode=d.get('mode', 'once')))
op('release', 'control', 'Let go of what a command started.', {'command': 'pose t_pose'}, command=('string', True, 'The same command.'))(
    lambda app, d: _perform(app, app.performer.release, d['command']))
op('moves', 'read', 'Everything that can be played: ready-made and saved poses, gestures, scripts, recordings, sounds, and the parts of the avatar that can be shown or hidden.')(
    lambda app, d: {'gestures': list(GESTURES), 'ready_poses': list(POSES), 'emotions': list(EMOTIONS), **app.performer.lib.names(), 'avatar_parts': app.server.stage_info.get('parts', []), 'commands': HELP})

# ---- change
op('save_pose', 'settings', 'Save how the avatar stands right now as a named pose.', {'name': 'my pose', 'parts': ['leftArm', 'rightArm']}, name=('string', True, 'Its name.'), parts=('array', False, 'Only these: ' + ', '.join(GROUPS) + '.'))(
    lambda app, d: _save_pose(app, d))
op('save_script', 'settings', 'Save a script of commands with times. It is checked first. See docs/MOVES.md.', {'name': 'hello', 'script': '0 gesture wave\n0.5 say "Hello"'}, name=('string', True, 'Its name.'), script=('string', True, 'The lines.'))(
    lambda app, d: _new(app, d['name'], 'scripts', 'recordings') or app.performer.lib.save_script(d['name'], d['script']))
op('record', 'settings', 'Start recording the avatar\'s movement, up to ten minutes.', {'name': 'my dance'}, name=('string', True, 'Its name.'))(
    lambda app, d: _new(app, d['name'], 'scripts', 'recordings') or app.performer.record(d['name'], WHO.by))
op('record_stop', 'settings', 'Finish the recording.')(lambda app, d: app.performer.record_stop(WHO.by))
op('preset', 'settings', 'Use a ready-made group of settings. auto measures this computer and picks low, balanced or high.', {'name': 'desk'}, name=('string', True, 'The preset.', ('auto', *presets.ALL)))(
    lambda app, d: app.preset(d['name'], 'you' if WHO.by == 'you' else 'a program'))
op('change_settings', 'settings', 'Change settings, for example {"tracking": {"smoothing": 1.5}}. Checked, saved, recorded, and undoable. "control", "link", "rigmesh", "chat", "phones", "subtitles" and "hotkeys" are for the person only.', {'changes': {'tracking': {'smoothing': 1.2}}}, changes=('object', True, 'Only the settings to change.'))(
    lambda app, d: _change(app, d['changes']))
op('tracker', 'settings', 'Use or ignore one device, or say where it is worn. With only an id, it goes back to automatic.', {'id': 'tracker-1a2b', 'use': 'off'}, id=('string', True, 'From "trackers".'), use=('string', False, 'auto uses it whenever it works.', ('auto', 'off')),
   part=('string', False, 'Where it is worn.', ('auto', 'hips', 'chest', 'leftFoot', 'rightFoot', 'leftKnee', 'rightKnee', 'leftElbow', 'rightElbow', 'leftHand', 'rightHand')), guess=('string', False, 'yes: it only works its place out, so a camera that sees the part comes first.', ('auto', 'yes', 'no')))(_tracker)
op('prefer', 'settings', 'Say what moves a body part first. auto: a device that measures it, then a camera that sees it, then a guess.', {'part': 'legs', 'source': 'camera'}, part=('string', True, 'The body part.', ('torso', 'head', 'leftArm', 'rightArm', 'legs', 'leftFingers', 'rightFingers')),
   source=('string', True, 'What comes first.', ('auto', 'devices', 'camera')))(_prefer)
op('simulate', 'settings', 'Run the whole app on a pretend person, webcam, headset, laptop, VRChat or OBS, with no hardware at all. Settings and sources go back when it ends, and nothing is sent to a real VRChat or SteamVR.', {'scene': 'quest', 'camera': {'light': 0.3}},
   scene=('string', True, 'The situation. See "scenes".', tuple(SCENES)), seconds=('number', False, 'How long. 0 runs until "simulate_stop".'), camera=('object', False, 'Faults for the pretend camera, as listed in "scenes".'),
   devices=('object', False, 'Other pretend devices: where each is worn, and vive for a real tracker or virtual desktop for a guessed one.'), while_streaming=('boolean', False, 'Go ahead although OBS is receiving the avatar.'))(_simulate)
op('simulate_event', 'settings', 'Let something happen in the running simulation.', {'what': 'put_down', 'who': 'leftHand'}, what=('string', True, 'What happens.', EVENTS), who=('string', False, 'Where the device is worn, or sim:front or sim:side for a camera.'),
   value=('string', False, 'For laptop: cable, good_wifi, wifi_6ghz, wifi_5ghz, poor_wifi, terrible_wifi, cut, plug_in, sleep or wake. For slip, drift, shake and battery: a number.'), camera=('object', False, 'For camera: its new faults.'))(_happen)
op('simulate_stop', 'settings', 'End the simulation, put the settings back, and give its result.')(lambda app, d: {'last': _running(app).stop()})
op('undo_settings', 'settings', 'Put back what a program\'s last settings change replaced.')(lambda app, d: _undo(app))
op('recenter', 'settings', 'Take the next moment as standing in the middle, looking ahead, face at rest.')(lambda app, d: app.action({'do': 'recenter'}))
op('fix_lips', 'settings', 'Match the avatar\'s mouth and eye shapes by itself and save that for this avatar. The avatar file is not changed.')(lambda app, d: app.fix_lips())
op('teach_vowel', 'settings', 'Listen for two seconds while the person holds one vowel, and use their voice for it. aa as in father, ih as in see, ou as in you, ee as in bed, oh as in thought.', {'vowel': 'aa'}, vowel=('string', True, 'The vowel.', ('aa', 'ih', 'ou', 'ee', 'oh')))(
    lambda app, d: app.teach(d['vowel']))
op('save_report', 'settings', 'Save a diagnostic file with measurements, events and settings. It holds no pictures, sound, addresses or codes.')(lambda app, d: app.save_report())


def call(app, name, d, level, by='ai'):
    WHO.by = by
    o = OPS.get(name)
    if o is None:
        raise ValueError(f'There is no "{name}".')
    if LEVELS.index(o['level']) > level:
        raise PermissionError(f'"{name}" needs the {o["level"]} key.')
    app.metrics.count(f'api {name}')
    return o['fn'](app, check(o['schema'], d or {})) or {}


def markdown():
    """docs/API.md"""
    L = ['# API reference', '', 'Made from the table in `streamavatar/api.py` by `python -m streamavatar docs`. Do not edit by hand.', '',
         'The app answers at `http://127.0.0.1:8765` on this computer only. Every call is a `POST` with a JSON body to `/api/v1/<name>` and the header `X-Key`.',
         'Keys are in `data/api-keys.json`, one per permission level. A higher level can do everything a lower one can. The `deck` key is for your own buttons: it can do what `control` can, even while programs are shut out.', '',
         '| Level | Can |', '|---|---|', '| `read` | look at status, problems and settings |', '| `control` | move the avatar, once `control.on` is true |', '| `settings` | change settings |', '',
         'Answers are JSON: `{"ok": true, ...}`, or `{"ok": false, "error": "..."}` with status 400 (bad request), 403 (wrong key) or 429 (too many calls).',
         'Limits: 20 commands a second, and 60 a second for `raw_pose`.', '', 'The same calls are MCP tools: see [AI.md](AI.md). `GET /metrics` gives Prometheus text (needs the `read` key too).', '']
    for lv, title in zip(LEVELS, ('Look', 'Move the avatar', 'Change settings')):
        L += [f'## {title} (`{lv}` key)', '']
        for n, o in OPS.items():
            if o['level'] != lv:
                continue
            L += [f'### `{n}`', '', o['doc'], '']
            if o['schema']['properties']:
                L += ['| Field | Type | Needed | Meaning |', '|---|---|---|---|']
                for k, p in o['schema']['properties'].items():
                    ch = ' One of: ' + ', '.join(f'`{c}`' for c in p['enum']) + '.' if 'enum' in p else ''
                    L.append(f'| `{k}` | {p["type"]} | {"yes" if k in o["schema"]["required"] else "no"} | {p["description"]}{ch} |')
                L.append('')
            L += ['```json', f'POST /api/v1/{n}', json.dumps(o['example']), '```', '']
    return '\n'.join(L)
