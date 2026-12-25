# API reference

Made from the table in `streamavatar/api.py` by `python -m streamavatar docs`. Do not edit by hand.

The app answers at `http://127.0.0.1:8765` on this computer only. Every call is a `POST` with a JSON body to `/api/v1/<name>` and the header `X-Key`.
Keys are in `data/api-keys.json`, one per permission level. A higher level can do everything a lower one can. The `deck` key is for your own buttons: it can do what `control` can, even while programs are shut out.

| Level | Can |
|---|---|
| `read` | look at status, problems and settings |
| `control` | move the avatar, once `control.on` is true |
| `settings` | change settings |

Answers are JSON: `{"ok": true, ...}`, or `{"ok": false, "error": "..."}` with status 400 (bad request), 403 (wrong key) or 429 (too many calls).
Limits: 20 commands a second, and 60 a second for `raw_pose`.

The same calls are MCP tools: see [AI.md](AI.md). `GET /metrics` gives Prometheus text (needs the `read` key too).

## Look (`read` key)

### `status`

Everything measured right now: cameras, tracking quality, outputs, speed, CPU and memory.

```json
POST /api/v1/status
{}
```

### `diagnose`

Problems found and what to do about each, in plain words. Some carry a setting_change that fixes them.

```json
POST /api/v1/diagnose
{}
```

### `trackers`

Headset, controllers and body trackers from SteamVR: what each is worn on, whether it leads, and which source moves each body part. Also how well they are lined up with the camera.

```json
POST /api/v1/trackers
{}
```

### `simulation`

How the running simulation goes, and the full result of the last one: degrees off the true movement, jumps, delay, how well the spaces are lined up, and what the pretend VRChat, SteamVR and OBS received. Simulated results say nothing about real hardware.

```json
POST /api/v1/simulation
{}
```

### `scenes`

The situations that can be simulated, what each does, and what the app has to manage in it.

```json
POST /api/v1/scenes
{}
```

### `events`

The last things that happened: cameras dropping, people found or lost, errors.

```json
POST /api/v1/events
{}
```

### `settings`

All current settings. The pairing code is left out.

```json
POST /api/v1/settings
{}
```

### `avatar`

What is known about the loaded avatar: format, mouth shapes, expressions, and problems found with its lip sync.

```json
POST /api/v1/avatar
{}
```

### `control_status`

What the avatar is playing on command, and whether outside control is stopped.

```json
POST /api/v1/control_status
{}
```

### `microphones`

Sound inputs that can be used for lip sync.

```json
POST /api/v1/microphones
{}
```

### `moves`

Everything that can be played: ready-made and saved poses, gestures, scripts, recordings, sounds, and the parts of the avatar that can be shown or hidden.

```json
POST /api/v1/moves
{}
```

## Move the avatar (`control` key)

### `gesture`

Play one gesture: wave: Wave with one hand. raise_hand: Hold one hand up. point: Point at the viewer. thumbs_up: Give a thumbs up. nod: Nod yes. shake_head: Shake the head no. shrug: Shrug. bow: Bow politely. cheer: Throw both arms up. think: Hand to the chin, looking up.

| Field | Type | Needed | Meaning |
|---|---|---|---|
| `name` | string | yes | The gesture. One of: `wave`, `raise_hand`, `point`, `thumbs_up`, `nod`, `shake_head`, `shrug`, `bow`, `cheer`, `think`. |
| `side` | string | no | Which hand: the avatar's own left or right. One of: `left`, `right`. |

```json
POST /api/v1/gesture
{"name": "wave", "side": "right"}
```

### `pose`

Hold a pose for a while.

| Field | Type | Needed | Meaning |
|---|---|---|---|
| `name` | string | yes | The pose. One of: `relaxed`, `hands_on_hips`, `arms_up`, `t_pose`, `arms_open`. |
| `seconds` | number | no | How long it lasts. |

```json
POST /api/v1/pose
{"name": "hands_on_hips", "seconds": 5}
```

### `emotion`

Show an emotion on the face.

| Field | Type | Needed | Meaning |
|---|---|---|---|
| `name` | string | yes | The emotion. One of: `neutral`, `happy`, `sad`, `angry`, `relaxed`, `surprised`. |
| `strength` | number | no | 0 to 1. |
| `seconds` | number | no | How long it lasts. |

```json
POST /api/v1/emotion
{"name": "happy", "strength": 0.8, "seconds": 4}
```

### `look`

Turn the head and eyes.

| Field | Type | Needed | Meaning |
|---|---|---|---|
| `yaw` | number | no | Degrees, + is the avatar's left. |
| `pitch` | number | no | Degrees, + is up. |
| `seconds` | number | no | How long it lasts. |

```json
POST /api/v1/look
{"yaw": 25, "pitch": 5, "seconds": 2}
```

### `hand`

Shape one hand.

