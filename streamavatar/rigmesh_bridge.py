"""Optional bridge letting stream-avatar delegate work to a local rigmesh Node over RM01 loopback IPC.

If external/rigmesh is absent or no rigmesh IPC server is running, callers automatically fall back locally.
"""
from __future__ import annotations

import json
import os
import socket
import struct
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable

import numpy as np

HAND_WORKLOAD_ID = "streamavatar.hand_landmarks.v1"
HAND_CROP_MAGIC = b"SAH1"
HAND_JPEG_MAGIC = b"SAJ1"
HAND_OUT_MAGIC = b"SAO1"
HAND_OUT_BYTES = 516  # 4-byte magic + 128 big-endian float32 values
_RM01_MAGIC = b"RM01"
_RM01_PREFIX = 12

_SUBMODULE_CLIENT_SRC = Path(__file__).resolve().parents[1] / "external" / "rigmesh" / "python" / "src"
if _SUBMODULE_CLIENT_SRC.is_dir() and str(_SUBMODULE_CLIENT_SRC) not in sys.path:
    sys.path.insert(0, str(_SUBMODULE_CLIENT_SRC))


def _recv_exact(sock: socket.socket, count: int) -> bytes:
    buf = bytearray()
    while len(buf) < count:
        chunk = sock.recv(count - len(buf))
        if not chunk:
            raise ConnectionError("rigmesh IPC server closed connection early.")
        buf.extend(chunk)
    return bytes(buf)


