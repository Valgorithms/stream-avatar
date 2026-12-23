# Speed, quality and limits

On the first start the app measures your computer and picks `low`, `balanced` or `high`. Everything after that is ordinary [settings](SETTINGS.md).

## Measure it yourself

```
.venv\Scripts\python -m streamavatar bench
```

It times each model on every chip (processor, graphics, NPU), checks that their answers agree, and tracks a test video at normal speed. Add `--json file.json` to compare computers.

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

A newer desktop processor is several times quicker for each core. Nobody has measured one yet, nor an NPU or a graphics card.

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
| Subtitles | real speech model, computer voices: 12% of words wrong |
| Lips from sound | computer voices: about 93% of vowels right |

**Not tested yet:** Windows 10 and 11 on a real desk, Spout2, NPUs, graphics cards, webcams and microphones as devices, hotkeys, real people's voices, VRChat, SteamVR, a headset, Twitch itself, a real Stream Deck, Whisper models, and an avatar exported from a VRChat project.