| Field | Type | Needed | Meaning |
|---|---|---|---|
| `side` | string | yes | Which hand: the avatar's own left or right. One of: `left`, `right`. |
| `shape` | string | yes | The shape. One of: `open`, `relaxed`, `fist`, `point`, `peace`, `thumbs_up`. |
| `seconds` | number | no | How long it lasts. |

```json
POST /api/v1/hand
{"side": "left", "shape": "peace", "seconds": 3}
```

### `say`

Move the mouth as if saying a text. This makes no sound: play your speech yourself, and pass its length so both match.

| Field | Type | Needed | Meaning |
|---|---|---|---|
| `text` | string | yes | English text. |
| `seconds` | number | no | Length of your sound. |

```json
POST /api/v1/say
{"text": "Hello there!", "seconds": 1.2}
```

### `walk`

Walk on the spot. With VRChat or SteamVR output and walking on, the avatar moves through the world.

| Field | Type | Needed | Meaning |
|---|---|---|---|
| `forward` | number | no | -1 to 1. |
| `turn` | number | no | -1 to 1, + turns right. |
| `seconds` | number | no | How long it lasts. |

```json
POST /api/v1/walk
{"forward": 1, "seconds": 2}
```

### `raw_pose`

Send bone turns directly, up to 60 times a second. Turns are quaternions x, y, z, w against a T-pose. Lets go 1 second after the last one.

| Field | Type | Needed | Meaning |
|---|---|---|---|
| `motion` | object | yes | bones, root, expr, arkit, look and live, as in docs/ARCHITECTURE.md. |

```json
POST /api/v1/raw_pose
{"motion": {"bones": {"head": [0, 0.17, 0, 0.98]}}}
```

### `stop`

Drop every command now. Cameras or idle movement take over smoothly.

```json
POST /api/v1/stop
{}
```

### `do`

Run one command written as text, the same as in scripts and on stream decks: `gesture wave right`, `pose hands_on_hips for 5 ease 0.4`, `emotion happy 0.8 for 4`, `look 25 5 for 2`, `hand left peace for 3`, `say "Hello there" for 1.2`, `walk 1 0 for 2`, `turn leftUpperArm 0 0 -40 for 2 ease 0.3`, `show Hat`, `hide Hat`, `skin night`, `param Tail 1`, `sound hello.wav`, `play my_dance`, `strength 0.8`, `subtitles hide`, `stop`.

| Field | Type | Needed | Meaning |
|---|---|---|---|
| `command` | string | yes | The command. |
| `mode` | string | no | once, toggle (again to let go) or hold (until release). One of: `once`, `toggle`, `hold`. |

```json
POST /api/v1/do
{"command": "pose t_pose for 3", "mode": "once"}
```

### `release`

Let go of what a command started.

| Field | Type | Needed | Meaning |
|---|---|---|---|
| `command` | string | yes | The same command. |

```json
POST /api/v1/release
{"command": "pose t_pose"}
```

## Change settings (`settings` key)

### `save_pose`

Save how the avatar stands right now as a named pose.

| Field | Type | Needed | Meaning |
|---|---|---|---|
| `name` | string | yes | Its name. |
| `parts` | array | no | Only these: torso, head, leftArm, rightArm, legs, leftFingers, rightFingers, face. |

```json
POST /api/v1/save_pose
{"name": "my pose", "parts": ["leftArm", "rightArm"]}
```

### `save_script`

Save a script of commands with times. It is checked first. See docs/MOVES.md.

| Field | Type | Needed | Meaning |
|---|---|---|---|
| `name` | string | yes | Its name. |
| `script` | string | yes | The lines. |

```json
POST /api/v1/save_script
{"name": "hello", "script": "0 gesture wave\n0.5 say \"Hello\""}
```

### `record`

Start recording the avatar's movement, up to ten minutes.

| Field | Type | Needed | Meaning |
|---|---|---|---|
| `name` | string | yes | Its name. |

```json
POST /api/v1/record
{"name": "my dance"}
```

### `record_stop`

Finish the recording.

```json
POST /api/v1/record_stop
{}
```

### `preset`

Use a ready-made group of settings. auto measures this computer and picks low, balanced or high.

| Field | Type | Needed | Meaning |
|---|---|---|---|
| `name` | string | yes | The preset. One of: `auto`, `low`, `balanced`, `high`, `desk`, `standing`, `small_room`, `low_light`, `several_people`, `wireless`, `game_beside`, `headset_and_camera`, `vrchat_and_laptop`, `seated`, `small_movements`, `head_and_face_only`, `full_strength`. |

```json
POST /api/v1/preset
{"name": "desk"}
```

### `change_settings`

Change settings, for example {"tracking": {"smoothing": 1.5}}. Checked, saved, recorded, and undoable. "control", "link", "rigmesh", "chat", "phones", "subtitles" and "hotkeys" are for the person only.