class PersistentRm01Client:
    """Thread-safe keep-alive RM01 TCP client with TCP_NODELAY and one-shot reconnect."""

    def __init__(self, host: str = "127.0.0.1", port: int = 0, token: str = "", timeout: float = 2.0) -> None:
        self.host = host
        self.port = port
        self.token = token
        self.timeout = timeout
        self._sock: socket.socket | None = None
        self._lock = threading.Lock()
        self.connects = 0

    def _connect(self) -> socket.socket:
        sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
        sock.settimeout(self.timeout)
        try:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass
        self.connects += 1
        self._sock = sock
        return sock

    def _drop_locked(self) -> None:
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None

    def close(self) -> None:
        with self._lock:
            self._drop_locked()

    def __enter__(self) -> PersistentRm01Client:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def request(self, op: str, params: dict[str, Any] | None = None, payload: bytes = b"") -> SimpleNamespace:
        if self.port <= 0:
            raise ConnectionError("rigmesh IPC port is not configured.")
        if not self.token:
            raise PermissionError("rigmesh IPC auth token is required.")

        header: dict[str, Any] = {"op": op, "token": self.token}
        if params:
            header.update(params)
        header_raw = json.dumps(header, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        wire = _RM01_MAGIC + struct.pack(">II", len(header_raw), len(payload)) + header_raw + payload

        with self._lock:
            for attempt in range(2):
                reused = self._sock is not None
                try:
                    sock = self._sock if reused else self._connect()
                    sock.sendall(wire)
                    prefix = _recv_exact(sock, _RM01_PREFIX)
                    if prefix[:4] != _RM01_MAGIC:
                        self._drop_locked()
                        raise ValueError("Invalid RM01 frame magic from rigmesh IPC server.")
                    header_len, payload_len = struct.unpack(">II", prefix[4:12])
                    if header_len <= 0 or header_len > 262_144 or payload_len > 16_777_216:
                        self._drop_locked()
                        raise ValueError("RM01 frame size out of bounds.")
                    reply_header_raw = _recv_exact(sock, header_len)
                    reply_payload = _recv_exact(sock, payload_len) if payload_len else b""
                    break
                except OSError:
                    self._drop_locked()
                    if reused and attempt == 0:
                        continue
                    raise

        reply_header = json.loads(reply_header_raw.decode("utf-8"))
        if not isinstance(reply_header, dict):
            raise ValueError("RM01 reply header must be a JSON object.")
        if "error" in reply_header:
            raise RuntimeError(str(reply_header["error"]))
        return SimpleNamespace(header=reply_header, payload=reply_payload)

    def status(self) -> dict[str, Any]:
        return self.request("status").header

    def run_with_fallback(
        self,
        workload_id: str,
        payload: bytes,
        local_fallback: Callable[[bytes], bytes],
    ) -> tuple[bytes, str]:
        try:
            reply = self.request("run", {"workload_id": workload_id}, payload)
            return reply.payload, str(reply.header.get("executed_on", "rigmesh"))
        except (OSError, ValueError, RuntimeError, PermissionError):
            return local_fallback(payload), "local-fallback"


def is_submodule_available() -> bool:
    return (_SUBMODULE_CLIENT_SRC / "rigmesh_client" / "__init__.py").is_file()


def create_client(
    host: str = "127.0.0.1",
    port: int | None = None,
    token: str | None = None,
    timeout: float = 2.0,
) -> Any | None:
    """Create a RigmeshClient from explicit arguments or environment variables, or return None if unavailable."""
    if not is_submodule_available():
        return None
    resolved_port = port if port is not None else int(os.environ.get("RIGMESH_IPC_PORT", "0") or 0)
    resolved_token = token if token is not None else os.environ.get("RIGMESH_IPC_TOKEN", "")
    if resolved_port <= 0 or not resolved_token:
        return None

    from rigmesh_client import RigmeshClient

    return RigmeshClient(host=host, port=resolved_port, token=resolved_token, timeout=timeout)


def hand_jpeg_quality() -> int | None:
    """Read optional RIGMESH_HAND_JPEG quality (1..100), returning None for lossless SAH1."""
    raw = os.environ.get("RIGMESH_HAND_JPEG", "").strip()
    if not raw:
        return None
    try:
        q = int(raw)
    except ValueError:
        return None
    return q if 1 <= q <= 100 else None


def create_hand_client(timeout: float | None = None, persistent: bool = True) -> Any | None:
    """Create an RM01 client tuned for per-frame hand-crop offloading, or return None if unconfigured."""
    if not is_submodule_available():
        return None
    if timeout is None:
        raw = os.environ.get("RIGMESH_HAND_TIMEOUT", "0.25")
        try:
            timeout = float(raw)
        except ValueError:
            timeout = 0.25
        if timeout <= 0:
            timeout = 0.25
    resolved_port = int(os.environ.get("RIGMESH_IPC_PORT", "0") or 0)
    resolved_token = os.environ.get("RIGMESH_IPC_TOKEN", "")
    if resolved_port <= 0 or not resolved_token:
        return None
    if persistent:
        return PersistentRm01Client(host="127.0.0.1", port=resolved_port, token=resolved_token, timeout=timeout)
    return create_client(timeout=timeout)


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


def encode_hand_crop(crop: np.ndarray, jpeg_quality: int | None = None) -> bytes:
    """Encode an HxWx3 uint8 hand crop as lossless SAH1 RGB or optional SAJ1 JPEG."""
    if crop.ndim != 3 or crop.shape[2] != 3:
        raise ValueError(f"Expected HxWx3 hand crop, got shape {crop.shape}.")
    h, w, c = crop.shape
    if not (0 < h <= 65535 and 0 < w <= 65535):
        raise ValueError(f"Hand crop dimensions out of bounds: {h}x{w}.")
    rgb = np.ascontiguousarray(crop, dtype=np.uint8)
    if jpeg_quality is None:
        return HAND_CROP_MAGIC + struct.pack(">HHB", h, w, c) + rgb.tobytes()
    q = int(jpeg_quality)
    if not 1 <= q <= 100:
        raise ValueError(f"jpeg_quality must be 1..100, got {q}.")
    import cv2

    bgr = np.ascontiguousarray(rgb[:, :, ::-1])
    ok, buf = cv2.imencode(".jpg", bgr, [int(cv2.IMWRITE_JPEG_QUALITY), q])
    if not ok:
        raise ValueError("Failed to JPEG-encode hand crop.")
    return HAND_JPEG_MAGIC + buf.tobytes()


def decode_hand_crop(payload: bytes) -> np.ndarray:
    """Decode a SAH1 raw RGB or SAJ1 JPEG payload back into an HxWx3 uint8 RGB array."""
    if len(payload) >= 4 and payload[:4] == HAND_JPEG_MAGIC:
        import cv2

        arr = np.frombuffer(payload, dtype=np.uint8, offset=4)
        bgr = cv2.imdecode(arr, cv2.IMREAD_COLOR) if arr.size else None
        if bgr is None or bgr.ndim != 3 or bgr.shape[2] != 3:
            raise ValueError("Invalid SAJ1 JPEG hand crop.")
        return np.ascontiguousarray(bgr[:, :, ::-1], dtype=np.uint8)
    if len(payload) < 9 or payload[:4] != HAND_CROP_MAGIC:
        raise ValueError("Invalid SAH1 hand crop magic or header.")
    h, w, c = struct.unpack(">HHB", payload[4:9])
    if c != 3 or h == 0 or w == 0 or len(payload) != 9 + h * w * c:
        raise ValueError("SAH1 hand crop size mismatch.")
    return np.frombuffer(payload, dtype=np.uint8, offset=9).reshape(h, w, c).copy()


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


class RigmeshHandModel:
    """Adapter wrapping a local hand landmark Model with optional RM01 offloading and instant local fallback."""

    def __init__(
        self,
        local: Any,
        client: Any | None,
        metrics: Any | None = None,
        workload_id: str = HAND_WORKLOAD_ID,
        cooldown_s: float = 2.0,
        jpeg_quality: int | None = None,
    ) -> None:
        self.local = local
        self.client = client
        self.metrics = metrics
        self.workload_id = workload_id
        self.cooldown_s = cooldown_s
        self.jpeg_quality = jpeg_quality
        self._retry_at = 0.0
        self.last_executed_on = "local-fallback"
        self.remote_runs = 0
        self.fallback_runs = 0
        self.path = getattr(local, "path", "")
        self.shape = getattr(local, "shape", (1, 224, 224, 3))

    @property
    def device(self) -> str:
        return getattr(self.local, "device", "CPU")

    def picture(self, crop: np.ndarray) -> Any:
        if self.client is None or time.monotonic() < self._retry_at:
            self.last_executed_on = "local-fallback"
            self.fallback_runs += 1
            return self.local.picture(crop)
        t0 = time.perf_counter()
        payload = encode_hand_crop(crop, jpeg_quality=self.jpeg_quality)
        local_out: list[Any] = []

        def _local(_p: bytes) -> bytes:
            local_out.append(self.local.picture(crop))
            return b""

        raw, where = run_with_fallback(self.client, self.workload_id, payload, _local)
        if local_out:
            self._record_fallback()
            return local_out[0]
        try:
            res = decode_hand_result(raw)
        except ValueError:
            self._record_fallback()
            return self.local.picture(crop)
        self.last_executed_on = where
        self.remote_runs += 1
        self._retry_at = 0.0
        if self.metrics is not None:
            self.metrics.count("hand done on rigmesh")
            self.metrics.time("hand on rigmesh", (time.perf_counter() - t0) * 1000)
        return res

    def _record_fallback(self) -> None:
        self.last_executed_on = "local-fallback"
        self.fallback_runs += 1
        if self.cooldown_s > 0:
            self._retry_at = time.monotonic() + self.cooldown_s
        if self.metrics is not None:
            self.metrics.count("hand fallback from rigmesh")

    def run(self, x: Any) -> Any:
        return self.local.run(x)

    def time(self, n: int = 30) -> Any:
        return self.local.time(n)


def wrap_hand_model(
    local: Any,
    client: Any | None,
    metrics: Any | None = None,
    workload_id: str = HAND_WORKLOAD_ID,
    cooldown_s: float = 2.0,
    jpeg_quality: int | None = None,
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
    )
