"""Optional bridge letting stream-avatar delegate tracking workloads to a local rigmesh Node over RM01 loopback IPC.

Uses the canonical Python SDK from external/rigmesh/sdks/python (falling back to external/rigmesh/python/src).
If external/rigmesh is absent or no rigmesh IPC server is running, callers automatically fall back locally.
"""
from __future__ import annotations

import os
import struct
import sys
import time
from pathlib import Path
from typing import Any, Callable

import numpy as np

POSE_WORKLOAD_ID = "streamavatar.pose_landmarks.v1"
FACE_WORKLOAD_ID = "streamavatar.face_landmarks.v1"
HAND_WORKLOAD_ID = "streamavatar.hand_landmarks.v1"

WORKLOAD_IDS: dict[str, str] = {
    "pose": POSE_WORKLOAD_ID,
    "face": FACE_WORKLOAD_ID,
    "hand": HAND_WORKLOAD_ID,
}
WORKLOAD_CHOICES = ("all", "hand", "pose,face,hand", "pose,hand", "pose", "face", "off")

POSE_CROP_MAGIC = b"SAP1"
FACE_CROP_MAGIC = b"SAF1"
HAND_CROP_MAGIC = b"SAH1"
CROP_JPEG_MAGIC = b"SAJ1"
HAND_JPEG_MAGIC = CROP_JPEG_MAGIC

POSE_OUT_MAGIC = b"SAR1"
POSE_OUT_FLOATS = 1 + 195 + 117  # flag (1) + ld (39x5=195) + world (39x3=117)
POSE_OUT_BYTES = 4 + POSE_OUT_FLOATS * 4  # 1256 bytes

FACE_OUT_MAGIC = b"SAO2"
FACE_OUT_FLOATS = 1 + 1434  # score (1) + lm (478x3=1434)
FACE_OUT_BYTES = 4 + FACE_OUT_FLOATS * 4  # 5744 bytes

HAND_OUT_MAGIC = b"SAO1"
HAND_OUT_BYTES = 516  # 4-byte magic + 128 big-endian float32 values

_RIGMESH_ROOT = Path(__file__).resolve().parents[1] / "external" / "rigmesh"
_SDK_SRC = _RIGMESH_ROOT / "sdks" / "python"
_SUBMODULE_CLIENT_SRC = _RIGMESH_ROOT / "python" / "src"

for _src in (_SUBMODULE_CLIENT_SRC, _SDK_SRC):
    if _src.is_dir() and str(_src) not in sys.path:
        sys.path.insert(0, str(_src))

_SdkRigmeshClient: type[Any] | None = None
try:
    from rigmesh_sdk import RigmeshClient as _SdkRigmeshClient  # type: ignore[no-redef]
except ImportError:
    try:
        from rigmesh_client import RigmeshClient as _SdkRigmeshClient  # type: ignore[no-redef]
    except ImportError:
        _SdkRigmeshClient = None


def is_submodule_available() -> bool:
    return (
        (_SDK_SRC / "rigmesh_sdk" / "__init__.py").is_file()
        or (_SUBMODULE_CLIENT_SRC / "rigmesh_client" / "__init__.py").is_file()
    )


def _require_sdk_client() -> type[Any]:
    global _SdkRigmeshClient
    if _SdkRigmeshClient is not None:
        return _SdkRigmeshClient
    for src in (_SUBMODULE_CLIENT_SRC, _SDK_SRC):
        if src.is_dir() and str(src) not in sys.path:
            sys.path.insert(0, str(src))
    try:
        from rigmesh_sdk import RigmeshClient as cls
    except ImportError:
        from rigmesh_client import RigmeshClient as cls
    _SdkRigmeshClient = cls
    return cls


_BaseRigmeshClient: type[Any] = _SdkRigmeshClient if _SdkRigmeshClient is not None else object


