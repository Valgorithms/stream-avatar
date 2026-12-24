# Try everything without hardware

The app can run on a pretend person. A pretend webcam films them, a pretend SteamVR tracks them, a pretend laptop lends its chip over a made-up network, and pretend copies of VRChat, SteamVR and OBS receive the result. Everything in between is the real app. Since the true movement is known, the result can be measured.

**This doesn't replace real devices.** [What only simulation has checked](#only-simulated-so-far) is listed below.

## Start one

- **Control page:** open **Try it without hardware**, pick a situation and press Start.
- **Command line:** `python -m streamavatar simulate quest`. Add `--list` to see all scenes, `--open` to watch, `--seconds 0` to keep it going, `--camera '{"light": 0.2}'` for a worse camera. With no scene named, all of them run, one after the other, in about eleven minutes.
- **Programs and AI tools:** `scenes`, `simulate`, `simulate_event`, `simulation` and `simulate_stop` in [API.md](API.md), also as MCP tools ([AI.md](AI.md)).

Your sources, outputs and settings come back when it ends. Changes you make in between are forgotten. Nothing goes to a real VRChat or SteamVR. If OBS is receiving your avatar, viewers see the pretend person, so an AI tool is refused until it asks you.

## What is pretended

| Part | What it can do |
|---|---|
| Person | the bundled test films, 12 seconds forwards and backwards, with the true place of every joint |
| Webcam | dim light, grain, blur, focus hunting, smear, small or badly compressed pictures, lost pictures, freezes, delay, unplugging, and hidden legs, arms or head |
| SteamVR | headset, controllers, tracked hands, Vive trackers, and legs that a headset program made up. They shake, drift, slip, run low, fall asleep, get lost, are put down, leave and join. SteamVR itself can close and come back |
| Laptop | the real helper program behind a made-up cable or Wi-Fi that can turn bad, break, or freeze |
| VRChat | takes trackers, face and walking as VRChat's OSC guide describes, and says what lands where, what arrives twice, and what stops |
| SteamVR trackers | what the app sends to Virtual Motion Tracker turns up in the pretend SteamVR, so the app must recognise it as its own |
| OBS | opens the raw stream. On Windows it also receives Spout2 with the real library, if there is a graphics driver. GitHub's Windows computers use a software one |

The app reads the pretend SteamVR with the same code and the same data structures as the real one.

To let something happen while it runs: `simulate_event` with `put_down` and `leftHand`, or `laptop` and `sleep`. `scenes` lists it all.

## How to read a result

- **degrees off:** the middle error of each body part against the true movement, with the delay taken out
- **delay:** from the true movement to the finished pose. The pretend webcam itself is 60 ms late
- **jumps:** turns of 14 degrees or more from one picture to the next that the person didn't make. A few are normal with one camera
- **headset space:** how far the hips land from their true place in the headset's own space
- **phases:** the same numbers for each stretch between two events
- **checks:** the limits of the scene, and whether they were kept. Changed scenes have none

## Results

| Scene | Head | Body | Arms | Legs | Jumps | Biggest | Delay |
|---|---|---|---|---|---|---|---|
| `webcam` | 10° | 4° | 9° | 8° | 4 | 20° | 180 ms |
| `two_webcams` | 10° | 4° | 7° | 7° | 3 | 22° | 160 ms |
| `desk` | 13° | 5° | 10° | 11° | 1 | 16° | 220 ms |
| `dark_room` | 20° | 6° | 9° | 9° | 3 | 34° | 220 ms |
| `blurry` | 24° | 8° | 10° | 10° | 9 | 24° | 180 ms |
| `stutter` | 9° | 4° | 10° | 8° | 8 | 30° | 220 ms |
| `unplugged` | 10° | 4° | 11° | 7° | 4 | 28° | 160 ms |
| `quest` | 2° | 5° | 8° | 8° | 1 | 16° | 20 ms |
| `trackers` | 1° | 6° | 8° | 6° | 0 | 11° | 20 ms |
| `come_and_go` | 2° | 5° | 10° | 8° | 6 | 25° | 80 ms |
| `bad_tracker` | 0° | 14° | 11° | 9° | 1 | 16° | 20 ms |
| `steamvr_restarts` | 2° | 5° | 8° | 8° | 3 | 32° | 20 ms |
| `no_camera` | 2° | 4° | 8° | 5° | 0 | 5° | 20 ms |
| `steamvr_trackers` | 2° | 5° | 8° | 8° | 1 | 18° | 20 ms |
| `vrchat` | 9° | 5° | 9° | 8° | 3 | 16° | 160 ms |
| `vrchat_desktop` | 9° | 5° | 9° | 8° | 1 | 15° | 160 ms |
| `laptop` | 9° | 5° | 11° | 8° | 10 | 36° | 180 ms |
| `laptop_bad_wifi` | 9° | 5° | 11° | 8° | 7 | 32° | 200 ms |
| `vrchat_and_laptop` | 10° | 4° | 10° | 8° | 12 | 30° | 180 ms |
| `everything` | 4° | 5° | 11° | 10° | 2 | 18° | 40 ms |
| `obs` | 9° | 4° | 8° | 8° | 4 | 20° | 180 ms |

