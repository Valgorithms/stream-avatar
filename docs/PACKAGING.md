# Packaging and license audit

Stream Avatar is distributed as source code under the MIT License (`LICENSE`). When you install from source with `setup.bat`, pip downloads third-party wheels onto your computer without us redistributing those binaries.

Before redistributing a commercial Windows binary bundle that includes wheels or DLLs, run the license audit and review the findings below.

## Audited PyAV / FFmpeg findings

From a read-only audit of the Windows virtual environment (`av==19.1.0`, FFmpeg 9.1):

| Item | Observed value |
|---|---|
| `av._core.library_meta` license string | `LGPL version 3 or later` (all `libav*` libraries) |
| Notable build flags | `--enable-version3`, `--enable-libx264`, `--enable-libx265`, `--enable-mediafoundation`, `--enable-nvenc`, `--enable-nvdec`, `--enable-amf`, `--enable-libvpl` |
| `--enable-gpl` flag | Omitted in `library_meta.configuration` despite bundling x264/x265 |
| Bundled `av.libs` DLLs | `libx264-165-c7e23393c28c2687d94852ea95e77377.dll` (2.26 MB) and `libx265-b6ce589a9447a92f155b07deef386dbb.dll` (22.47 MB) |
| Active encoders in PyAV | `libx264` and `libx265` are active; default `h264` encoder resolves to `libx264` |
| License/notice files in `av.libs` | None found |

Because `libx264` and `libx265` are physically present and active as encoders, shipping the stock `av==19.1.0` wheel inside a closed commercial binary bundle raises GPL copyleft risk even though `library_meta.license` reports LGPLv3+.

## Other audited package findings

- `aiohttp==3.14.5` metadata reports `Apache-2.0 AND MIT` (updated in [THIRD_PARTY.md](../THIRD_PARTY.md)).
- Key transitive packages audited in `.venv` (`cffi`, `pywin32-ctypes`, `aiohappyeyeballs`, `aiosignal`, `frozenlist`, `multidict`, `propcache`, `yarl`, `attrs`, `idna`, `openvino-telemetry`) are listed in [THIRD_PARTY.md](../THIRD_PARTY.md).

## LGPL remediation options before commercial binary redistribution

1. **Custom LGPL-only PyAV / FFmpeg build (recommended for standalone installers):** compile FFmpeg with `--enable-shared` and without `--enable-gpl`, `--enable-nonfree`, `libx264`, `libx265`, `libxvid`, or `libfdk_aac`. Bundle full license texts, corresponding source offer, and relinking instructions.
2. **Omit `libx264`/`libx265` and use platform encoders or user FFmpeg:** ship without GPL codec DLLs and rely on MediaFoundation, NVENC, QSV, AMF, or an FFmpeg binary installed separately by the user.
3. **Keep MIT source distribution free of bundled binaries:** ship source code plus `setup.bat` and `requirements.txt` so each user installs upstream wheels on their own machine.

Note that `--enable-version3` makes the audited FFmpeg build LGPLv3+ (not LGPLv2.1+). Any redistributed binary bundle must satisfy the LGPLv3 notice and relinking requirements in addition to removing GPL-encumbered codec DLLs.

## Running the audit

```powershell
.venv\Scripts\python.exe packaging\audit_licenses.py
.venv\Scripts\python.exe packaging\audit_licenses.py --allow-gpl-dev --json dist\license-audit.json
```

`packaging/audit_licenses.py` checks:

- `av._core.library_meta` build flags and reported licenses
- `av.libs` DLL names against `libx264*`, `libx265*`, `libxvid*`, and `libfdk*`
- active PyAV encoder availability for `libx264`, `libx265`, `libxvid`, `libfdk_aac`, and default `h264` mapping
- presence of `LICENSE`, `THIRD_PARTY.md`, and `streamavatar/webroot/sample.vrm`
- presence of notice/license text files in `av.libs`
- installed package license metadata via `importlib.metadata`

It exits non-zero when GPL/nonfree issues or missing required repository files are found. `--allow-gpl-dev` only waives GPL/nonfree findings for local development staging and still prints every warning.

## Building a Windows staging folder

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build-windows.ps1 -AllowGplDev
```

Pass `-BuildWeb` to rebuild `streamavatar/webroot/stage.bundle.js` from `web/` before staging (it also builds automatically when the bundle is missing). Pass `-Python <path>` to select a specific interpreter instead of `.venv\Scripts\python.exe`.

The script:

1. Runs `packaging/audit_licenses.py` (refusing to stage unless clean or `-AllowGplDev` is passed).
2. Verifies or builds `streamavatar/webroot/stage.bundle.js`.
3. Stages `streamavatar/` (excluding caches and non-sample avatar/art files), `streamdeck/*.streamDeckPlugin`, `rigmesh-jobs.json`, `LICENSE`, `THIRD_PARTY.md`, `README.md`, `setup.bat`, `start.bat`, `help-main-computer.bat`, `help-at-sign-in.bat`, `requirements.txt`, and `RIGMESH_INSTALL.txt`.
4. Verifies that `data/`, `.env`, `bench-*.json`, and non-sample `.vrm` files are not staged.
5. Writes `dist/stream-avatar-<version>-windows/SHA256SUMS.txt` with lowercase SHA-256 digests and relative forward-slash paths.

## Pairing with Rigmesh updates and installer

`dist/` is gitignored and holds release artifacts only. For paired deployments with Rigmesh:

- `RIGMESH_INSTALL.txt` points users to Rigmesh's Windows installer (`scripts/install-windows.ps1`).
- `rigmesh-jobs.json` registers Stream Avatar's allowlisted worker and benchmark jobs with `rigmesh serve --jobs-config`.
- `SHA256SUMS.txt` lets release tooling verify staged file integrity alongside Rigmesh's `AutoUpdater` and release checksum verification.
