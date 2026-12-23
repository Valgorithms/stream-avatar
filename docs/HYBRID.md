# Headset, trackers and cameras together

Real devices lead the body parts they measure. Cameras fill in the rest. Both can join and leave while the app runs, and neither needs a calibration button.

**Tested with pretend devices only so far.** [What to try on a real headset](#what-to-try-first) is below.

## Turn it on

1. Start SteamVR with your headset. A Quest gets there through Virtual Desktop, Steam Link, Meta Link or ALVR.
2. On the control page, tick **Use my headset, controllers and trackers from SteamVR**, or pick **Headset and camera together** under **My room**.
3. Stand in view of the camera and move a little. After a few seconds the page says that both are lined up.

The app never starts SteamVR. It waits for it, and carries on with the camera when SteamVR closes.

## Who leads

For each body part, from first to last:

1. **A device that measures it:** headset, controller, tracked hand, body tracker.
2. **A camera that sees it.**
3. **A device that only guesses it.** A Quest sees your head, hands, elbows and upper body, but works out your legs from those. A camera that sees your legs comes first.
4. **The camera's own guess** for what it can't see.

A device hands its part on when it is switched off, asleep, put down, taken off or out of sight, or when it disagrees with everything else. It gets it back once it works again. Changes take about a third of a second, so the avatar doesn't jump.

Under **Headset and trackers** you see every device, what it is worn on, and what moves each body part. There you can:

- **leave a device out** by taking its tick away
- **say where a tracker is worn**, if the app didn't find out by itself
- **put devices or the camera first** for one body part

Programs and AI tools use `trackers`, `tracker` and `prefer` ([API.md](API.md)). The same choices in `settings.json`:

```json
{"hybrid": {"on": true, "prefer": {"legs": "camera"}, "devices": {"tracker-1a2b": {"part": "hips"}, "tracker-3c4d": {"guess": "yes"}}}}
```

`guess` says whether a device only works its place out. By itself, the app takes leg trackers for a guess when a headset program such as Virtual Desktop makes them. Set it to `no` for real leg trackers that the app mistakes for guesses.

## How it stays lined up

It learns all the time, also from devices that lead nothing at the moment:

- **Turn and place** of the headset's space against the camera's, from every body part that both see
- **How late the camera is**, from the same movement in both
- **Your size**: how tall the camera thinks you are against the headset, and the length of your arms and legs
- **How each tracker sits on you**, from the camera, and from your feet standing on the floor

Corrections move in slowly. A source that is far off from the others is left out of the sums and shown as "disagrees". It takes at least three sources to tell who is wrong.

**Recenter me** has the trackers learn anew how they sit. Stand up straight and look ahead when you press it. Set `tracking.height` to your real height.

## With VRChat

A real tracker already tells VRChat about its body part, so the app sends none for it. The rest goes to VRChat or SteamVR as described in [VRCHAT.md](VRCHAT.md). Trackers that the app adds to SteamVR are placed in the headset's own space, so there is no room matrix to set. The app never reads those back.

Virtual Desktop can send guessed legs to SteamVR too. While it does, the app keeps the camera's legs out of VRChat, since two trackers for one foot would fight. To use the camera's legs, switch off the leg trackers in Virtual Desktop.

## What it can't do

- **The Quest's own camera pictures** are open to apps on the headset only, so they can't be used from the PC.
- **Fingers from controllers** are mostly guessed from the buttons, so a camera that sees your fingers comes first. Tracked hands count as measured.
- **Without a camera**, elbows and the way you face the audience are guesses.

## What to try first

Each of these needs a real headset. `save_report` afterwards shows what the app saw, without serial numbers.

1. **Devices:** do the headset, controllers and hands show up by name, over each program you use?
2. **Guessed legs:** with body tracking on in Virtual Desktop, are the leg trackers marked "only a guess", and the waist and elbows not?
3. **Lined up:** how long does it take, and how many centimetres does it say?
4. **Coming and going:** put a controller down, take the headset off, switch from controllers to hands, and back.
5. **Fingers** with tracked hands.
6. **Reset view** on the headset in the middle of it.
7. **In VRChat:** one tracker for each body part, in the right place.

## Measured

On a pretend person whose real movement is known, with a camera that is 90 ms late, wanders by about 1 cm (5 cm in depth), and takes them for 6% shorter. Middle error in degrees for each bone's turn in the room, over four runs with different noise:

| | Camera only | + headset and controllers | + hip and foot trackers |
|---|---|---|---|
| Head | 6 to 7 | under 1 | under 1 |
| Hands | 9 to 12 | 3 to 4 | 2 to 3 |
| Hips | 2 to 3 | 2 to 3 | 1 |
| Upper arms | 7 to 8 | 7 to 11 | 7 to 10 |
| Thighs | 4 to 5 | 4 | 6 to 8 |
| Feet | 6 to 7 | 6 | 2 to 4 |

Upper arms and thighs don't gain, because nothing measures the elbows and knees there. A real camera errs more than this pretend one (about 8 degrees for limbs, [PERFORMANCE.md](PERFORMANCE.md#poor-cameras)). It costs about 2 ms of processor time for each pose, 60 times a second at most.