class PersistentRm01Client(_BaseRigmeshClient):  # type: ignore[misc,valid-type]
    """Thread-safe keep-alive RM01 loopback TCP client backed by the canonical rigmesh_sdk.RigmeshClient."""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 0,
        token: str = "",
        timeout: float = 2.0,
        persistent: bool = True,
    ) -> None:
        if _SdkRigmeshClient is None:
            raise RuntimeError("rigmesh Python SDK is not available (check external/rigmesh submodule).")
        super().__init__(host=host, port=port, token=token, timeout=timeout, persistent=persistent)


def _default_timeout(timeout: float | None = None) -> float:
    if timeout is not None:
        return float(timeout) if float(timeout) > 0 else 0.25
    raw = os.environ.get("RIGMESH_HAND_TIMEOUT", "0.25")
    try:
        val = float(raw)
    except ValueError:
        return 0.25
    return val if val > 0 else 0.25


def enabled_workloads(spec: str | None) -> frozenset[str]:
    """Parse a workload selection string into a subset of {'pose', 'face', 'hand'}."""
    if spec is None:
        return frozenset()
    text = str(spec).strip().lower()
    if not text or text == "off":
        return frozenset()
    if text == "all":
        return frozenset(WORKLOAD_IDS)
    out: set[str] = set()
    for part in text.split(","):
        item = part.strip()
        if not item:
            continue
        if item not in WORKLOAD_IDS:
            raise ValueError(f"Unknown rigmesh workload '{item}'. Expected one of: pose, face, hand, all, off.")
        out.add(item)
    return frozenset(out)


def create_client(
    host: str = "127.0.0.1",
    port: int | None = None,
    token: str | None = None,
    timeout: float = 2.0,
    persistent: bool = True,
) -> Any | None:
    """Create a RigmeshClient from explicit arguments, RIGMESH_STATE_DIR, or RIGMESH_IPC_PORT/TOKEN."""
    if not is_submodule_available():
        return None
    cls = _require_sdk_client()
    if port is None and token is None and os.environ.get("RIGMESH_STATE_DIR", "").strip():
        try:
            return cls.from_env_or_state_dir(timeout=timeout, persistent=persistent)
        except (OSError, ValueError, PermissionError):
            return None
    resolved_port = port if port is not None else int(os.environ.get("RIGMESH_IPC_PORT", "0") or 0)
    resolved_token = token if token is not None else os.environ.get("RIGMESH_IPC_TOKEN", "")
    if resolved_port <= 0 or not resolved_token:
        return None
    return cls(host=host, port=resolved_port, token=resolved_token, timeout=timeout, persistent=persistent)


def create_rigmesh_client(
    cfg: dict[str, Any] | None = None,
    timeout: float | None = None,
    persistent: bool = True,
) -> Any | None:
    """Discover a local rigmesh IPC node using cfg['state_dir'], RIGMESH_STATE_DIR, or RIGMESH_IPC_PORT/TOKEN."""
    if not is_submodule_available():
        return None
    state_dir: str | None = None
    resolved_timeout = timeout
    if cfg is not None:
        if "on" in cfg and not cfg["on"]:
            return None
        raw_dir = str(cfg.get("state_dir") or "").strip()
        if raw_dir:
            state_dir = raw_dir
        if resolved_timeout is None and cfg.get("timeout_ms"):
            try:
                resolved_timeout = float(cfg["timeout_ms"]) / 1000.0
            except (TypeError, ValueError):
                resolved_timeout = None
    final_timeout = _default_timeout(resolved_timeout)
    try:
        cls = PersistentRm01Client if persistent else _require_sdk_client()
        return cls.from_env_or_state_dir(state_dir=state_dir, timeout=final_timeout, persistent=persistent)
    except (OSError, ValueError, PermissionError):
        return None


def hand_jpeg_quality() -> int | None:
    """Read optional RIGMESH_HAND_JPEG quality (1..100), returning None for lossless raw crops."""
    raw = os.environ.get("RIGMESH_HAND_JPEG", "").strip()
    if not raw:
        return None
    try:
        q = int(raw)
    except ValueError:
        return None
    return q if 1 <= q <= 100 else None


def create_hand_client(timeout: float | None = None, persistent: bool = True) -> Any | None:
    """Create an RM01 client tuned for per-frame landmark offloading, or return None if unconfigured."""
    return create_rigmesh_client(cfg=None, timeout=_default_timeout(timeout), persistent=persistent)


