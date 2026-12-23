# Moves: poses, scripts, Stream Decks and hotkeys

Every button, script and AI uses the same short commands.

| Command | Does |
|---|---|
| `gesture wave right` | plays a gesture: wave, raise_hand, point, thumbs_up, nod, shake_head, shrug, bow, cheer, think |
| `pose hands_on_hips for 5 ease 0.4` | holds a pose: relaxed, hands_on_hips, arms_up, t_pose, arms_open, or one of yours |
| `emotion happy 0.8 for 4` | neutral, happy, sad, angry, relaxed, surprised |
| `look 25 5 for 2` | turns the head: degrees to the avatar's left, then up |
| `hand left peace for 3` | open, relaxed, fist, point, peace, thumbs_up |
| `say "Hello there" for 1.2` | moves the mouth; makes no sound |
| `walk 1 0 for 2` | walks on the spot: forward, then turn |
| `turn leftUpperArm 0 0 -40 for 2` | turns one bone by degrees around x, y and z |
| `show Hat`, `hide Hat` | shows or hides a part of the avatar by its name in the file |
| `skin night`, `skin off` | puts other textures on, from `data/skins` ([AVATAR.md](AVATAR.md#texture-swaps)) |
| `subtitles hide` | takes back waiting subtitles and clears the screen; also `on` and `off` |
| `sound hello.wav` | plays a sound from the moves folder; lips follow it when lip sync by sound is on |
| `play my_dance` | plays a script or a recording |
| `strength 0.8` | makes all played moves smaller or bigger |
| `param Tail 1` | sets a VRChat avatar parameter, if you allowed commands into VRChat |
| `stop` | lets go of everything |

Body parts that a move doesn't use keep following your camera.

## Save a pose, record a movement

On the control page under **Moves**: stand how you like, type a name, press **Save my pose**. Or press **Record**, move, and stop.

Everything is a plain file in `data/moves`: `name.pose.json`, `name.rec.jsonl`, `name.txt`.

## Scripts

A script is a text file in `data/moves`. Each line is a time and a command. `+` counts from the line before; no time means together with it.

```
# hello.txt
0     gesture wave
0.3   say "Hello everyone" for 1.2
0.3   emotion happy for 3
+2    pose hands_on_hips for 3 ease 0.5
6     wait
```

`loop 3` or `loop forever` repeats it. `wait` gives it its length. `end hold` keeps the last moves; `end release` (the default) lets go.

Scripts can only list these commands. They can't read your files, run programs or send anything out, so a script from somebody else is safe to try. The text of `say` can show on your own subtitle screen, never in captions or in your chat.

## Stream Deck

1. Open `com.valgorithms.stream-avatar.streamDeckPlugin` from the `streamdeck` folder. Stream Deck 7.1 or newer installs it.
2. Drag **Play a move** onto a key.
3. On the control page, open **Stream decks and hotkeys**, show the deck key, and paste it into the key's settings. You do this once.
4. Pick a move. Choose whether a press plays it once, switches it on and off, or holds it while pressed.

Keys light up while their move plays. **Stop** drops everything; holding it for a second also shuts out AI and chat until you allow them again. On a Stream Deck +, the **Strength** dial makes moves bigger or smaller.

To build the plugin file yourself: `npx @elgato/cli pack streamdeck/com.valgorithms.stream-avatar.sdPlugin`.

## Other decks

Anything that can open a web address works:

```
http://127.0.0.1:8765/deck/do?key=<deck key>&mode=toggle&command=pose%20t_pose
```

`mode` is `once`, `toggle`, `hold` or `release`. For live buttons, connect a WebSocket to `/ws/deck?key=<deck key>`, send `{"id": 1, "command": "gesture wave", "mode": "once"}`, and read `state` messages.

## Hotkeys

On the control page, one a line: `ctrl+alt+1 = gesture wave`, or `f13 = toggle pose t_pose`. They work while other programs are in front. Windows only reports the combinations you chose; the app never sees other typing.

## Who wins

Yours beat an AI's, and an AI's beat chat's. Nobody else can replace or stop a move you started, or save over your scripts, poses and recordings.