| Field | Type | Needed | Meaning |
|---|---|---|---|
| `changes` | object | yes | Only the settings to change. |

```json
POST /api/v1/change_settings
{"changes": {"tracking": {"smoothing": 1.2}}}
```

### `tracker`

Use or ignore one device, or say where it is worn. With only an id, it goes back to automatic.

| Field | Type | Needed | Meaning |
|---|---|---|---|
| `id` | string | yes | From "trackers". |
| `use` | string | no | auto uses it whenever it works. One of: `auto`, `off`. |
| `part` | string | no | Where it is worn. One of: `auto`, `hips`, `chest`, `leftFoot`, `rightFoot`, `leftKnee`, `rightKnee`, `leftElbow`, `rightElbow`, `leftHand`, `rightHand`. |
| `guess` | string | no | yes: it only works its place out, so a camera that sees the part comes first. One of: `auto`, `yes`, `no`. |

```json
POST /api/v1/tracker
{"id": "tracker-1a2b", "use": "off"}
```

### `prefer`

Say what moves a body part first. auto: a device that measures it, then a camera that sees it, then a guess.

| Field | Type | Needed | Meaning |
|---|---|---|---|
| `part` | string | yes | The body part. One of: `torso`, `head`, `leftArm`, `rightArm`, `legs`, `leftFingers`, `rightFingers`. |
| `source` | string | yes | What comes first. One of: `auto`, `devices`, `camera`. |

```json
POST /api/v1/prefer
{"part": "legs", "source": "camera"}
```

### `simulate`

Run the whole app on a pretend person, webcam, headset, laptop, VRChat or OBS, with no hardware at all. Settings and sources go back when it ends, and nothing is sent to a real VRChat or SteamVR.

| Field | Type | Needed | Meaning |
|---|---|---|---|
| `scene` | string | yes | The situation. See "scenes". One of: `webcam`, `dark_room`, `blurry`, `stutter`, `desk`, `unplugged`, `two_webcams`, `quest`, `trackers`, `come_and_go`, `bad_tracker`, `steamvr_restarts`, `no_camera`, `vrchat`, `vrchat_desktop`, `vrchat_fingers`, `steamvr_trackers`, `obs`, `laptop`, `laptop_bad_wifi`, `vrchat_and_laptop`, `everything`. |
| `seconds` | number | no | How long. 0 runs until "simulate_stop". |
| `camera` | object | no | Faults for the pretend camera, as listed in "scenes". |
| `devices` | object | no | Other pretend devices: where each is worn, and vive for a real tracker or virtual desktop for a guessed one. |
| `while_streaming` | boolean | no | Go ahead although OBS is receiving the avatar. |

```json
POST /api/v1/simulate
{"scene": "quest", "camera": {"light": 0.3}}
```

### `simulate_event`

Let something happen in the running simulation.

| Field | Type | Needed | Meaning |
|---|---|---|---|
| `what` | string | yes | What happens. One of: `camera`, `unplug`, `plug_in`, `steamvr_quits`, `steamvr_starts`, `laptop`, `join`, `leave`, `put_down`, `pick_up`, `sleep`, `wake`, `lose`, `find`, `slip`, `drift`, `no_drift`, `shake`, `battery`, `hands`, `controllers`. |
| `who` | string | no | Where the device is worn, or sim:front or sim:side for a camera. |
| `value` | string | no | For laptop: cable, good_wifi, wifi_6ghz, wifi_5ghz, poor_wifi, terrible_wifi, cut, plug_in, sleep or wake. For slip, drift, shake and battery: a number. |
| `camera` | object | no | For camera: its new faults. |

```json
POST /api/v1/simulate_event
{"what": "put_down", "who": "leftHand"}
```

### `simulate_stop`

End the simulation, put the settings back, and give its result.

```json
POST /api/v1/simulate_stop
{}
```

### `undo_settings`

Put back what a program's last settings change replaced.

```json
POST /api/v1/undo_settings
{}
```

### `recenter`

Take the next moment as standing in the middle, looking ahead, face at rest.

```json
POST /api/v1/recenter
{}
```

### `fix_lips`

Match the avatar's mouth and eye shapes by itself and save that for this avatar. The avatar file is not changed.

```json
POST /api/v1/fix_lips
{}
```

### `teach_vowel`

Listen for two seconds while the person holds one vowel, and use their voice for it. aa as in father, ih as in see, ou as in you, ee as in bed, oh as in thought.

| Field | Type | Needed | Meaning |
|---|---|---|---|
| `vowel` | string | yes | The vowel. One of: `aa`, `ih`, `ou`, `ee`, `oh`. |

```json
POST /api/v1/teach_vowel
{"vowel": "aa"}
```

### `save_report`

Save a diagnostic file with measurements, events and settings. It holds no pictures, sound, addresses or codes.

```json
POST /api/v1/save_report
{}
```