def run_with_fallback(
    client: Any | None,
    workload_id: str,
    payload: bytes,
    local_fallback: Callable[[bytes], bytes],
) -> tuple[bytes, str]:
    """Run a workload through rigmesh if connected, otherwise fall back locally immediately."""
    if client is None:
        return local_fallback(payload), "local-fallback"
    return client.run_with_fallback(workload_id, payload, local_fallback)


def encode_crop(magic: bytes, crop: np.ndarray, jpeg_quality: int | None = None) -> bytes:
    """Encode an HxWx3 uint8 RGB crop with the given 4-byte magic or optional SAJ1 JPEG."""
    if len(magic) != 4:
        raise ValueError("Crop magic must be exactly 4 bytes.")
    if crop.ndim != 3 or crop.shape[2] != 3:
        raise ValueError(f"Expected HxWx3 crop, got shape {crop.shape}.")
    h, w, c = crop.shape
    if not (0 < h <= 65535 and 0 < w <= 65535):
        raise ValueError(f"Crop dimensions out of bounds: {h}x{w}.")
    rgb = np.ascontiguousarray(crop, dtype=np.uint8)
    if jpeg_quality is None:
        return magic + struct.pack(">HHB", h, w, c) + rgb.tobytes()
    q = int(jpeg_quality)
    if not 1 <= q <= 100:
        raise ValueError(f"jpeg_quality must be 1..100, got {q}.")
    import cv2

    bgr = np.ascontiguousarray(rgb[:, :, ::-1])
    ok, buf = cv2.imencode(".jpg", bgr, [int(cv2.IMWRITE_JPEG_QUALITY), q])
    if not ok:
        raise ValueError("Failed to JPEG-encode crop.")
    return CROP_JPEG_MAGIC + buf.tobytes()


def decode_crop(payload: bytes, expected_magic: bytes) -> np.ndarray:
    """Decode a raw RGB crop matching expected_magic or an SAJ1 JPEG payload into HxWx3 uint8 RGB."""
    tag = expected_magic.decode("ascii", errors="replace")
    if len(payload) >= 4 and payload[:4] == CROP_JPEG_MAGIC:
        import cv2

        arr = np.frombuffer(payload, dtype=np.uint8, offset=4)
        bgr = cv2.imdecode(arr, cv2.IMREAD_COLOR) if arr.size else None
        if bgr is None or bgr.ndim != 3 or bgr.shape[2] != 3:
            raise ValueError(f"Invalid SAJ1 JPEG {tag} crop.")
        return np.ascontiguousarray(bgr[:, :, ::-1], dtype=np.uint8)
    if len(payload) < 9 or payload[:4] != expected_magic:
        raise ValueError(f"Invalid {tag} crop magic or header.")
    h, w, c = struct.unpack(">HHB", payload[4:9])
    if c != 3 or h == 0 or w == 0 or len(payload) != 9 + h * w * c:
        raise ValueError(f"{tag} crop size mismatch.")
    return np.frombuffer(payload, dtype=np.uint8, offset=9).reshape(h, w, c).copy()


def encode_hand_crop(crop: np.ndarray, jpeg_quality: int | None = None) -> bytes:
    """Encode an HxWx3 uint8 hand crop as lossless SAH1 RGB or optional SAJ1 JPEG."""
    return encode_crop(HAND_CROP_MAGIC, crop, jpeg_quality=jpeg_quality)


def decode_hand_crop(payload: bytes) -> np.ndarray:
    """Decode a SAH1 raw RGB or SAJ1 JPEG payload back into an HxWx3 uint8 RGB array."""
    return decode_crop(payload, HAND_CROP_MAGIC)


