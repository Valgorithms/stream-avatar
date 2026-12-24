# VRChat and SteamVR

You don't need any of this to stream. It is for using the same tracking inside VRChat.

Not yet tried in VRChat itself: the messages are checked against VRChat's documentation, so expect to adjust things.

## With a Quest 3

VRChat accepts body trackers over the network, on the headset alone or through a PC.

1. In VRChat, turn on OSC: Action Menu, Options, OSC, Enabled.
2. Find the headset's address: Settings, Wi-Fi, your network.
3. Set the output. Use the headset's address when VRChat runs on the headset, or `127.0.0.1` when it runs on the PC through Link or Virtual Desktop:

   ```json
   {"outputs": {"vrchat": {"on": true, "host": "192.168.1.50", "port": 9000}}}
   ```
4. Set `tracking.height` to your height in metres.
5. In VRChat, stand in a T-pose and choose **Calibrate FBT**.

Hips, chest, feet and knees come from the camera. Hands stay with the headset. If you keep turning away from your body, press **Recenter me**, or set `align` to `once`.

To let the headset and the camera work as one body, see [HYBRID.md](HYBRID.md).

## On desktop

VRChat's desktop mode has no full body tracking for anybody, whatever program sends it. What works is walking and faces:

```json
{"outputs": {"vrchat": {"on": true, "walk": true, "face": true}}}
```

- March on the spot to walk, lean to step sideways, turn your body to turn, hop to jump.
- Faces work on avatars set up for VRChat's own face tracking.

## Finger curls over OSC

Off by default. On avatars set up for Stream Avatar finger parameters, turn it on with:

```json
{"outputs": {"vrchat": {"on": true, "fingers": true}}}
```

It sends only for hands that are tracked and not covered by a real controller:

| Parameter | Type | Meaning |
|---|---|---|
| `/avatar/parameters/SA/Fingers/Enabled` | Bool | `true` while finger tracking is active, `false` when stopped |
| `/avatar/parameters/SA/F/{L\|R}/{Thumb\|Index\|Middle\|Ring\|Little}` | Float | Continuous curl, `0.0` open to `1.0` fist (local) |
| `/avatar/parameters/SA/F/{L\|R}/{Thumb\|Index\|Middle\|Ring\|Little}/{1\|2\|4}` | Bool | 3-bit quantized sync, `q = round(curl * 7)` with weights `1/7`, `2/7`, `4/7` |

## SteamVR with a headset

1. Install [Virtual Motion Tracker](https://github.com/gpsnmeajp/VirtualMotionTracker) (VMT), a free driver.
2. Turn on `outputs.steamvr`. Trackers for the hips, feet, chest, knees and elbows appear.
3. With [hybrid mode](HYBRID.md) on, they line up with your headset by themselves. Without it, line them up: in VMT Manager, set the room matrix, or use OpenVR Space Calibrator.

To send full 31-bone OpenVR hand skeletons (`/VMT/Skeleton/Unity`) instead of 5 scalar curls, set `outputs.steamvr.skeleton` to `"bones"`. To keep your real controllers in charge of hand pose and buttons while feeding camera fingers only, set `outputs.steamvr.hands` to `"fingers"`:

```json
{"outputs": {"steamvr": {"on": true, "hands": "fingers", "skeleton": "bones"}}}
```

## SteamVR without a headset (experimental)

This shows VRChat a pretend headset and two controllers moved by your camera, so VR mode runs on a flat screen, with fingers. MocapForAll's own manual warns that this way may not work, and it is untested here.

1. Install VMT and start SteamVR once. Close it.
2. Run `.venv\Scripts\python -m streamavatar steamvr on`. It keeps a copy of SteamVR's settings first.
3. Set `outputs.steamvr` to `{"on": true, "headless": true}`, start Stream Avatar, then SteamVR.
4. To go back: `.venv\Scripts\python -m streamavatar steamvr off`.

## Hands from gloves or other programs

Turn on `osc_in` and send to port 39600. Values are 0 to 1:

| Address | Values |
|---|---|
| `/avatar/hand/left/curl` | thumb, index, middle, ring, little |
| `/avatar/hand/left/turn` | a quaternion x y z w, the hand against the forearm |
| `/avatar/face/<name>` | a face strength, such as `aa` or `jawOpen` |
| `/avatar/control/<name>` | `move_x`, `move_y`, `turn`, `jump`, `menu` |

VMC messages for hands and faces work too, so Leap Motion bridges and phone face trackers can send here.

## What stays out

Poses, scripts, chat and AI commands move your stream avatar only. VRChat's terms bar robots and automated play, so sending commands into VRChat is off until you set `control.into_vrchat` yourself. With it on, `param Tail 1` also sets avatar parameters.
