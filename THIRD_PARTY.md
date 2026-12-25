# Other people's work

## In this repository

| Part | From | Licence |
|---|---|---|
| `streamavatar/webroot/sample.vrm` | pixiv Inc., VRM1_Constraint_Twist_Sample | [VRM Public License 1.0](https://vrm.dev/licenses/1.0/), redistribution and changes allowed |
| `streamavatar/webroot/stage.bundle.js` | [three.js](https://github.com/mrdoob/three.js), [three-vrm](https://github.com/pixiv/three-vrm) by pixiv | MIT |
| `streamavatar/plugins/tokens.json` | the word list in [llama-tokenizer-js](https://github.com/belladoreai/llama-tokenizer-js) | MIT |
| `tests/data/*.mp4` | made for this project with a VRoid Hub avatar whose terms allow use, change and redistribution without credit | see those terms |

## Downloaded when first needed, not included here

| Part | From | Licence |
|---|---|---|
| Body, hand and face models | Google MediaPipe | Apache 2.0, by their model cards |
| Speech model, Moonshine tiny (English) | Moonshine AI | MIT |

## Installed by setup

| Package | Version (audited `.venv`) | Licence | Notes |
|---|---|---|---|
| OpenVINO (`openvino`) | `>=2026.0` | Apache 2.0 | Inference runtime |
| PyAV (`av`) with FFmpeg | `19.1.0` (FFmpeg 9.1) | BSD-3-Clause (PyAV); FFmpeg metadata reports `LGPL version 3 or later` (`--enable-version3`) | **Review before binary redistribution:** `av.libs` physically bundles `libx264-165-*.dll` (2.26 MB) and `libx265-*.dll` (22.47 MB) with active encoders (`h264` maps to `libx264`), `--enable-libx264` and `--enable-libx265` appear in build flags while `--enable-gpl` is omitted, and no DLL license notices ship in `av.libs`. See [docs/PACKAGING.md](docs/PACKAGING.md). |
| OpenCV (`opencv-python-headless`) | `>=4.10` | Apache 2.0 | Image processing |
| NumPy (`numpy`) | `>=2.0` | BSD-3-Clause | Arrays and math |
| aiohttp (`aiohttp`) | `3.14.5` | `Apache-2.0 AND MIT` | Local HTTP/WebSocket server |
| python-osc (`python-osc`) | `>=1.9` | Public domain | OSC messaging |
| psutil (`psutil`) | `>=6` | BSD-3-Clause | Process/CPU/memory stats |
| cryptography (`cryptography`) | `>=43` | Apache 2.0 or BSD | Link encryption |
| segno (`segno`) | `>=1.6` | BSD-3-Clause | Phone pairing QR codes |
| SoundCard (`soundcard`) | `>=0.4.4` | BSD-3-Clause | Microphone and loopback audio |
| mss (`mss`) | `>=9` | MIT | Screen capture |
| yt-dlp (`yt-dlp`) | latest | Unlicense | Optional web-page video lookup |
| keyring (`keyring`) | `>=25` | MIT | Credential storage |
| nvidia-ml-py (`nvidia-ml-py`) | latest | BSD-3-Clause | NVIDIA GPU usage metrics |
| ONNX Runtime (`onnxruntime`) | `>=1.20` | MIT | Optional inference backend |
| Python-SpoutGL (`SpoutGL`) | `>=0.1.1` (Windows) | BSD-3-Clause (with Spout2 BSD) | OBS Spout2 texture sharing |
| pyopenvr (`openvr`) | `>=2.5` | BSD-3-Clause (with Valve OpenVR BSD) | SteamVR device reading |

### Key transitive dependencies present in `.venv`

| Package | Version | Licence |
|---|---|---|
| `cffi` | `2.1.1` | MIT-0 |
| `pywin32-ctypes` | `0.2.3` | BSD-3-Clause |
| `aiohappyeyeballs` | `2.7.1` | PSF-2.0 |
| `aiosignal` | `1.4.0` | Apache 2.0 |
| `frozenlist` | `1.8.0` | Apache-2.0 |
| `multidict` | `7.3.0` | Apache-2.0 |
| `propcache` | `0.5.4` | Apache-2.0 |
| `yarl` | `1.25.1` | Apache-2.0 |
| `attrs` | `26.1.0` | MIT |
| `idna` | `3.22` | BSD-3-Clause |
| `openvino-telemetry` | `2026.5.1` | Apache Software License |

Nothing from the VRChat SDK is included. MediaPipe's code is not used; the way its models are fed follows Google's published pipeline.

VRChat, SteamVR, Quest, Elgato, Stream Deck, Twitch, OBS and Spout are names of their owners.
