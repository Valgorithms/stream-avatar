# Reading the pose in a program of your own

For a VR world, a game or a tool that wants to know how you move. Three ways, all on the same computer. Several can run at once.

| Way | Good for | How it arrives |
|---|---|---|
| [Pose stream](#pose-stream) | your own program | JSON over a WebSocket, every pose as soon as it is ready |
| [VMC](#vmc) | Unity, Unreal, Godot and avatar programs with a VMC plugin | OSC over UDP, to any computer |
| [VRChat's OSC trackers](#trackers) | programs that already take VRChat trackers | OSC over UDP, up to 8 trackers |

## Pose stream

Connect to `ws://127.0.0.1:8765/ws/pose?key=...` with the `read` key from `data/api-keys.json`.

```python
import asyncio, json, aiohttp

async def main():
    key = json.load(open('data/api-keys.json'))['read']
    async with aiohttp.ClientSession() as s, s.ws_connect(f'http://127.0.0.1:8765/ws/pose?key={key}') as ws:
        async for m in ws:
            pose = json.loads(m.data)
            print(pose['bones'].get('head'), pose['live'])

asyncio.run(main())
```

| Field | What it is |
|---|---|
| `t` | when the picture was taken, in seconds on this computer's steady clock |
| `bones` | turn of each VRM bone against its parent, as `[x, y, z, w]`. All zero turns are a T-pose |
| `root` | movement of the hips from the start point, in hip heights: multiply by your avatar's hip height |
| `joints` | places in metres, `null` when no camera sees you |
| `expr`, `arkit` | mouth and face strengths, 0 to 1 |
| `look` | eyes: degrees to the avatar's left, degrees up |
| `live` | 0 to 1 for each body part: how sure it is. At 0, play your own animation there |

Up is +Y, the avatar faces +Z, its left is +X. That is a right-handed space, as in Godot, three.js and glTF. For Unity, turn `[x, y, z, w]` into `[x, -y, -z, w]` and flip the sign of x in places.

You get **your real movement**, without idle breathing, the mirror setting or commands from scripts, chat and AI. Add `&of=avatar` to get what the stream avatar shows instead.

A slow program never falls behind: it misses poses in between and always gets the newest. Eight programs can read at once. To send something back, such as a gesture, use the [API](API.md) or `osc_in`.

## VMC

```json
{"outputs": {"vmc": {"on": true, "host": "127.0.0.1", "port": 39539}}}
```

It follows the VMC protocol in Unity's directions: `/VMC/Ext/Bone/Pos` for bones, `/VMC/Ext/Blend/Val` and `/VMC/Ext/Blend/Apply` for the face, `/VMC/Ext/Root/Pos`, `/VMC/Ext/OK` and `/VMC/Ext/T`. This one shows what the stream avatar shows, so turn `mirror` off for a world where you are the avatar.

## Trackers

Set `outputs.vrchat.host` and `port` to your program. It gets `/tracking/trackers/1` to `8` with `/position` and `/rotation`, and the head, as in [VRChat's documentation](https://docs.vrchat.com/docs/osc-trackers).
