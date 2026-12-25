# Android, streaming presets, Rigmesh audio, and RM01 control

This guide covers optional integrations with a local Rigmesh node (`external/rigmesh`). All of them are off by default, bind loopback only, and keep pictures, audio, and tokens out of logs and status output.

For basic 2-PC tracking offload, see [COMPUTERS.md](COMPUTERS.md).

## Starting Rigmesh with verified CLI flags

`rigmesh serve` exposes an authenticated loopback IPC endpoint and registers local RM01 workers and allowlisted job manifests:

```powershell
php bin\rigmesh --state-dir C:\path\to\rigmesh-state serve `
  --ipc-listen 127.0.0.1:47800 `
  --ipc-token <random-token> `
  --worker streamavatar.pose_landmarks.v1=127.0.0.1:47900:<worker-token> `
  --jobs-config C:\path\to\stream-avatar\rigmesh-jobs.json
```

Notes:

- `--state-dir` sets the directory where Rigmesh writes `ipc.json` and `ipc-token`.
- `--ipc-listen` requires a non-empty `--ipc-token` (or `RIGMESH_IPC_TOKEN`).
- `--worker` attaches a local loopback RM01 worker (see `streamavatar worker` in [COMPUTERS.md](COMPUTERS.md)).
- `--jobs-config` loads allowlisted `rigmesh.jobs.manifest.v1` entries (`streamavatar.worker` and `streamavatar.bench`).

## `rigmesh-android` pairing and worker setup

1. Install and start Rigmesh on your main Windows PC using `scripts/install-windows.ps1` (see [PACKAGING.md](PACKAGING.md)).
2. Pair your Android device through Rigmesh's pairing flow on the same local network.
3. Keep Stream Avatar's tracking worker on the PC or helper node (`python -m streamavatar worker --workloads pose,face,hand --device auto`).
4. Android callers receive the same sanitized status and preset controls through Rigmesh without exposing Stream Avatar's local web port (`8765`) beyond loopback.

## `rigmesh-stream` presets

Rigmesh defines two reusable viewer and stream-host presets (`rigmesh.stream.preset.v1`):

| Preset ID | Filter | Scale | FPS / Bitrate | Audio | Typical use |
|---|---|---|---|---|---|
| `smooth-default` | `linear` | normal | 30 fps / 4,000 kbps (H.264) | off (48 kHz IMA-ADPCM/WASAPI when enabled) | General desktop streaming and monitoring |
| `byond-pixel-crisp` | `nearest` (`pixelated`) | integer scale (32x32 tile hint) | 60 fps / 20,000 kbps (H.264) | on (48 kHz IMA-ADPCM/WASAPI) | Sharp 2D pixel art and BYOND/DreamSeeker captures |

## `rigmesh-audio` PCM input for lip sync and subtitles

You can feed lip sync (and subtitles, via `bus.emit('sound', ...)`) directly from a local Rigmesh audio device or mixer bus over loopback RM01 IPC:

```json
{
  "audio": {
    "input": "rigmesh:<device_id>"
  }
}
```

To read from a Rigmesh mixer bus instead of a raw device:

```json
{
  "audio": {
    "input": "rigmesh:bus:<busId>"
  }
}
```

How it works:

- Stream Avatar discovers Rigmesh using `rigmesh.state_dir`, then `RIGMESH_STATE_DIR`, then `RIGMESH_IPC_PORT` / `RIGMESH_IPC_TOKEN`.
- For regular device IDs, it calls `audio-stream-open` (`direction: "read"`, `codec: "s16le"`, `sample_rate_hz: 16000`, `channels: 1`), polls `audio-read` with `frame_count: 320`, and calls `audio-stream-close` on stop.
- For `bus:<busId>`, it calls `audio-read` directly (matching Rigmesh's `Node.php` bus handling).
- Samples are converted from little-endian signed 16-bit PCM to mono float32 and fed into both `Lips.ear` and subtitles (`tap`).
- If Rigmesh is not running or refuses the device, `sound.state` reports a plain error and retries with backoff.

## Loopback RM01 control endpoint

To let a local Rigmesh node inspect status or trigger safe avatar commands over RM01, turn on `rigmesh.control` in `data/settings.json` (only the person can change `rigmesh`):

```json
{
  "rigmesh": {
    "control": true,
    "control_port": 0
  }
}
```

- `control` defaults to `false`.
- `control_port` defaults to `0` (automatic free port on `127.0.0.1`), or `1024` to `65535`.
- Authentication requires a non-empty token from `RIGMESH_CONTROL_TOKEN` or `RIGMESH_IPC_TOKEN` (otherwise a random in-memory token is generated). The token is never returned in `status()` or `safe_settings()`.
- Only loopback hosts (`127.0.0.1`, `localhost`, `::1`) are accepted.

Supported ops:

| Op | Access rule | Notes |
|---|---|---|
| `avatar.status` | Authenticated | Sanitized status (no raw image/audio bytes, addresses, tokens, or plugin `last` speech) |
| `avatar.diagnose` | Authenticated | Plain diagnostic findings |
| `avatar.chip` | Authenticated | Active tracking chip and timings |
| `avatar.move` | Requires `control.on` and not halted | Runs `do` (`command`, optional `mode`) with `by="rigmesh"` |
| `avatar.preset` | Blocks protected keys (`link`, `control`, `rigmesh`, `chat`, `hotkeys`, `phones`, `subtitles`) | Runs safe presets only; cannot widen access |
| `avatar.stop` | Always allowed (even when `control.on` is `false`) | Halts outside control and clears `rigmesh` moves |

## `rigmesh-discord` and `RigmeshMcpServer`

Rigmesh's stdio MCP server (`php bin/rigmesh --state-dir <dir> mcp`) and `rigmesh-discord` bridge follow a strict fail-closed allowlist. When pairing Stream Avatar with Rigmesh MCP/Discord integrations, expose `avatar-*` / `avatar_*` tools mapped to the loopback control ops above so callers cannot invoke shell commands, read raw media, or bypass `control.on` / `avatar.stop`.
