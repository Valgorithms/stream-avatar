# How it fits together

```
 cameras, files, streams, phones        sound          OSC in      scripts, decks, chat, AI
        | sources.py                      | lips.py      | oscin.py        | performer.py
        v                                 |              |                 |
     tracker.py  (one for each camera)    |              |                 |
        | detect.py -> fusion.py -> solve.py, infer.py   |                 |
        v                                 v              v                 v
                     engine.py: mixes everything by body part (motion.py)
        |                       |                        |
        v                       v                        v
   the renderer            outputs/: VRChat,        link.py: other computers
   (one browser page)      SteamVR, VMC
        | raw pixels, once
        v
   frames.py: Spout2, raw stream, preview
```

## The one format

Everything that moves the avatar is a `Motion` (`motion.py`): turns of bones against a T-pose, as quaternions x, y, z, w. Up is +Y, the avatar faces +Z, its left is +X. Beside bones it can hold `root` (hips movement in hip heights), `expr` (VRM expressions), `arkit` (52 face strengths), `look` (eyes, in degrees), `joints` (places in metres, for trackers) and `live`, which says how much the source stands behind each body part.

Parts are torso, head, leftArm, rightArm, legs, leftFingers, rightFingers and face. For each part the source with the highest priority wins, and changes of hand are eased:

| Priority | Source |
|---|---|
| 0 | idle breathing and blinking |
| 9 | another computer's camera |
| 10 | cameras |
| 15 | OSC input |
| 20 | commands: yours over an AI's, an AI's over chat's |

## Files

| File | Job |
|---|---|
| `engine.py` | the app: starts everything, mixes, applies settings |
| `sources.py`, `phones.py` | video in, with reconnecting and plain error texts |
| `picture.py` | cuts small pieces straight out of a decoded frame |
| `runtime.py`, `choose.py`, `models.py` | runs models on NPU, graphics or processor; checks and picks the chip, moves cameras between chips; fetches models |
| `compare.py` | tells a good chip from a wrong one, on pictures of a person |
| `detect.py` | finds and follows body, hands and face |
| `tracker.py` | one camera's loop: skips what didn't change |
| `fusion.py` | several cameras: works out their places, hands over between them |
| `solve.py`, `infer.py`, `filters.py`, `quat.py` | points to bones; hidden legs and the dead zone; smoothing; maths |
| `trackers/` | devices from SteamVR: reading, lining up with the camera, who leads each part, the body in between |
| `lips.py`, `lipfix.py` | sound to mouth shapes; matching an avatar's mouth |
| `performer.py`, `moves.py`, `hotkeys.py` | commands, scripts, poses, recordings, keys |
| `chat/` | viewers' actions; Twitch; subtitles in chat |
| `plugins/`, `speech.py` | the plugin bus, subtitles, OBS captions; speech to text |
| `oscin.py`, `outputs/` | OSC in; VMC, VRChat and SteamVR out |
| `frames.py`, `packed.py` | finished pictures for every output; the picture for another computer |
| `link.py` | encrypted link: lending a processor, a remote camera, a remote screen |
| `autostart.py`, `hidden_helper.pyw` | the helper that starts by itself at sign-in, with no window |
| `rigmesh_bridge.py`, `rigmesh_worker.py`, `rigmesh_control.py` | optional adapter (using `external/rigmesh/sdks/python`), loopback RM01 pose/face/hand worker, and opt-in loopback RM01 control endpoint for a local `rigmesh` node (`external/rigmesh`) |
| `guide.py` | shows the guides in `docs/` as pages of the control page |
| `priority.py` | asks the network to pass the link on first, and Windows not to slow the program down |
| `governor.py`, `presets.py`, `bench.py` | limits, presets, the benchmark |
| `metrics.py`, `diagnose.py` | measurements, and problems with their fixes |
| `sim/` | pretend person, webcam, SteamVR, laptop, VRChat and OBS, the scenes, and the score against the true movement |
| `config.py`, `settingsdoc.py` | settings, checks, undo; their documentation |
| `api.py`, `server.py`, `mcp.py` | the table of calls, the local web server, AI tools |
| `browser.py`, `webroot/`, `web/stage.js` | starts the renderer; the pages; how the avatar is drawn |
| `unitycheck.py` | reads a Unity project and lists what an export will lose |

## Drawing

One Edge or Chrome process shows one page, in a window or hidden. It loads the VRM with three.js and three-vrm, draws each frame once, and sends the pixels back over a local WebSocket. `frames.Hub` keeps the newest one and every output reads it from there. Nothing is drawn when there is no window and no output wants pictures.

## Adding things

- **A command**: `moves.parse`, `Performer.run`, `HELP`. Scripts, decks, hotkeys, chat and AI all get it.
- **An API call and AI tool**: one `op(...)` in `api.py`.
- **A plugin**: a class with `start`, `stop` and `status` in `plugins/`, one line in `PLUGINS`, and a group in `config.DEFAULTS` with `on`. It hears `sound`, `say` and `line` on `app.bus`. `plugins/subtitles.py` is the example.
- **Another chat site**: send its events to `chat.Director.event`, as `chat/twitch.py` does.
- **A simulated situation**: one `scene(...)` in `sim/scenes.py`, with the limits it has to keep. GitHub then plays it on every change.
- **An output**: a class with `send(motion)`, `status` and `stop` in `outputs/`.

## Who may do what

| Door | Open to | Key |
|---|---|---|
| Control page, port 8765 | this computer | made new at each start, and passed to your browser in the address |
| `/api/v1`, `/metrics` | this computer | read, control or settings key |
| `/deck/do`, `/ws/deck` | this computer | deck key; counts as you |
| `/subtitles` | this computer | view key; shows lines only |
| Phone page, port 8768 | your network, when on | code in the link; can only send pictures |
| Link, port 8766 | your network, when on | pairing code; AES-GCM with a key from scrypt |
| `listen:` inputs | your network, while one is added | none: anybody there can send it a picture. Only you can add one |
| `/ws/pose` | this computer | read key; shows movement only |
| Raw stream, port 9550 | this computer | none |

The local server also refuses other web pages (Origin) and other host names (Host), so a page in your browser can't reach it.