The middle error in where each part points, with the delay taken out. In `bad_tracker` the hips' tracker wanders off by half a metre, so the body follows it for a while until it is left out. In `trackers`, everything sent to VRChat landed within 7 cm of the true joint, and in `vrchat`, with only a webcam, within 12 cm. Nothing arrived twice. In `vrchat_and_laptop`, VRChat never waited longer than about 130 ms, not even when the laptop fell asleep in the middle of a picture.

Measured on a 4-thread server processor at 2.1 GHz, three scenes at a time. GitHub plays every scene on Windows and Linux after each change.

## What it found

These faults showed up in simulation and are fixed:

- With a headset and controllers, elbows were up to 27 degrees off, because the app went by average arm lengths. It now learns the length of each arm and where the shoulder is. They are about 8 degrees off now, and legs with real foot trackers gain the same way.
- A camera that corrected itself could snap an arm or the chest by 90 degrees or more from one picture to the next. Such corrections are now eased in over about a third of a second.
- After a changed output setting, Spout2 could come back as "Stream Avatar_1", and OBS stayed empty. The sender now goes on, and a name is free before it is used again.
- An arm that left the picture fell to its resting pose at once. It now eases there.
- When a busy computer delivered a picture late just after a camera's correction, the easing was skipped and an arm jumped up to 70 degrees. It now goes on easing.
- On a slow computer the easing moved on only with each camera picture, in steps of up to 64 degrees. It now moves with the avatar.
- A headset that was taken off kept turning the head for up to three seconds. The camera now notices within half a second.
- When something hid an arm, the camera went on guessing it, and a tracked hand got an elbow up to 100 degrees off. The camera's word on an elbow now counts only while it puts the hand where the controller is.

## Only simulated so far

None of this has run on the real thing. When real devices are there, start here.

**Headset and trackers**

1. Do the headset, controllers and hands show up by name over Virtual Desktop, Steam Link and Meta Link?
2. With body tracking on in Virtual Desktop, are leg trackers marked "only a guess", and waist and elbows not?
3. How long does lining up take with a real webcam, and how many centimetres does it say?
4. Does the app notice a controller that is put down, a headset that is taken off, and the change from controllers to hands?
5. Do tracked fingers reach a program that runs in the background?
6. What happens when you reset the view in the headset?
7. Do real trackers, their battery levels and their sleep behave as pretended?

**VRChat and SteamVR**

1. One tracker for each body part, in the right place, after VRChat's own calibration.
2. Walking and face movement on desktop.
3. Virtual Motion Tracker's trackers beside a real headset, and SteamVR with no headset.

**Cameras, sound and OBS**

1. A real webcam and microphone, and real people in place of a drawn one. Pretend pictures are cleaner, and the person in them has the build of a cartoon.
2. Spout2 into OBS on a PC with a graphics card. The real Spout2 library has sent and received the right picture on GitHub's Windows computers, with a software graphics driver and without OBS.
3. A phone's camera over real Wi-Fi.

**Two computers**

1. The laptop's NPU with VRChat running on the main PC, and with both on a cable. Without VRChat, over Wi-Fi, it has run on two real computers: [the numbers](PERFORMANCE.md#two-computers).
2. Lending over 5 GHz Wi-Fi with body, face and hands in one trip, and hands that take turns. The pretend networks `wifi_6ghz` and `wifi_5ghz` have the delays that two real computers measured.
3. Whether `link.priority` helps when something else fills the same Wi-Fi.
4. The helper that starts by itself, after a real restart of a laptop with an NPU. On GitHub's Windows it was entered, started the way Windows starts it, joined, and was taken out again.
5. An NPU that is too slow, so that a graphics chip has to take over.

**Everything else:** daily use on a Windows desk, hotkeys, a real Twitch channel, a real Stream Deck, the Whisper speech models and an avatar exported from a VRChat project.

`save_report` writes down what the app saw, with no serial numbers, addresses or pictures.