def encode_hand_result(outputs: tuple[Any, Any, Any, Any] | list[Any]) -> bytes:
    """Encode (lm, flag, handed, world) hand landmark outputs as a fixed 516-byte SAO1 payload."""
    lm, flag, handed, world = outputs
    lm_f = np.asarray(lm, dtype=np.float32).ravel()
    world_f = np.asarray(world, dtype=np.float32).ravel()
    flag_a = np.asarray(flag, dtype=np.float32).ravel()
    handed_a = np.asarray(handed, dtype=np.float32).ravel()
    if lm_f.size != 63 or world_f.size != 63 or flag_a.size < 1 or handed_a.size < 1:
        raise ValueError("Expected 63 lm values, 63 world values, flag, and handed scalars.")
    arr = np.empty(128, dtype=">f4")
    arr[0] = float(flag_a[0])
    arr[1] = float(handed_a[0])
    arr[2:65] = lm_f
    arr[65:128] = world_f
    if not np.isfinite(arr).all():
        raise ValueError("Hand result contains non-finite values.")
    return HAND_OUT_MAGIC + arr.tobytes()


def decode_hand_result(payload: bytes) -> list[np.ndarray]:
    """Decode a 516-byte SAO1 payload into [lm, flag, handed, world] float32 arrays."""
    if len(payload) != HAND_OUT_BYTES or payload[:4] != HAND_OUT_MAGIC:
        raise ValueError("Invalid SAO1 hand result magic or size.")
    arr = np.frombuffer(payload, dtype=">f4", offset=4).astype(np.float32)
    if not np.isfinite(arr).all():
        raise ValueError("SAO1 hand result contains non-finite values.")
    return [
        arr[2:65].reshape(1, 63).copy(),
        arr[0:1].reshape(1, 1).copy(),
        arr[1:2].reshape(1, 1).copy(),
        arr[65:128].reshape(1, 63).copy(),
    ]


def encode_pose_result(outputs: tuple[Any, ...] | list[Any]) -> bytes:
    """Encode pre-refined (ld, flag, world) pose landmark outputs as a fixed 1256-byte SAR1 payload."""
    if len(outputs) != 3:
        raise ValueError(f"Expected 3 pre-refined pose outputs (ld, flag, world), got {len(outputs)}.")
    ld, flag, world = outputs
    ld_f = np.asarray(ld, dtype=np.float32).ravel()
    flag_a = np.asarray(flag, dtype=np.float32).ravel()
    world_f = np.asarray(world, dtype=np.float32).ravel()
    if ld_f.size != 195 or flag_a.size < 1 or world_f.size != 117:
        raise ValueError("Expected 195 ld values, flag scalar, and 117 world values.")
    arr = np.empty(POSE_OUT_FLOATS, dtype=">f4")
    arr[0] = float(flag_a[0])
    arr[1:196] = ld_f
    arr[196:313] = world_f
    if not np.isfinite(arr).all():
        raise ValueError("Pose result contains non-finite values.")
    return POSE_OUT_MAGIC + arr.tobytes()


def decode_pose_result(payload: bytes) -> list[np.ndarray]:
    """Decode a 1256-byte SAR1 payload into [ld (1, 195), flag (1, 1), world (1, 117)] float32 arrays."""
    if len(payload) != POSE_OUT_BYTES or payload[:4] != POSE_OUT_MAGIC:
        raise ValueError("Invalid SAR1 pose result magic or size.")
    arr = np.frombuffer(payload, dtype=">f4", offset=4).astype(np.float32)
    if not np.isfinite(arr).all():
        raise ValueError("SAR1 pose result contains non-finite values.")
    return [
        arr[1:196].reshape(1, 195).copy(),
        arr[0:1].reshape(1, 1).copy(),
        arr[196:313].reshape(1, 117).copy(),
    ]


def encode_face_result(outputs: tuple[Any, ...] | list[Any]) -> bytes:
    """Encode face landmark outputs containing lm (1434 floats) and score (4D scalar) as a 5744-byte SAO2 payload."""
    lm = None
    score = None
    for item in outputs:
        a = np.asarray(item, dtype=np.float32)
        if a.size == 1434 and lm is None:
            lm = a.ravel()
        elif a.ndim == 4 and a.size == 1 and score is None:
            score = float(a.ravel()[0])
    if lm is None or score is None:
        raise ValueError("Expected face outputs containing a 1434-element lm array and a 4D scalar score.")
    arr = np.empty(FACE_OUT_FLOATS, dtype=">f4")
    arr[0] = score
    arr[1:1435] = lm
    if not np.isfinite(arr).all():
        raise ValueError("Face result contains non-finite values.")
    return FACE_OUT_MAGIC + arr.tobytes()


