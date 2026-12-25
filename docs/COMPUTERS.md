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

## Offloading tracking over Rigmesh

If both computers are paired through Rigmesh, you can offload pose (`streamavatar.pose_landmarks.v1`), face (`streamavatar.face_landmarks.v1`), and hand (`streamavatar.hand_landmarks.v1`) landmark models over encrypted RM01 with automatic local fallback. This supersedes the legacy `link.py` (`SAV1`) model-sharing path for Rigmesh setups; `link.py` stays available for direct pairing without Rigmesh.

1. **On the helper computer**, start the loopback multi-workload worker (or legacy `hand-worker` for hands only) and register it with `rigmesh serve`:

   ```
   .venv\Scripts\python -m streamavatar worker --workloads pose,face,hand --device auto --pose-size full
   ```

   For Rigmesh job runners, `rigmesh-jobs.json` at the repo root declares allowlisted `streamavatar.worker` and `streamavatar.bench` entries conforming to `rigmesh.jobs.manifest.v1` (no shell, strict parameters).

   Pose landmarks run heatmap refinement (`_refine`) on the helper before sending compact 1,256-byte `SAR1` payloads back, so heatmaps never cross the network. Face landmarks return 5,744-byte `SAO2` payloads, and hand landmarks return 516-byte `SAO1` payloads.

2. **On the main computer**, enable the `rigmesh` setting (in `data/settings.json` — only the person can change it, not outside programs). Stream Avatar discovers `rigmesh.ipc.v1` automatically from `rigmesh.state_dir`, then `RIGMESH_STATE_DIR`, then `RIGMESH_IPC_PORT` / `RIGMESH_IPC_TOKEN`:

   ```json
   {
     "rigmesh": {
       "on": true,
       "state_dir": "",
       "workloads": "all",
       "jpeg_quality": 90,
       "timeout_ms": 250
     }
   }
   ```

   - `jpeg_quality: 90` sends compact `SAJ1` JPEG crops; `0` sends lossless raw crops (`SAP1`/`SAF1`/`SAH1`).
   - `timeout_ms` sets both the IPC socket timeout and the per-frame latency budget. When the remote node errors or times out, tracking falls back to this computer on that frame and enters a short cooldown before probing again. When a reply succeeds after exceeding `timeout_ms`, that frame uses the reply and starts the same cooldown so subsequent frames fall back locally.
   - When Rigmesh is active for a workload, that workload is not also wrapped by legacy `link.py` sharing (no double-wrapping).
   - Environment-variable-only setups (`RIGMESH_IPC_PORT`, `RIGMESH_IPC_TOKEN`, `RIGMESH_HAND_JPEG`, `RIGMESH_WORKLOADS`) continue to work when `rigmesh.on` is left off.

For Android pairing, stream presets (`smooth-default`, `byond-pixel-crisp`), `rigmesh-audio`, and the loopback RM01 control endpoint, see [ANDROID_AND_STREAM.md](ANDROID_AND_STREAM.md).
