# Speed, quality and limits

On the first start the app measures your computer and picks `low`, `balanced` or `high`. Everything after that is ordinary [settings](SETTINGS.md).

## Measure it yourself

```
.venv\Scripts\python -m streamavatar bench
```

It times each model on every chip (processor, graphics, NPU), checks that their answers agree, tracks a test video at normal speed on each, and moves the tracking from chip to chip while it runs. A model that fails on a chip is shown with the full error. It takes a few minutes; `--quick` does less. Add `--json file.json` to compare computers.

### A laptop with an NPU

Measured on a Core Ultra 9 275HX with an RTX 5070 Laptop card, plugged in, Windows 11, tracking 24 pictures a second.

| Runs on | Processor, share of one core | Picture to pose |
|---|---|---|
| Processor | 95% | 29 ms |
| **NPU** | **33%** | **18 ms** |
| Intel graphics | 62% | 16 ms, but 3D points were 25 cm off |
| NVIDIA card | 67% | 24 ms, with the hands on the processor |

The two graphics rows are from before a fix. The app now asks for full precision, which put Intel's points right in a separate test, and removes the step that NVIDIA's card had no code for. Neither row has been measured again yet.

### A slow server processor

Measured on a 4-thread Xeon at 2.1 GHz, a slow server processor with no graphics chip or NPU. GitHub's test computers took 51% of a core on Linux (AMD EPYC) and 97% on Windows (Xeon 8370C) for whole tracking.

| Part | One picture |
|---|---|
| Body, full model | 8.3 ms (Google's own runtime: 25.5 ms) |
| Body, light model | 4.4 ms |
| One hand | 7.2 ms |
| Face | 3.9 ms |
| Turning points into bones | 2.3 ms |
| **Whole tracking, 24 pictures a second** | **93% of one core, 30 ms from picture to pose** |
| Somebody sitting still, noisy camera | about an eighth of that |

A newer desktop processor is quicker for each core.

## Which chip does the tracking

With `tracking.device` on `auto`:

1. **An NPU comes first**, because it uses the least power and leaves the rest of the computer free.
2. **A graphics chip takes over when speed needs it.** That is when the NPU can't track all the pictures a second you ask for, or the delay passes your limit, for two seconds, and another chip measured at least a fifth faster. With several cameras, they move one at a time, so the chips share the work.
3. **It goes back** once the NPU has been able to hold the full speed for 30 seconds. If that was too early, the next try waits twice as long, up to 10 minutes.
4. **Without an NPU, the best measured chip is used.** Waiting time and processor time count the same. A graphics card has to be clearly better than the processor, since it also draws the avatar and your game.

Another chip is tried before quality goes down. A graphics card that is nearly full with a game gets no tracking, and gives it back when it fills up. The app can read the load of NVIDIA cards only.

Every chip is checked against the processor's answers before it is used. If its body points are more than 25 mm off, it is skipped. If only one model fails, that one runs on the processor. Results are kept for two weeks, or until a driver changes.

The control page says which chip is used and why, and `status` has it under `chip`. You can name a chip yourself: `NPU`, `CPU`, `GPU`, one of several such as `GPU.1`, or part of its name such as `nvidia`. The app then stays on it, unless it is missing, gives wrong answers or stops working. In those cases it says so and chooses by itself.

## Why it is light

- Each video is decoded once, and only the small cut-outs that the models need are turned into colour pictures.
- The slow person finder runs only when nobody is being followed. A hand out of sight is looked for every fourth picture.
- When nothing moves, the last answer is used again. When only a hand rests, its fingers are.
- The avatar is drawn once for all outputs, and not at all when nobody looks.
- A part that is off is not loaded.

## Limits

Under **Limits** on the control page, or in `limits`. When a limit is passed for 3 seconds, quality goes down one step. After 15 seconds with room to spare it goes back up. A step that turns out to be too much waits twice as long the next time.

| Step | Processor | Graphics card |
|---|---|---|
| 1 | face at half speed | draws at three quarter size |
| 2 | hands at half speed | draws at two thirds speed |
| 3 | tracking at two thirds speed | draws at half size |
| 4 | light body model | draws at 40% speed |
| 5 | tracking at a third of the speed | |
| 6 | drawing at half speed | |

The picture's size for OBS never changes. The control page says what is lowered and why. On battery it starts at step 3, unless `limits.battery` is `ignore`. The graphics limit needs an NVIDIA card. There is no limit on memory: the page shows its use, and it stays about the same while running.

For a game or VRChat beside it, pick the `game_beside` preset. For the least use, let another computer help ([COMPUTERS.md](COMPUTERS.md)).

## Poor cameras

Measured on a made video with known movement, whole body in view. "Off" is the angle between a limb's true and tracked direction.

| Picture | Off, middle | Off, worst tenth | Body found |
|---|---|---|---|
| 640 x 480 | 8.2° | 22° | 100% |
| 320 x 240 | 8.5° | 24° | 100% |
| 160 x 120 | 8.9° | 25° | 100% |
| Out of focus | 9.7° | 26° | 100% |
| Dark and noisy | 11.2° | 28° | 100% |
| 10 pictures a second | 8.6° | 22° | 100% |
| Badly compressed | 9.8° | 27° | 100% |
| Small, dark, noisy and compressed | 13.2° | 35° | 100% |
| Light body model | 7.8° | 27° | 100% |

At a desk, with only the upper body in view, blur, darkness or heavy compression lost the body in 32 to 45% of pictures. Arms straight up are the weakest pose, about 30° off for the upper arm.

On real photos: hands kept their fingers down to about 17 pixels wide when they faced the camera. Faces held down to about 35 pixels when sharp, and were lost in the dark or out of focus at any size tried. Use a microphone for the lips then.

A second camera brought the average error from 10.7° to 8.3° on the same video, and found the 50° between the cameras by itself. With the legs hidden, guessed legs were about 8° off standing, 20° in a squat and 18° marching.

`python tests/poor.py tests/data/front.mp4 tests/data/front.json` makes the first table again.

## Big avatars

An avatar with 255,000 triangles took under 3 ms of processor time a picture for bones, springs and shapes, no more than the sample with 36,000. The rest is the graphics card's work, which has not been measured on a real one.

## What has been tested

| Part | How |
|---|---|
| Windows | the whole test run on GitHub's Windows Server computer, which has no graphics card, camera or sound |
| Files, MJPEG, RTSP, RTMP, UDP; drops and wrong addresses | real connections on one computer |
| OBS with the raw stream and transparency | real OBS 30 on Linux |
| Second computer | separate programs over a real connection on one computer |
| Phone page | a real browser with a pretend camera |
| AI tools | the official MCP client |
| Stream Deck plugin | passes Elgato's own checks; run against a stand-in for its program |
| Twitch | a stand-in that follows Twitch's documentation |
| VRChat, SteamVR and VMC messages | read back and compared with the documentation |
| NPU | whole tracking on one laptop (Core Ultra 9 275HX) |
| Choosing and moving between chips | stand-in chips on one processor |
| Subtitles | real speech model, computer voices: 12% of words wrong |
| Lips from sound | computer voices: about 93% of vowels right |

**Not tested yet:** Windows 10 and 11 on a real desk, Spout2, tracking on graphics cards after the latest fix, moving between real chips, webcams and microphones as devices, hotkeys, real people's voices, VRChat, SteamVR, a headset and trackers (only pretend ones), Twitch itself, a real Stream Deck, Whisper models, and an avatar exported from a VRChat project.
