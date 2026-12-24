# Using a second computer

Three ways to share the work, all over your own network. Install Stream Avatar on both.

On the main computer, tick **Let my other computers join** and note the pairing code. Everything between the computers is encrypted with it.

| On the other computer | What it does |
|---|---|
| `python -m streamavatar help --code XXXX-XXXX-XXXX` | lends its NPU, graphics chip or processor. Small cut-outs of the picture go over, points come back |
| `python -m streamavatar track 0 --code ...` | tracks its own camera and sends only the movement |
| `python -m streamavatar screen --code ...` | receives the finished avatar and offers it there as Spout2 and a raw stream |

`python` here is `.venv\Scripts\python`. For the first one you can double-click `help-main-computer.bat`.

The code is needed the first time only. The helper finds the main computer by itself, and again after a restart. If it doesn't, add `--host 192.168.1.10`. Allow Python in the main computer's firewall for private networks.

### Start by itself

On a laptop that helps every day, double-click `help-at-sign-in.bat`, or run:

```
.venv\Scripts\python -m streamavatar autostart on
.venv\Scripts\python -m streamavatar autostart status
.venv\Scripts\python -m streamavatar autostart off
```

`on` asks for the pairing code if the computers aren't paired yet, starts the helper at once with no window, and lets Windows start it at each sign-in. `status` says whether it runs, since when, on which chip, and whether it reached the main computer. `off` stops it and takes it out again.

- It starts **when you sign in, not before**. Before that, it would need your Windows password or more rights than it should have, and nobody has tried an NPU there. A locked screen is fine.
- It runs as you, needs no administrator, and changes no setting of the network, the firewall or the power plan. It is one entry named `Stream Avatar helper` in the list of startup apps that Task Manager shows. The entry holds no pairing code; that stays in `data/paired.json`.
- It waits as long as it takes for the network, the main computer and the NPU's driver, and starts over after a problem. What it did is in `data/helper.log`.
- Only one runs at a time. `setup.bat` stops it for an update and starts it again. After a plain `git pull`, run `autostart on` once more.
- Windows only for now.

## Which one to pick

- A laptop with an NPU beside a gaming desktop: `help`. If the network slows down or the laptop leaves, the desktop finishes the picture itself. With VRChat on the desktop, follow [VRCHAT_AND_LAPTOP.md](VRCHAT_AND_LAPTOP.md).
- Cameras plugged into both: `track` on the laptop.
- OBS on another computer than the avatar: `screen`. It needs about 18 Mbit a second; change `link.screen_mbps` for weak Wi-Fi.

Extras for `help`: `--device NPU` (by itself it takes the NPU when there is one, see [PERFORMANCE.md](PERFORMANCE.md#which-chip-does-the-tracking)), `--limit 40` to use at most 40% of the time.

A wired network is best. On Wi-Fi, sending pictures over and back can cost more time than it saves; the app measures this and uses a lent chip only while a whole picture there and back fits. `python -m streamavatar bench --helper` on the main computer compares both ways.

## Hand tracking over Rigmesh

If both computers are paired through Rigmesh, you can offload just the hand landmark model (`streamavatar.hand_landmarks.v1`) over encrypted RM01 with automatic local fallback:

1. **On the helper computer**, start the loopback hand worker and pass its printed port and token to `rigmesh serve`:

   ```
   .venv\Scripts\python -m streamavatar hand-worker --device NPU
   php bin/rigmesh serve --worker streamavatar.hand_landmarks.v1=127.0.0.1:<port>:<token>
   ```

2. **On the main computer**, start `rigmesh serve` with a local loopback IPC port, then launch Stream Avatar with those environment variables:

   ```
   php bin/rigmesh serve --ipc-listen 127.0.0.1:<ipc-port> --ipc-token <ipc-token>
   RIGMESH_IPC_PORT=<ipc-port>
   RIGMESH_IPC_TOKEN=<ipc-token>
   RIGMESH_HAND_JPEG=90
   ```

`RIGMESH_HAND_JPEG` is optional. Leaving it unset sends lossless `SAH1` RGB crops (~150 KB each); setting `90` sends `SAJ1` JPEG crops (~5 KB each) to save LAN bandwidth. If the helper disconnects or times out, tracking falls back to this computer at once.
