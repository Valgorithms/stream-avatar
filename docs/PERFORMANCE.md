# Speed, quality and limits

On the first start the app measures your computer and picks `low`, `balanced` or `high`. Everything after that is ordinary [settings](SETTINGS.md).

## Measure it yourself

```
.venv\Scripts\python -m streamavatar bench
```

It times each model on every chip (processor, graphics, NPU), checks that their answers agree, tracks a test video at normal speed on each, and moves the tracking from chip to chip while it runs. A model that fails on a chip is shown with the full error. It takes a few minutes; `--quick` does less. Add `--json file.json` to compare computers.

### A laptop with an NPU

Core Ultra 9 275HX with an RTX 5070 Laptop card, plugged in, Windows 11, tracking 24 pictures a second.

| Runs on | Processor, share of one core | Picture to pose | Body points from the processor's: typical, usual worst |
|---|---|---|---|
| Processor | 85% | 30 ms | |
| **NPU** | **18%** | **18 ms** | 2 mm, 7 mm |
| Intel graphics | 62% | 18 ms | 0 mm, 0 mm |
| NVIDIA card | 54% | 18 ms | 0 mm, 0 mm |

The app picked the NPU by itself. Moving the tracking from chip to chip while it ran worked each time, and the longest wait for a pose was 81 ms.

### Two computers

The desktop below plays the test video, the laptop above lends its NPU. Desktop on a cable, laptop on Wi-Fi, VRChat closed, 24 pictures a second. One short run each, so take them as rough.

| | Done on the laptop | A whole picture there and back (24 ms allowed) | Picture to pose | Desktop's processor, share of one core | Its graphics card |
|---|---|---|---|---|---|
| **Laptop on 6 GHz** | **99%** | 20 ms | 24 ms | 22% | 3% |
| Laptop on 5 GHz | 0%, turned down | 33 ms | 12 ms | 40% | |
| Desktop alone | | | 11 ms | 42% | 14% |

So a lent NPU takes work off the desktop, and costs about 13 ms of delay. A desktop with a large, idle graphics card is quicker alone. Lend the NPU when a game needs that card.

- On 6 GHz, one answer spent 3.6 ms on the network, and one in twenty more than 4.8 ms. On 5 GHz the network usually took 8.8 ms.
- `link.priority` made no clear difference on this network. Windows accepted the mark on both computers.
- These numbers are from before the face and hands went along with the body in one trip. On a pretend network with the same delays, that saves about 4 ms a picture on 6 GHz, and 5 GHz becomes just quick enough: 98% on the lent chip, with the hands taking turns. This was a simulation. On real 5 GHz it is still to be measured.
- An earlier version was turned down on 6 GHz too, at 30 ms. It tried the laptop with pictures nine times as large as real ones.

### A desktop with a large graphics card

Core i9-13900KF with an RTX 3080 Ti, Windows 11, busy with other work, tracking 24 pictures a second.

| Runs on | Processor, share of one core | Picture to pose | Body points, from the processor's |
|---|---|---|---|
| Processor | 50% | 16 ms | |
| **NVIDIA card** | **46%** | **12 ms**, slowest 5% 23 ms | 0.1 mm |

The app picked the card by itself, and moving the tracking between both worked while it ran.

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

Every chip is checked before it is used. It gets ten real pictures of a person, and its answers are compared with the processor's. An NPU calculates with shorter numbers, so its points land up to about a centimetre elsewhere, which doesn't show on the avatar. A chip is skipped when the typical body point is more than 10 mm off, or when the usual picture's worst point is more than 25 mm off. One odd picture doesn't count. A chip that doesn't see the person in more than a quarter of the pictures is skipped too. If only the hands or the face are wrong, the processor does those. Results are kept for two weeks, until a driver changes, or until a new version of the app checks in another way.

The control page says which chip is used and why, and `status` has it under `chip`. You can name a chip yourself: `NPU`, `CPU`, `GPU`, one of several such as `GPU.1`, or part of its name such as `nvidia`. The app then stays on it. If the check finds its answers wrong, the app still uses it, because you asked for it, and warns you on the control page. If the chip is missing, can't run the models or stops working, the app says so and chooses by itself.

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
| NPU, Intel and NVIDIA graphics | whole tracking on one laptop, and NVIDIA on one desktop as well |
| Choosing and moving between chips | stand-in chips on one processor; one laptop with an NPU and two graphics chips; one desktop with an NVIDIA card |
| Subtitles | real speech model, computer voices: 12% of words wrong |
| Lips from sound | computer voices: about 93% of vowels right |

**Not tested on the real thing yet:** one list, in [SIMULATION.md](SIMULATION.md#only-simulated-so-far).
