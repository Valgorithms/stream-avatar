"""What each setting means. docs/SETTINGS.md is made from this and from the defaults, and a test keeps them complete."""
import json

from .config import CHOICES, DEFAULTS, LIMITS, SOURCE

ABOUT = {
    'sources': 'The video inputs, as a list. See the table for one source below, and [CAMERAS.md](CAMERAS.md).',
    'avatar': 'Path to your .vrm file. Empty shows the sample, `off` draws nothing and sends tracking only.',
    'window': 'Show the avatar in a window. Off runs it hidden.',
    'width': 'Picture width for OBS.', 'height': 'Picture height for OBS.', 'fps': 'Pictures drawn a second, at most.',
    'framing': 'What is in the picture.', 'yaw': 'Turns the view around the avatar, in degrees.', 'zoom': 'Bigger is closer.', 'raise': 'Moves the view up or down.', 'background': 'Empty is transparent. Or a colour such as `#00ff00`.',
    'mirror': 'Your left is the picture\'s left, as in a mirror. VRChat and SteamVR always get the real sides.',
    'port': 'Port of the control page and the API.',
    'tracking.device': '`auto`, `NPU`, `GPU`, `CPU`, one of several such as `GPU.1`, or part of its name such as `nvidia`. Auto takes the NPU, and a graphics chip when speed needs it. See [PERFORMANCE.md](PERFORMANCE.md#which-chip-does-the-tracking).', 'tracking.model': 'Body model.', 'tracking.threads': 'Processor threads for each model.', 'tracking.track_fps': 'Pictures tracked a second, at most.',
    'tracking.face': 'Track the face. Off loads nothing for it.', 'tracking.hands': 'Track the hands. Off loads nothing for them.', 'tracking.smoothing': 'Higher is steadier and a little later.', 'tracking.height': 'Your height in metres, for VRChat and SteamVR trackers.',
    'tracking.skip_still': 'Reuse the last answer while nothing in the picture moves.', 'tracking.brighten': 'Lift dark pictures before tracking.', 'tracking.lower_body': 'What legs do when the camera can\'t see them.', 'tracking.people': '`hold` waits up to 4 seconds for the same person before following somebody else.',
    'tracking.deadzone.head': 'How much shaking of the head is ignored. 0 is none.', 'tracking.deadzone.arms': 'The same for arms.', 'tracking.deadzone.legs': 'The same for legs.',
    **{f'tracking.strength.{k}': f'Size of {n} movements. 0 holds a relaxed pose, 2 doubles them.' for k, n in (('head', 'head'), ('torso', 'body'), ('leftArm', 'left arm'), ('rightArm', 'right arm'), ('legs', 'leg'))},
    'audio.input': '`off`, `mic`, `mic:<name>`, `system`, `stream`, `rigmesh:<device_id>`, `rigmesh:bus:<busId>`, a file or an address. See [LIPS.md](LIPS.md) and [ANDROID_AND_STREAM.md](ANDROID_AND_STREAM.md).', 'audio.mix': 'Who moves the mouth: `auto` lets the camera win when it sees the face well.', 'audio.delay_ms': 'Holds the lips back this long.', 'audio.gain': 'Makes a quiet input louder.',
    'outputs.spout.on': 'Spout2 for OBS. Windows only.', 'outputs.spout.name': 'The name OBS shows.', 'outputs.raw.on': 'The raw stream for an OBS Media Source.', 'outputs.raw.port': 'Its port.',
    'outputs.vmc.on': 'Tracking for Warudo, VSeeFace, VNyan and others.', 'outputs.vmc.host': 'Where they run.', 'outputs.vmc.port': 'Their port.',
    'outputs.vrchat.on': 'OSC to VRChat. See [VRCHAT.md](VRCHAT.md).', 'outputs.vrchat.host': 'Your Quest\'s address, or this computer.', 'outputs.vrchat.port': 'VRChat\'s OSC port.', 'outputs.vrchat.trackers': 'Send body trackers. VRChat uses them in VR only.', 'outputs.vrchat.elbows': 'Send elbows too.',
    'outputs.vrchat.align': 'Keep the trackers lined up with the headset all the time, once, or never.', 'outputs.vrchat.walk': 'Walk by marching on the spot.', 'outputs.vrchat.face': 'Send face movement.', 'outputs.vrchat.fingers': 'Send finger curls over OSC avatar parameters.',
    'outputs.steamvr.on': 'Trackers in SteamVR through Virtual Motion Tracker.', 'outputs.steamvr.host': 'Where SteamVR runs.', 'outputs.steamvr.port': 'VMT\'s port.', 'outputs.steamvr.headless': 'No headset: move a pretend one and two controllers.', 'outputs.steamvr.hands': '`auto`, `on`, `off`, or `fingers`: send controllers (`auto` does so without a headset only; `fingers` sends hand skeletons only without virtual controllers).', 'outputs.steamvr.skeleton': '`scalar` (5 finger curls) or `bones` (31 OpenVR hand skeleton bones via `/VMT/Skeleton/Unity`).',
    'osc_in.on': 'Take hands, face and controls from other programs.', 'osc_in.port': 'The port they send to.',
    'link.on': 'Let your other computers join.', 'link.port': 'The port they use.', 'link.code': 'The pairing code. Made by itself.', 'link.priority': 'Ask Windows and the Wi-Fi to pass the link to your other computers on before other traffic. It marks only this program\'s own connection.', 'link.screen_mbps': 'Network use for sending the picture to another computer.',
    'rigmesh.on': 'Offload pose, face and hand landmark models to a local Rigmesh node over loopback RM01 IPC, with instant local fallback.', 'rigmesh.state_dir': 'Folder holding `ipc.json` and `ipc-token` for automatic Rigmesh discovery. Empty uses `RIGMESH_STATE_DIR` or `RIGMESH_IPC_PORT`/`RIGMESH_IPC_TOKEN`.', 'rigmesh.workloads': 'Which landmark models to offload over Rigmesh.', 'rigmesh.jpeg_quality': 'JPEG quality for Rigmesh crop transfers (`1` to `100`). `0` sends lossless raw RGB.', 'rigmesh.timeout_ms': 'Per-frame Rigmesh IPC timeout and latency budget in milliseconds.', 'rigmesh.control': 'Expose a loopback-only, token-authenticated RM01 control endpoint for Rigmesh status, diagnose, chip, move, preset and stop ops.', 'rigmesh.control_port': 'Port on `127.0.0.1` for the Rigmesh control endpoint. `0` picks a free port; otherwise `1024` to `65535`.',
    'phones.on': 'Let phones join as cameras.', 'phones.port': 'The port of their page.',
    'idle': 'Breathing, blinking and small movements for parts nobody moves.', 'auto_setup': 'Measure the computer on the first start and pick settings.',
    'limits.adjust': 'Lower quality by itself when the computer is too busy, and bring it back.', 'limits.cpu_percent': 'Most of the whole processor to use. 0 is no limit.', 'limits.gpu_percent': 'Most the graphics card may be busy with everything together. NVIDIA only. 0 is no limit.', 'limits.delay_ms': 'Longest delay from camera to picture. 0 is no limit.', 'limits.battery': '`save` lowers quality on battery.',
    'hotkeys': 'Keys and commands, such as `{"ctrl+alt+1": "gesture wave"}`. See [MOVES.md](MOVES.md).',
    'control.on': 'Let programs with a key move the avatar.', 'control.into_vrchat': 'Let commands reach VRChat too. Read [VRCHAT.md](VRCHAT.md#what-stays-out) first.',
    'chat.on': 'Let Twitch viewers play your actions. See [CHAT.md](CHAT.md).', 'chat.client_id': 'Client ID of your Twitch app.', 'chat.queue': 'Actions that may wait.', 'chat.gap_seconds': 'Pause between two actions.', 'chat.person_seconds': 'How long one person waits between actions.', 'chat.actions': 'The list of actions.',
    'hybrid.on': 'Use a headset, controllers and trackers from SteamVR together with the cameras. See [HYBRID.md](HYBRID.md).', 'hybrid.devices': 'Choices for single devices: `use`, `part` and `guess`.', **{f'hybrid.prefer.{p}': 'What moves this part first: `auto`, `devices` or `camera`.' for p in ('torso', 'head', 'leftArm', 'rightArm', 'legs', 'leftFingers', 'rightFingers')},
    'subtitles.on': 'Show what you say. See [SUBTITLES.md](SUBTITLES.md).', 'subtitles.input': '`same` as lip sync, or another sound.', 'subtitles.whisper_folder': 'A Whisper model in OpenVINO format, in place of the small one.', 'subtitles.whisper_device': 'Where it runs.', 'subtitles.words': 'Wrong and right words.', 'subtitles.block': 'Words that drop the whole line.',
    'subtitles.hold_seconds': 'Wait before showing a line.', 'subtitles.say': 'Show the text of `say` commands too, on the screen only.', 'subtitles.save': 'Keep transcripts in `data/transcripts`.', 'subtitles.lines': 'Lines on screen.', 'subtitles.size': 'Letter height in pixels.', 'subtitles.show_seconds': 'Shortest time a line stays.', 'subtitles.position': 'Where on the screen.', 'subtitles.font': 'A font installed on this computer.', 'subtitles.color': 'Letter colour.', 'subtitles.back': 'Colour behind the letters.',
    'subtitles.obs.on': 'Closed captions through OBS.', 'subtitles.obs.host': 'Where OBS runs.', 'subtitles.obs.port': 'Its WebSocket port.', 'subtitles.obs.password': 'Its WebSocket password.',
    'subtitles.twitch.on': 'Post lines to your Twitch chat.', 'subtitles.twitch.when': '`always`, or `asked` for two minutes after `!cc`.', 'subtitles.twitch.prefix': 'What each message starts with.', 'subtitles.twitch.gap_seconds': 'Shortest time between messages.', 'subtitles.twitch.account': 'Your account, or another one.',
}
SOURCES = {'input': 'What to read.', 'name': 'What to call it.', 'rotate': '0, 90, 180 or 270 degrees.', 'fov': 'The camera\'s wide angle in degrees. Webcams are about 60, phones about 70.', 'tilt': 'Degrees the camera looks down. Empty finds it by itself.', 'delay_ms': 'How late this camera\'s pictures arrive, to line cameras up.', 'loop': 'Start a file again at its end.'}