def decode_face_result(payload: bytes) -> list[np.ndarray]:
    """Decode a 5744-byte SAO2 payload into [lm (1, 1434), score (1, 1, 1, 1)] float32 arrays."""
    if len(payload) != FACE_OUT_BYTES or payload[:4] != FACE_OUT_MAGIC:
        raise ValueError("Invalid SAO2 face result magic or size.")
    arr = np.frombuffer(payload, dtype=">f4", offset=4).astype(np.float32)
    if not np.isfinite(arr).all():
        raise ValueError("SAO2 face result contains non-finite values.")
    return [
        arr[1:1435].reshape(1, 1434).copy(),
        arr[0:1].reshape(1, 1, 1, 1).copy(),
    ]


_WORKLOAD_SPECS: dict[str, tuple[str, bytes, Callable[[bytes], list[np.ndarray]], tuple[int, int, int, int]]] = {
    "pose": (POSE_WORKLOAD_ID, POSE_CROP_MAGIC, decode_pose_result, (1, 256, 256, 3)),
    "face": (FACE_WORKLOAD_ID, FACE_CROP_MAGIC, decode_face_result, (1, 256, 256, 3)),
    "hand": (HAND_WORKLOAD_ID, HAND_CROP_MAGIC, decode_hand_result, (1, 224, 224, 3)),
}


class RigmeshModel:
    """Adapter wrapping a local landmark Model with RM01 offloading, latency-budget gating, and local fallback."""

    def __init__(
        self,
        local: Any,
        client: Any | None,
        *,
        kind: str = "hand",
        metrics: Any | None = None,
        workload_id: str | None = None,
        crop_magic: bytes | None = None,
        decode_result: Callable[[bytes], list[np.ndarray]] | None = None,
        cooldown_s: float = 2.0,
        jpeg_quality: int | None = None,
        max_ms: float | None = None,
    ) -> None:
        default_wid, default_magic, default_decode, default_shape = _WORKLOAD_SPECS.get(
            kind,
            (HAND_WORKLOAD_ID, HAND_CROP_MAGIC, decode_hand_result, (1, 224, 224, 3)),
        )
        self.kind = kind
        self.local = local
        self.client = client
        self.metrics = metrics
        self.workload_id = workload_id or default_wid
        self.crop_magic = crop_magic or default_magic
        self.decode_result = decode_result or default_decode
        self.cooldown_s = cooldown_s
        self.jpeg_quality = jpeg_quality
        self.max_ms = float(max_ms) if max_ms is not None and max_ms > 0 else None
        self._retry_at = 0.0
        self.ema_ms: float | None = None
        self.last_executed_on = "local-fallback"
        self.remote_runs = 0
        self.fallback_runs = 0
        self.path = getattr(local, "path", "")
        self.shape = getattr(local, "shape", default_shape)

    @property
    def device(self) -> str:
        return getattr(self.local, "device", "CPU")

    def picture(self, crop: np.ndarray) -> Any:
        if self.client is None or time.monotonic() < self._retry_at:
            self.last_executed_on = "local-fallback"
            self.fallback_runs += 1
            return self.local.picture(crop)
        t0 = time.perf_counter()
        payload = encode_crop(self.crop_magic, crop, jpeg_quality=self.jpeg_quality)
        local_out: list[Any] = []

        def _local(_p: bytes) -> bytes:
            local_out.append(self.local.picture(crop))
            return b""

        raw, where = run_with_fallback(self.client, self.workload_id, payload, _local)
        if local_out:
            self._record_fallback()
            return local_out[0]
        try:
            res = self.decode_result(raw)
        except ValueError:
            self._record_fallback()
            return self.local.picture(crop)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        self.ema_ms = elapsed_ms if self.ema_ms is None else self.ema_ms + 0.2 * (elapsed_ms - self.ema_ms)
        self.last_executed_on = where
        self.remote_runs += 1
        if self.max_ms is not None and elapsed_ms > self.max_ms:
            if self.cooldown_s > 0:
                self._retry_at = time.monotonic() + self.cooldown_s
        else:
            self._retry_at = 0.0
        if self.metrics is not None:
            self.metrics.count(f"{self.kind} done on rigmesh")
            self.metrics.time(f"{self.kind} on rigmesh", elapsed_ms)
        return res

    def _record_fallback(self) -> None:
        self.last_executed_on = "local-fallback"
        self.fallback_runs += 1
        if self.cooldown_s > 0:
            self._retry_at = time.monotonic() + self.cooldown_s
        if self.metrics is not None:
            self.metrics.count(f"{self.kind} fallback from rigmesh")

    def status(self) -> dict[str, Any]:
        """Return a sanitized status summary with no tokens, IPs, paths, or frame data."""
        return {
            "kind": self.kind,
            "workload_id": self.workload_id,
            "remote_runs": self.remote_runs,
            "fallback_runs": self.fallback_runs,
            "last_executed_on": self.last_executed_on,
            "ema_ms": round(self.ema_ms, 2) if self.ema_ms is not None else None,
            "max_ms": self.max_ms,
            "jpeg_quality": self.jpeg_quality,
            "cooling_down": time.monotonic() < self._retry_at,
        }

    def run(self, x: Any) -> Any:
        return self.local.run(x)

    def time(self, n: int = 30) -> Any:
        return self.local.time(n)


