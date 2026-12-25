---
name: stream-avatar-rigmesh
description: Develop, verify, and package Stream Avatar on top of Rigmesh (multi-workload RM01 workers, ipc.json discovery, rigmesh-audio, loopback control server, PyAV license audit, and private avatar-assets starter packs).
---

# Stream Avatar & Rigmesh Integration Guide

Use this skill when working in `Valgorithms/stream-avatar`, bumping `external/rigmesh`, running license/packaging checks, or updating starter packs in private `Valgorithms/avatar-assets`. Read `AGENTS.md` and `docs/ARCHITECTURE.md` first.

## 1. Toolchain & Repo Hygiene

- **Python interpreter (Windows):** Always invoke `D:\GitHub\stream-avatar\.venv\Scripts\python.exe` — never bare `python` or `python3`.
- **Untracked/private files:** Preserve untracked `bench-*.json` files untouched. Never commit `data/`, `dist/`, `.env`, tokens, or any non-sample `.vrm` avatar (only `streamavatar/webroot/sample.vrm` is allowed in this public repo).
- **Submodule bumps:** Update only the `external/rigmesh` gitlink pointer without initializing unrelated nested `components/*` submodules inside `stream-avatar`.

## 2. Architecture: PHP `rigmesh` Node + Loopback RM01

- Lean into the PHP 8.6 `rigmesh` Node + loopback RM01 IPC architecture. Do **not** re-implement `rigmesh-security`, `rigmesh-transport`, or `rigmesh-placement` in Python inside `stream-avatar`.
- `streamavatar/rigmesh_bridge.py` loads the canonical `RigmeshClient` from `external/rigmesh/sdks/python/rigmesh_sdk` (falling back to `external/rigmesh/python/src/rigmesh_client`). Use `create_rigmesh_client()` for `rigmesh.ipc.v1` (`ipc.json` + `ipc-token`) auto-discovery before falling back to `RIGMESH_IPC_PORT` / `RIGMESH_IPC_TOKEN`.
- Preserve all backwards-compatible `rigmesh_bridge` exports referenced by `tests/test_rigmesh_bridge.py` (`PersistentRm01Client`, `RigmeshHandModel`, `HAND_*`, `encode/decode_hand_*`, `wrap_hand_model`, `create_client`, `create_hand_client`).

## 3. Multi-Workload RM01 & OpenVINO Concurrency

- **Workloads (`streamavatar/rigmesh_worker.py` & `streamavatar worker`):**
  - `streamavatar.pose_landmarks.v1`: `SAP1` / `SAJ1` → `SAR1` pre-refined 3-tensor output (run `_refine` on the worker so heatmaps never cross the network).
  - `streamavatar.face_landmarks.v1`: `SAF1` / `SAJ1` → `SAO2` (`[lm (1,1434), score (1,1,1,1)]`).
  - `streamavatar.hand_landmarks.v1`: `SAH1` / `SAJ1` → `SAO1` (516 B).
  - `rigmesh-jobs.json` conforms strictly to `rigmesh.jobs.manifest.v1` (`strict_params: true`, PCRE `/.../D` regexes, no shell, no token params).
- **OpenVINO `share_outputs=True` safety:** Worker handlers (`PoseWorkloadHandler`, `FaceWorkloadHandler`, `HandWorkloadHandler`) must hold `self._lock` across inference **plus** `_refine` **plus** result encoding so concurrent requests cannot overwrite shared output buffers.
- **No double-wrapping:** In `streamavatar/tracker.py` (`__init__` and `_swap`), when `self.rigmesh` handles a workload (`pose`, `face`, or `hand`), wrap the local model directly with `rigmesh_bridge` and do **not** also wrap that workload in legacy `link.py` `Shared`.

## 4. `rigmesh-audio` & `RigmeshControlServer` Invariants

- **`rigmesh-audio` (`streamavatar/lips.py`):**
  - `audio.input = "rigmesh:<device_id>"`: calls `audio-stream-open`, polls `audio-read` (`codec='s16le'`, `sample_rate_hz=16000`, `channels=1`, `frame_count=320`), best-effort `audio-stream-close` with `stream_id`.
  - `audio.input = "rigmesh:bus:<busId>"`: polls `audio-read` directly (no `audio-stream-open`), matching Rigmesh `Node.php`.
  - Convert `<i2` PCM to mono float32 `/ 32768.0` and feed `self._hear(samples)` so both `Lips.ear` and subtitle `tap` receive audio.
- **Control server (`streamavatar/rigmesh_control.py`):**
  - Opt-in (`rigmesh.control = false`, `rigmesh.control_port = 0`), strictly loopback-only (`127.0.0.1`, `localhost`, `::1`), constant-time token check.
  - Route `avatar.move` / `avatar.preset` through `streamavatar.api.call(..., by='rigmesh')` so `control.on`, halt state, and protected-setting deny-lists (`link`, `rigmesh`, etc.) are always enforced. `avatar.stop` must always succeed even when `control.on` is `false`. Never leak tokens, raw images, or audio in responses or logs.

## 5. Verification Gates & License Audit

- **Tracking changes:** Run `tests/truth.py tests/data/front.mp4 tests/data/front.json` before and after and record both outputs.
- **Settings/API changes:** Run `-m streamavatar docs` (`tests/test_docs.py` enforces doc parity).
- **Affected simulations:** Run `-m streamavatar simulate vrchat_fingers laptop laptop_bad_wifi vrchat_and_laptop` when touching tracking, bridge, or outputs.
- **License audit & Windows staging:**
  - `packaging/audit_licenses.py` exits `1` strictly when PyAV bundles GPL-encumbered DLLs (`libx264-165`, `libx265`) even if `av._core.library_meta.license` claims LGPL. Pass `--allow-gpl-dev` / `packaging/build-windows.ps1 -AllowGplDev` only for local dev staging — never for commercial binary releases until remediated (`docs/PACKAGING.md`).
  - Delete temporary `dist/` outputs after local staging checks (even though `dist/` is gitignored).
- **Known local contention:** `tests/test_tracking.py::test_two_cameras_find_each_other` can hit its 15 s timeout under concurrent local load on multi-GPU systems; rerun standalone or confirm on CI rather than weakening the test.

## 6. Private `Valgorithms/avatar-assets` Starter Packs

- `Valgorithms/avatar-assets` contains large Git LFS Unity/VRChat projects (`learia-avatar/`, `learia-studio-world/`) with Windows long paths. Never run a full clone just to edit `packs/` or `storefront/`.
- Use a shallow blob-filtered sparse checkout instead, and delete the temporary clone once pushed:

```powershell
$env:GIT_LFS_SKIP_SMUDGE = '1'
git clone --depth 1 --no-checkout --filter=blob:none https://github.com/Valgorithms/avatar-assets.git $dest
git -C $dest sparse-checkout init --cone
git -C $dest sparse-checkout set packs storefront
git -C $dest checkout main
```

- Always validate starter packs against Stream Avatar's real parsers before pushing: `streamavatar.moves.Script(text, name)` for `*.txt` scripts, `streamavatar.chat.actions(data)` for `chat-actions.json`, and `streamavatar.moves.parse(cmd)` for Stream Deck command strings (note `Script()` enforces monotonically non-decreasing timestamps, so use `+delta` for relative timing).
