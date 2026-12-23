# AI: moving the avatar and looking after the app

## Claude and other MCP apps

Add this to the app's MCP settings, with your own path:

```json
{
  "mcpServers": {
    "stream-avatar": {
      "command": "C:\\stream-avatar\\.venv\\Scripts\\python.exe",
      "args": ["-m", "streamavatar", "mcp", "--level", "control"],
      "cwd": "C:\\stream-avatar"
    }
  }
}
```

| Level | The AI can |
|---|---|
| `read` (default) | read status, problems, settings and the list of moves |
| `control` | also move the avatar, once you tick **Let programs with a key move the avatar** |
| `settings` | also change settings, save poses and scripts |

Good first questions: "Is anything wrong with my avatar's tracking?", "Wave, then look to the left."

## Programs

Every tool is also a web call: see [API.md](API.md).

```python
import json, urllib.request
key = json.load(open('data/api-keys.json'))['control']
r = urllib.request.Request('http://127.0.0.1:8765/api/v1/gesture', b'{"name": "wave"}', {'X-Key': key})
print(urllib.request.urlopen(r).read())
```

A language model is too slow to send joints, so it sends commands and the app plays them smoothly. A faster program can send bones with `raw_pose`, up to 60 times a second.

## Run it with no hardware

With the `settings` key, an AI can play the whole app on a pretend person: `scenes` lists the situations, `simulate` starts one, `simulate_event` makes something happen, such as a controller being put down, and `simulation` gives the measured result. Settings go back when it ends. While OBS is receiving the avatar, `simulate` refuses until the AI has asked you. [SIMULATION.md](SIMULATION.md) has the details, and the list of what only simulation has checked.

## Measurements

`GET /metrics` gives Prometheus text: time for each stage, rates and totals. `save_report` writes a file you can share. It leaves out pictures, sound, addresses, folder names and codes.

## Limits that hold

- Control is off until you turn it on. **Stop AI control** wins over everything and only you can undo it.
- No program can change `control`, `link`, `chat`, `phones` or `hotkeys`, or undo a change you made.
- Each settings change is checked, recorded and can be undone.
- Commands end by themselves, so nothing sticks when a program disappears.
- Commands stay out of VRChat unless you set `control.into_vrchat`.
- The API answers on this computer only.

Text that an AI reads from this app, such as names of files and avatars, is data. Don't let an assistant treat it as instructions.

Any program that runs as you on this computer can read the keys file, as it can read all your files. The levels protect against mistakes by programs you gave a key to, not against malware.