class RigmeshHandModel(RigmeshModel):
    """Adapter wrapping a local hand landmark Model with optional RM01 offloading and instant local fallback."""

    def __init__(
        self,
        local: Any,
        client: Any | None,
        metrics: Any | None = None,
        workload_id: str = HAND_WORKLOAD_ID,
        cooldown_s: float = 2.0,
        jpeg_quality: int | None = None,
        max_ms: float | None = None,
    ) -> None:
        super().__init__(
            local,
            client,
            kind="hand",
            metrics=metrics,
            workload_id=workload_id,
            crop_magic=HAND_CROP_MAGIC,
            decode_result=decode_hand_result,
            cooldown_s=cooldown_s,
            jpeg_quality=jpeg_quality,
            max_ms=max_ms,
        )


def wrap_model(
    kind: str,
    local: Any,
    client: Any | None,
    metrics: Any | None = None,
    workload_id: str | None = None,
    cooldown_s: float = 2.0,
    jpeg_quality: int | None = None,
    max_ms: float | None = None,
) -> Any:
    """Wrap a local pose, face, or hand model when a client is supplied, else return it untouched."""
    if client is None:
        return local
    if kind == "hand":
        return RigmeshHandModel(
            local,
            client,
            metrics=metrics,
            workload_id=workload_id or HAND_WORKLOAD_ID,
            cooldown_s=cooldown_s,
            jpeg_quality=jpeg_quality,
            max_ms=max_ms,
        )
    if kind not in _WORKLOAD_SPECS:
        raise ValueError(f"Unsupported rigmesh model kind: {kind}")
    return RigmeshModel(
        local,
        client,
        kind=kind,
        metrics=metrics,
        workload_id=workload_id,
        cooldown_s=cooldown_s,
        jpeg_quality=jpeg_quality,
        max_ms=max_ms,
    )


def wrap_hand_model(
    local: Any,
    client: Any | None,
    metrics: Any | None = None,
    workload_id: str = HAND_WORKLOAD_ID,
    cooldown_s: float = 2.0,
    jpeg_quality: int | None = None,
    max_ms: float | None = None,
) -> Any:
    """Wrap a local hand model in RigmeshHandModel when a client is supplied, else return it untouched."""
    if client is None:
        return local
    return RigmeshHandModel(
        local,
        client,
        metrics=metrics,
        workload_id=workload_id,
        cooldown_s=cooldown_s,
        jpeg_quality=jpeg_quality,
        max_ms=max_ms,
    )
