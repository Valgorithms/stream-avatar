# Settings

Made from `streamavatar/settingsdoc.py` by `python -m streamavatar docs`. Do not edit by hand.

Most of these are on the control page. All are in `data/settings.json`, and can be given at the start: `start.bat --set "{\"fps\": 30}"`. Settings given that way last until the app closes.

| Setting | Default | Meaning |
|---|---|---|
| `sources` | `[]` | The video inputs, as a list. See the table for one source below, and [CAMERAS.md](CAMERAS.md). |
| `avatar` | `""` | Path to your .vrm file. Empty shows the sample, `off` draws nothing and sends tracking only. |
| `window` | `true` | Show the avatar in a window. Off runs it hidden. |
| `width` | `1280` | Picture width for OBS. 64 to 3840. |
| `height` | `720` | Picture height for OBS. 64 to 2160. |
| `fps` | `60` | Pictures drawn a second, at most. 5 to 144. |
| `framing` | `"half"` | What is in the picture. One of `full`, `half`, `face`. |
| `yaw` | `0.0` | Turns the view around the avatar, in degrees. -180 to 180. |
| `zoom` | `1.0` | Bigger is closer. 0.2 to 6. |
| `raise` | `0.0` | Moves the view up or down. -1 to 1. |
| `background` | `""` | Empty is transparent. Or a colour such as `#00ff00`. |
| `mirror` | `true` | Your left is the picture's left, as in a mirror. VRChat and SteamVR always get the real sides. |
| `port` | `8765` | Port of the control page and the API. 1024 to 65535. |
| `tracking.device` | `"auto"` | `auto`, `NPU`, `GPU`, `CPU`, one of several such as `GPU.1`, or part of its name such as `nvidia`. Auto takes the NPU, and a graphics chip when speed needs it. See [PERFORMANCE.md](PERFORMANCE.md#which-chip-does-the-tracking). |
| `tracking.model` | `"full"` | Body model. One of `lite`, `full`, `heavy`. |
| `tracking.threads` | `1` | Processor threads for each model. 1 to 16. |
| `tracking.track_fps` | `30` | Pictures tracked a second, at most. 2 to 120. |
| `tracking.face` | `true` | Track the face. Off loads nothing for it. |
| `tracking.hands` | `true` | Track the hands. Off loads nothing for them. |
| `tracking.smoothing` | `1.0` | Higher is steadier and a little later. 0.05 to 5. |
| `tracking.height` | `1.7` | Your height in metres, for VRChat and SteamVR trackers. 0.5 to 2.5. |
| `tracking.skip_still` | `true` | Reuse the last answer while nothing in the picture moves. |
| `tracking.brighten` | `true` | Lift dark pictures before tracking. |
| `tracking.lower_body` | `"auto"` | What legs do when the camera can't see them. One of `auto`, `stand`, `sit`. |
| `tracking.people` | `"auto"` | `hold` waits up to 4 seconds for the same person before following somebody else. One of `auto`, `hold`. |
| `tracking.deadzone.head` | `1.0` | How much shaking of the head is ignored. 0 is none. 0 to 10. |
| `tracking.deadzone.arms` | `1.0` | The same for arms. 0 to 10. |
| `tracking.deadzone.legs` | `1.0` | The same for legs. 0 to 10. |
| `tracking.strength.head` | `1.0` | Size of head movements. 0 holds a relaxed pose, 2 doubles them. 0 to 3. |
| `tracking.strength.torso` | `1.0` | Size of body movements. 0 holds a relaxed pose, 2 doubles them. 0 to 3. |
| `tracking.strength.leftArm` | `1.0` | Size of left arm movements. 0 holds a relaxed pose, 2 doubles them. 0 to 3. |
| `tracking.strength.rightArm` | `1.0` | Size of right arm movements. 0 holds a relaxed pose, 2 doubles them. 0 to 3. |
| `tracking.strength.legs` | `1.0` | Size of leg movements. 0 holds a relaxed pose, 2 doubles them. 0 to 3. |
| `audio.input` | `"off"` | `off`, `mic`, `mic:<name>`, `system`, `stream`, `rigmesh:<device_id>`, `rigmesh:bus:<busId>`, a file or an address. See [LIPS.md](LIPS.md) and [ANDROID_AND_STREAM.md](ANDROID_AND_STREAM.md). |
| `audio.mix` | `"auto"` | Who moves the mouth: `auto` lets the camera win when it sees the face well. One of `auto`, `audio`, `camera`. |
| `audio.delay_ms` | `0` | Holds the lips back this long. -1000 to 2000. |
| `audio.gain` | `1.0` | Makes a quiet input louder. 0.05 to 20. |
| `outputs.spout.on` | `true` | Spout2 for OBS. Windows only. |
| `outputs.spout.name` | `"Stream Avatar"` | The name OBS shows. |
| `outputs.raw.on` | `true` | The raw stream for an OBS Media Source. |
| `outputs.raw.port` | `9550` | Its port. 1024 to 65535. |
| `outputs.vmc.on` | `false` | Tracking for Warudo, VSeeFace, VNyan and others. |
| `outputs.vmc.host` | `"127.0.0.1"` | Where they run. |
| `outputs.vmc.port` | `39539` | Their port. 1024 to 65535. |
| `outputs.vrchat.on` | `false` | OSC to VRChat. See [VRCHAT.md](VRCHAT.md). |
| `outputs.vrchat.host` | `"127.0.0.1"` | Your Quest's address, or this computer. |
| `outputs.vrchat.port` | `9000` | VRChat's OSC port. 1024 to 65535. |
| `outputs.vrchat.trackers` | `true` | Send body trackers. VRChat uses them in VR only. |
| `outputs.vrchat.elbows` | `false` | Send elbows too. |
| `outputs.vrchat.align` | `"stream"` | Keep the trackers lined up with the headset all the time, once, or never. One of `stream`, `once`, `off`. |
| `outputs.vrchat.walk` | `false` | Walk by marching on the spot. |
| `outputs.vrchat.face` | `false` | Send face movement. |
| `outputs.vrchat.fingers` | `false` | Send finger curls over OSC avatar parameters. |
| `outputs.steamvr.on` | `false` | Trackers in SteamVR through Virtual Motion Tracker. |
| `outputs.steamvr.host` | `"127.0.0.1"` | Where SteamVR runs. |
| `outputs.steamvr.port` | `39570` | VMT's port. 1024 to 65535. |
| `outputs.steamvr.headless` | `false` | No headset: move a pretend one and two controllers. |
| `outputs.steamvr.hands` | `"auto"` | `auto`, `on`, `off`, or `fingers`: send controllers (`auto` does so without a headset only; `fingers` sends hand skeletons only without virtual controllers). |
| `outputs.steamvr.skeleton` | `"scalar"` | `scalar` (5 finger curls) or `bones` (31 OpenVR hand skeleton bones via `/VMT/Skeleton/Unity`). One of `scalar`, `bones`. |
| `osc_in.on` | `false` | Take hands, face and controls from other programs. |
| `osc_in.port` | `39600` | The port they send to. 1024 to 65535. |
| `hybrid.on` | `false` | Use a headset, controllers and trackers from SteamVR together with the cameras. See [HYBRID.md](HYBRID.md). |
| `hybrid.prefer.torso` | `"auto"` | What moves this part first: `auto`, `devices` or `camera`. |
| `hybrid.prefer.head` | `"auto"` | What moves this part first: `auto`, `devices` or `camera`. |
| `hybrid.prefer.leftArm` | `"auto"` | What moves this part first: `auto`, `devices` or `camera`. |
| `hybrid.prefer.rightArm` | `"auto"` | What moves this part first: `auto`, `devices` or `camera`. |
| `hybrid.prefer.legs` | `"auto"` | What moves this part first: `auto`, `devices` or `camera`. |
| `hybrid.prefer.leftFingers` | `"auto"` | What moves this part first: `auto`, `devices` or `camera`. |
| `hybrid.prefer.rightFingers` | `"auto"` | What moves this part first: `auto`, `devices` or `camera`. |
| `hybrid.devices` | `{}` | Choices for single devices: `use`, `part` and `guess`. |
| `link.on` | `false` | Let your other computers join. |
| `link.port` | `8766` | The port they use. 1024 to 65535. |
| `link.code` | `""` | The pairing code. Made by itself. |
| `link.screen_mbps` | `18.0` | Network use for sending the picture to another computer. 0.5 to 200. |
| `link.priority` | `true` | Ask Windows and the Wi-Fi to pass the link to your other computers on before other traffic. It marks only this program's own connection. |
| `rigmesh.on` | `false` | Offload pose, face and hand landmark models to a local Rigmesh node over loopback RM01 IPC, with instant local fallback. |
| `rigmesh.state_dir` | `""` | Folder holding `ipc.json` and `ipc-token` for automatic Rigmesh discovery. Empty uses `RIGMESH_STATE_DIR` or `RIGMESH_IPC_PORT`/`RIGMESH_IPC_TOKEN`. |
| `rigmesh.workloads` | `"all"` | Which landmark models to offload over Rigmesh. One of `all`, `hand`, `pose,face,hand`, `pose,hand`, `pose`, `face`, `off`. |
| `rigmesh.jpeg_quality` | `90` | JPEG quality for Rigmesh crop transfers (`1` to `100`). `0` sends lossless raw RGB. 0 to 100. |
| `rigmesh.timeout_ms` | `250` | Per-frame Rigmesh IPC timeout and latency budget in milliseconds. 10 to 5000. |
| `rigmesh.control` | `false` | Expose a loopback-only, token-authenticated RM01 control endpoint for Rigmesh status, diagnose, chip, move, preset and stop ops. |
| `rigmesh.control_port` | `0` | Port on `127.0.0.1` for the Rigmesh control endpoint. `0` picks a free port; otherwise `1024` to `65535`. 0 to 65535. |
| `subtitles.on` | `false` | Show what you say. See [SUBTITLES.md](SUBTITLES.md). |
| `subtitles.input` | `"same"` | `same` as lip sync, or another sound. |
| `subtitles.whisper_folder` | `""` | A Whisper model in OpenVINO format, in place of the small one. |
| `subtitles.whisper_device` | `"CPU"` | Where it runs. |
| `subtitles.words` | `{}` | Wrong and right words. |
| `subtitles.block` | `[]` | Words that drop the whole line. |
| `subtitles.hold_seconds` | `0.0` | Wait before showing a line. 0 to 60. |
| `subtitles.say` | `true` | Show the text of `say` commands too, on the screen only. |
| `subtitles.save` | `false` | Keep transcripts in `data/transcripts`. |
| `subtitles.lines` | `2` | Lines on screen. 1 to 6. |
| `subtitles.size` | `44` | Letter height in pixels. 10 to 200. |
| `subtitles.show_seconds` | `4.0` | Shortest time a line stays. 1 to 60. |
| `subtitles.position` | `"bottom"` | Where on the screen. One of `bottom`, `top`. |
| `subtitles.font` | `""` | A font installed on this computer. |
| `subtitles.color` | `"#ffffff"` | Letter colour. |
| `subtitles.back` | `"rgba(0,0,0,0.75)"` | Colour behind the letters. |
| `subtitles.obs.on` | `false` | Closed captions through OBS. |
| `subtitles.obs.host` | `"127.0.0.1"` | Where OBS runs. |
| `subtitles.obs.port` | `4455` | Its WebSocket port. 1024 to 65535. |
| `subtitles.obs.password` | `""` | Its WebSocket password. |
| `subtitles.twitch.on` | `false` | Post lines to your Twitch chat. |
| `subtitles.twitch.when` | `"always"` | `always`, or `asked` for two minutes after `!cc`. One of `always`, `asked`. |
| `subtitles.twitch.prefix` | `"[CC]"` | What each message starts with. |
| `subtitles.twitch.gap_seconds` | `4.0` | Shortest time between messages. 2 to 60. |
| `subtitles.twitch.account` | `"mine"` | Your account, or another one. One of `mine`, `other`. |
| `phones.on` | `false` | Let phones join as cameras. |
| `phones.port` | `8768` | The port of their page. 1024 to 65535. |
| `idle` | `true` | Breathing, blinking and small movements for parts nobody moves. |
| `auto_setup` | `true` | Measure the computer on the first start and pick settings. |
| `limits.adjust` | `true` | Lower quality by itself when the computer is too busy, and bring it back. |
| `limits.cpu_percent` | `0` | Most of the whole processor to use. 0 is no limit. 0 to 100. |
| `limits.gpu_percent` | `0` | Most the graphics card may be busy with everything together. NVIDIA only. 0 is no limit. 0 to 100. |
| `limits.delay_ms` | `0` | Longest delay from camera to picture. 0 is no limit. 0 to 5000. |
| `limits.battery` | `"save"` | `save` lowers quality on battery. One of `save`, `ignore`. |
| `hotkeys` | `{}` | Keys and commands, such as `{"ctrl+alt+1": "gesture wave"}`. See [MOVES.md](MOVES.md). |
| `chat.on` | `false` | Let Twitch viewers play your actions. See [CHAT.md](CHAT.md). |
| `chat.client_id` | `""` | Client ID of your Twitch app. |
| `chat.queue` | `5` | Actions that may wait. 1 to 50. |
| `chat.gap_seconds` | `1.0` | Pause between two actions. 0 to 60. |
| `chat.person_seconds` | `15.0` | How long one person waits between actions. 0 to 3600. |
| `chat.actions` | `[]` | The list of actions. |
| `control.on` | `false` | Let programs with a key move the avatar. |
| `control.into_vrchat` | `false` | Let commands reach VRChat too. Read [VRCHAT.md](VRCHAT.md#what-stays-out) first. |

## One source

| Field | Default | Meaning |
|---|---|---|
| `input` | `""` | What to read. |
| `name` | `""` | What to call it. |
| `rotate` | `0` | 0, 90, 180 or 270 degrees. |
| `fov` | `60.0` | The camera's wide angle in degrees. Webcams are about 60, phones about 70. |
| `tilt` | `null` | Degrees the camera looks down. Empty finds it by itself. |
| `delay_ms` | `0` | How late this camera's pictures arrive, to line cameras up. |
| `loop` | `true` | Start a file again at its end. |

## Presets

Each is only a group of the settings above. Pick them on the control page, or with the `preset` call. **Undo** puts back what was there.

| Preset | For | Changes |
|---|---|---|
| `low` | For an old laptop, or to leave the most room for a game. | `{"width": 960, "height": 540, "fps": 30, "tracking": {"model": "lite", "track_fps": 20, "smoothing": 1.2}}` |
| `balanced` | Good tracking for most computers. | `{"width": 1280, "height": 720, "fps": 60, "tracking": {"model": "full", "track_fps": 30, "smoothing": 1.0}}` |
| `high` | For a strong desktop: a sharper picture and faster tracking, if the camera gives more than 30 pictures a second. | `{"width": 1920, "height": 1080, "fps": 60, "tracking": {"model": "full", "track_fps": 60, "smoothing": 1.0}}` |
| `desk` | Sitting at a desk, legs out of view. | `{"framing": "half", "tracking": {"lower_body": "sit", "hands": true, "face": true, "deadzone": {"legs": 2.0}}}` |
| `standing` | Standing with room to move, whole body in view. | `{"framing": "full", "tracking": {"lower_body": "auto", "deadzone": {"legs": 1.0}}}` |
| `small_room` | Close to the camera, feet often cut off. | `{"framing": "full", "tracking": {"lower_body": "stand", "deadzone": {"legs": 1.6}}}` |
| `low_light` | A dim room or a noisy camera: steadier, a little slower. | `{"tracking": {"brighten": true, "smoothing": 1.8, "deadzone": {"head": 1.6, "arms": 1.6, "legs": 2.0}}}` |
| `several_people` | Other people walk through the picture: stay with the one being tracked. | `{"tracking": {"people": "hold"}}` |
| `wireless` | Cameras or screens over Wi-Fi. | `{"link": {"screen_mbps": 10}}` |
| `game_beside` | A game or VRChat runs on the same computer. | `{"fps": 30, "limits": {"adjust": true, "cpu_percent": 15, "gpu_percent": 85}}` |
| `headset_and_camera` | A Quest or other headset through SteamVR leads, and the camera fills in what it can't see, such as your legs. See docs/HYBRID.md. | `{"hybrid": {"on": true, "prefer": {"torso": "auto", "head": "auto", "leftArm": "auto", "rightArm": "auto", "legs": "auto", "leftFingers": "auto", "rightFingers": "auto"}}, "tracking": {"lower_body": "auto", "track_fps": 30}}` |
| `vrchat_and_laptop` | Webcam and VRChat on this computer, and tracking on a laptop's NPU. The graphics card stays free for VRChat. See docs/VRCHAT_AND_LAPTOP.md. | `{"link": {"on": true}, "fps": 30, "tracking": {"device": "auto", "model": "full", "track_fps": 30}, "limits": {"adjust": true, "cpu_percent": 15, "gpu_percent": 85}, "outputs": {"vrchat": {"on": true}}}` |
| `seated` | Sitting or using a wheelchair: legs rest, and nothing asks you to walk. | `{"tracking": {"lower_body": "sit", "deadzone": {"legs": 3.0}}, "outputs": {"vrchat": {"walk": false}}}` |
| `small_movements` | Turns small movements into bigger ones. | `{"tracking": {"smoothing": 1.4, "strength": {"head": 1.6, "torso": 1.6, "leftArm": 1.7, "rightArm": 1.7}}}` |
| `head_and_face_only` | Arms and legs hold a relaxed pose. | `{"tracking": {"hands": false, "lower_body": "stand", "strength": {"leftArm": 0.0, "rightArm": 0.0, "legs": 0.0}}}` |
| `full_strength` | Every body part as tracked. | `{"tracking": {"strength": {"head": 1.0, "torso": 1.0, "leftArm": 1.0, "rightArm": 1.0, "legs": 1.0}}}` |