def flat(d, at=''):
    for k, v in d.items():
        if isinstance(v, dict) and v:
            yield from flat(v, at + k + '.')
        else:
            yield at + k, v


def markdown():
    L = ['# Settings', '', 'Made from `streamavatar/settingsdoc.py` by `python -m streamavatar docs`. Do not edit by hand.', '', 'Most of these are on the control page. All are in `data/settings.json`, and can be given at the start: `start.bat --set "{\\"fps\\": 30}"`. Settings given that way last until the app closes.', '',
         '| Setting | Default | Meaning |', '|---|---|---|']
    for k, v in flat(DEFAULTS):
        last = k.split('.')[-1]
        ch, li = CHOICES.get(last), LIMITS.get('.'.join(k.split('.')[-2:]), LIMITS.get(last))
        more = ' One of ' + ', '.join(f'`{c}`' for c in ch) + '.' if ch else f' {li[0]} to {li[1]}.' if li and isinstance(v, (int, float)) and not isinstance(v, bool) else ''
        L.append(f'| `{k}` | `{json.dumps(v)}` | {ABOUT[k]}{more} |')
    L += ['', '## One source', '', '| Field | Default | Meaning |', '|---|---|---|'] + [f'| `{k}` | `{json.dumps(v)}` | {SOURCES[k]} |' for k, v in SOURCE.items()]
    from .presets import describe
    L += ['', '## Presets', '', 'Each is only a group of the settings above. Pick them on the control page, or with the `preset` call. **Undo** puts back what was there.', '', '| Preset | For | Changes |', '|---|---|---|']
    for g in describe().values():
        L += [f"| `{k}` | {v['about']} | `{json.dumps(v['settings'])}` |" for k, v in g.items()]
    return '\n'.join(L)
