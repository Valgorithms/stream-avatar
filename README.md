# Stream Avatar

Stream as your own avatar, moved by any video, without opening VRChat.

It takes a webcam, a phone, a network camera, a file or a stream, works out how you move, and shows your avatar in OBS with a transparent background. The same tracking can also drive VRChat, SteamVR and other avatar programs.

**State: early version (0.1).** It works from video to a real OBS in tests on Linux. The automatic tests also pass on a bare Windows server. Tracking has run on one Windows laptop's NPU and on Intel and NVIDIA graphics. The whole app has not been used on a real Windows desktop, in VRChat or with a headset yet. [What is tested and what is not](docs/PERFORMANCE.md#what-has-been-tested).

## What it does

- **Your avatar in OBS**: through Spout2, or a raw stream that needs no plugin. Each frame is drawn once, whatever the number of outputs.
- **Any video in**: webcams, phones through their browser, RTSP and RTMP cameras, HTTP streams, files, your screen, web page links.
- **One poor camera is enough**: 160 x 120 still tracks a body. Extra cameras join by themselves, with no calibration board.
- **Body, hands, face and lips**, with guessing for legs that are out of view and a dead zone against shaking.
- **Lips from sound**: a microphone, the computer's own sound, or any audio stream.
- **Out to VRChat and SteamVR**: full body trackers for a headset, walking and face for desktop.
- **Moves on command**: poses, scripts, recordings, hotkeys, a Stream Deck plugin, Twitch chat, and an AI through MCP.
- **Subtitles**: what you say as text in OBS, as closed captions, or in Twitch chat, read on your own computer.
- **Light**: runs on an NPU when there is one, on a graphics chip when speed needs it, or on the CPU, picks its own quality, and can lend work to another computer.

## First try on Windows

**New to this? Follow [Start here](docs/START_HERE.md)**, one step at a time from nothing installed to your avatar in OBS. The same guide opens from **Guide** on the control page. In short:

You need Windows 10 or 11, Python 3.11 to 3.14 from python.org, and Edge or Chrome.

1. Download this repository and unpack it, or clone it.
2. Double-click `setup.bat`. It installs what is needed and measures your computer.
3. Double-click `start.bat`. The control page opens in your browser, with a sample avatar.
4. Under **Video sources**, type `0` for your first webcam and press **Add**. The avatar moves with you.
5. In OBS, add a **Spout2 Capture** source (from the free [Spout2 plugin](https://github.com/Off-World-Live/obs-spout2-plugin)) and pick **Stream Avatar**.

No plugin? Add a **Media Source** instead, untick **Local File**, and set Input to `tcp://127.0.0.1:9550` and Input Format to `nut`.

Then load your own avatar: [how to get it out of your VRChat project](docs/AVATAR.md).

## Guides

| I want to | Read |
|---|---|
| go from nothing to my avatar in OBS, step by step | [START_HERE.md](docs/START_HERE.md) |
| use my VRChat avatar | [AVATAR.md](docs/AVATAR.md) |
| show it in OBS | [OBS.md](docs/OBS.md) |
| use other cameras, phones or streams | [CAMERAS.md](docs/CAMERAS.md) |
| play in VRChat, with a Quest, on desktop or through SteamVR | [VRCHAT.md](docs/VRCHAT.md) |
| set up lip sync | [LIPS.md](docs/LIPS.md) |
| script poses, use a Stream Deck or hotkeys | [MOVES.md](docs/MOVES.md) |
| let Twitch chat trigger moves | [CHAT.md](docs/CHAT.md) |
| show subtitles | [SUBTITLES.md](docs/SUBTITLES.md) |
| combine a headset or trackers with a camera | [HYBRID.md](docs/HYBRID.md) |
| try everything with no camera, headset or VRChat | [SIMULATION.md](docs/SIMULATION.md) |
| use a second computer | [COMPUTERS.md](docs/COMPUTERS.md) |
| run VRChat here and track on a laptop's NPU | [VRCHAT_AND_LAPTOP.md](docs/VRCHAT_AND_LAPTOP.md) |
| read the pose in a world or game of your own | [WORLD.md](docs/WORLD.md) |
| let an AI move or look after it | [AI.md](docs/AI.md), [API.md](docs/API.md) |
| make it lighter or sharper | [PERFORMANCE.md](docs/PERFORMANCE.md) |
| look up a setting | [SETTINGS.md](docs/SETTINGS.md) |
| fix a problem | [TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) |
| change the code | [ARCHITECTURE.md](docs/ARCHITECTURE.md), [AGENTS.md](AGENTS.md) |
| see what comes next | [DESIGN.md](docs/DESIGN.md) |

## Privacy

Video and sound stay on your own devices. The app listens on this computer only, until you turn on phones or other computers, which need a code, or add a `listen:` input, which doesn't. It sends nothing anywhere by itself, apart from fetching the tracking and speech models once and, if you turn chat on, talking to Twitch.

## Licence

MIT, see [LICENSE](LICENSE). Other people's parts keep their own licences, listed in [THIRD_PARTY.md](THIRD_PARTY.md). Not connected with VRChat, Valve, Meta, Elgato, Twitch or OBS.
