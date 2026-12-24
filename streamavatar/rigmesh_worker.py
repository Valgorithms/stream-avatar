"""Loopback-only RM01 worker executing streamavatar.hand_landmarks.v1 with a local Model.

Never logs frame pixels or raw payload bytes, and refuses non-loopback bind addresses.
"""
from __future__ import annotations

import json
import secrets
import socket
import struct
import threading
from typing import Any

from .rigmesh_bridge import HAND_WORKLOAD_ID, decode_hand_crop, encode_hand_result

LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")
RM01_MAGIC = b"RM01"
PREFIX_BYTES = 12
MAX_HEADER_BYTES = 262_144
MAX_PAYLOAD_BYTES = 16_777_216


def _recv_exact(conn: socket.socket, count: int) -> bytes:
    buf = bytearray()
    while len(buf) < count:
        chunk = conn.recv(count - len(buf))
        if not chunk:
            raise ConnectionError("RM01 client closed connection early.")
        buf.extend(chunk)
    return bytes(buf)


def _send_frame(conn: socket.socket, header: dict[str, Any], payload: bytes = b"") -> None:
    hdr = json.dumps(header, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    conn.sendall(RM01_MAGIC + struct.pack(">II", len(hdr), len(payload)) + hdr + payload)


class HandWorkloadHandler:
    """Runs hand_landmarks_detector on SAH1 crops and encodes SAO1 results under a lock."""

    def __init__(self, model: Any | None = None, device: str = "CPU", threads: int = 1) -> None:
        if model is None:
            from . import models
            from .runtime import Model

            model = Model(models.path("hand", "hand_landmarks_detector.tflite"), None, device, threads)
        self.model = model
        self.device = str(getattr(model, "device", device))
        self.runs = 0
        self._lock = threading.Lock()

    def __call__(self, workload_id: str, payload: bytes) -> bytes:
        if workload_id != HAND_WORKLOAD_ID:
            raise ValueError(f"unsupported workload: {workload_id}")
        crop = decode_hand_crop(payload)
        with self._lock:
            outputs = self.model.picture(crop)
            self.runs += 1
        return encode_hand_result(outputs)


class RigmeshHandServer:
    """Authenticated loopback-only RM01 TCP server backed by HandWorkloadHandler."""

    def __init__(self, handler: HandWorkloadHandler, token: str, host: str = "127.0.0.1", port: int = 0) -> None:
        if host not in LOOPBACK_HOSTS:
            raise ValueError("RigmeshHandServer only binds loopback addresses.")
        if not isinstance(token, str) or not token:
            raise ValueError("A non-empty RM01 auth token is required.")
        self.handler = handler
        self.token = token
        self.host = host
        self.port = port
        self._sock: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()

    def start(self) -> RigmeshHandServer:
        family = socket.AF_INET6 if self.host == "::1" else socket.AF_INET
        srv = socket.socket(family, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind((self.host, self.port))
        srv.listen(16)
        srv.settimeout(0.5)
        self.port = int(srv.getsockname()[1])
        self._sock = srv
        self._stop.clear()
        self._thread = threading.Thread(target=self._serve, name="rigmesh hand worker", daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None

    def __enter__(self) -> RigmeshHandServer:
        return self.start()

    def __exit__(self, *_exc: object) -> None:
        self.stop()

    def _serve(self) -> None:
        while not self._stop.is_set() and self._sock is not None:
            try:
                conn, _ = self._sock.accept()
            except (TimeoutError, socket.timeout):
                continue
            except OSError:
                return
            with conn:
                conn.settimeout(2.0)
                self._handle(conn)

    def _handle(self, conn: socket.socket) -> None:
        try:
            prefix = _recv_exact(conn, PREFIX_BYTES)
            if prefix[:4] != RM01_MAGIC:
                _send_frame(conn, {"error": "invalid RM01 magic"})
                return
            h_len, p_len = struct.unpack(">II", prefix[4:12])
            if h_len <= 0 or h_len > MAX_HEADER_BYTES or p_len > MAX_PAYLOAD_BYTES:
                _send_frame(conn, {"error": "RM01 frame size out of bounds"})
                return
            hdr = json.loads(_recv_exact(conn, h_len).decode("utf-8"))
            if not isinstance(hdr, dict):
                _send_frame(conn, {"error": "RM01 header must be a JSON object"})
                return
            payload = _recv_exact(conn, p_len) if p_len else b""
        except (OSError, ValueError, UnicodeDecodeError):
            return

        tok = hdr.get("token")
        if not isinstance(tok, str) or not secrets.compare_digest(tok.encode("utf-8"), self.token.encode("utf-8")):
            _send_frame(conn, {"error": "unauthorized"})
            return

        op = str(hdr.get("op", ""))
        if op == "status":
            _send_frame(conn, {"ok": True, "workload_id": HAND_WORKLOAD_ID, "device": self.handler.device, "runs": self.handler.runs})
            return
        if op == "run":
            wid = str(hdr.get("workload_id", ""))
            try:
                out_p = self.handler(wid, payload)
            except ValueError as e:
                _send_frame(conn, {"error": str(e)})
                return
            _send_frame(conn, {"ok": True, "executed_on": f"rigmesh:{self.handler.device}", "workload_id": wid}, out_p)
            return
        _send_frame(conn, {"error": f"unsupported op: {op}"})
