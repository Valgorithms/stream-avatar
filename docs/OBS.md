# OBS

For the first time, follow [Start here](START_HERE.md). This page has the details.

## Spout2 (best)

Spout2 passes the picture between programs on the graphics card, with transparency. It needs Windows, and Stream Avatar and OBS must run on the same graphics card.

1. Install the free [Spout2 source plugin for OBS](https://github.com/Off-World-Live/obs-spout2-plugin).
2. Start Stream Avatar.
3. In OBS, add **Spout2 Capture** and pick **Stream Avatar**.
4. Set **Composite mode** to **Default**. If the edges look dark, try **Premultiplied Alpha**. **Opaque** gives a black box.

On a laptop with two graphics chips, set both programs to the fast one in Windows: Settings, System, Display, Graphics.

## Raw stream (no plugin)

Uncompressed video with transparency, over this computer's own network.

1. Add a **Media Source**.
2. Untick **Local File**.
3. Input: `tcp://127.0.0.1:9550`. Input Format: `nut`.
4. Tick **Restart playback when source becomes active** and set the reconnect delay to 2 seconds.

It carries about 220 MB a second at 1280 x 720 and 60 frames, so Spout2 is lighter. Any program that uses FFmpeg can read it: `ffplay -f nut tcp://127.0.0.1:9550`.

## No window

`start.bat --headless`, or the `window` setting, runs without a window. The avatar is then drawn only while an output wants it.

## Settings that matter here

`width`, `height`, `fps`, `framing` (`full`, `half`, `face`), `zoom`, `raise`, `yaw`, and `background` (empty is transparent, `#00ff00` is green). See [SETTINGS.md](SETTINGS.md).

## Another avatar program

Warudo, VSeeFace, VNyan and others read the VMC protocol. Turn it on and point it at their port, and turn our own drawing off:

```
start.bat 0 --avatar off --set "{\"outputs\":{\"vmc\":{\"on\":true,\"port\":39539}}}"
```
