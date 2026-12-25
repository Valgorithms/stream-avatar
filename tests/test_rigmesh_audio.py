"""Offline tests for optional rigmesh-audio PCM input in streamavatar/lips.py."""
from __future__ import annotations

import json
import socket
import struct
import threading
import time

import numpy as np

from streamavatar.lips import HOP, RATE, Lips
from streamavatar.metrics import Metrics


def _recv_exact(conn: socket.socket, count: int) -> bytes:
    buf = bytearray()
    while len(buf) < count:
        chunk = conn.recv(count - len(buf))
        if not chunk:
            raise ConnectionError("closed early")
        buf.extend(chunk)
    return bytes(buf)


def _send_rm01(conn: socket.socket, header: dict, payload: bytes = b"") -> None:
    hdr = json.dumps(header, separators=(",", ":")).encode("utf-8")
    conn.sendall(b"RM01" + struct.pack(">II", len(hdr), len(payload)) + hdr + payload)


def _sine_pcm_s16le(freq_hz: float = 440.0, frames: int = HOP, amp: float = 0.5) -> bytes:
    t = np.arange(frames, dtype=np.float32) / float(RATE)
    pcm = np.clip(amp * np.sin(2.0 * np.pi * freq_hz * t) * 32767.0, -32768, 32767).astype("<i2")
    return pcm.tobytes()


class _FakeRigmeshAudioServer:
    def __init__(self, token: str, *, refuse_open: bool = False, stream_id: int = 7) -> None:
        self.token = token
        self.refuse_open = refuse_open
        self.stream_id = stream_id
        self.ops: list[tuple[str, dict]] = []
        self._stop = threading.Event()
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.bind(("127.0.0.1", 0))
        self._sock.listen(4)
        self._sock.settimeout(0.2)
        self.port = int(self._sock.getsockname()[1])
        self._thread = threading.Thread(target=self._serve, daemon=True)

    def start(self) -> _FakeRigmeshAudioServer:
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        try:
            self._sock.close()
        except OSError:
            pass
        self._thread.join(timeout=2.0)

    def __enter__(self) -> _FakeRigmeshAudioServer:
        return self.start()

    def __exit__(self, *_exc: object) -> None:
        self.stop()

    def _serve(self) -> None:
        pcm = _sine_pcm_s16le()
        while not self._stop.is_set():
            try:
                conn, _ = self._sock.accept()
            except (TimeoutError, socket.timeout):
                continue
            except OSError:
                return
            threading.Thread(target=self._handle_conn, args=(conn, pcm), daemon=True).start()

    def _handle_conn(self, conn: socket.socket, pcm: bytes) -> None:
        with conn:
            conn.settimeout(2.0)
            while not self._stop.is_set():
                try:
                    prefix = _recv_exact(conn, 12)
                    if prefix[:4] != b"RM01":
                        return
                    h_len, p_len = struct.unpack(">II", prefix[4:12])
                    hdr = json.loads(_recv_exact(conn, h_len).decode("utf-8"))
                    if p_len:
                        _recv_exact(conn, p_len)
                except (OSError, ValueError):
                    return
                if hdr.get("token") != self.token:
                    _send_rm01(conn, {"error": "unauthorized"})
                    continue
                op = str(hdr.get("op", ""))
                self.ops.append((op, {k: v for k, v in hdr.items() if k != "token"}))
                if op == "audio-stream-open":
                    if self.refuse_open:
                        _send_rm01(conn, {"error": "Unknown audio device."})
                    else:
                        _send_rm01(conn, {"ok": True, "stream": {"stream_id": self.stream_id}})
                elif op == "audio-read":
                    _send_rm01(conn, {"ok": True, "frame_count": HOP}, pcm)
                elif op == "audio-stream-close":
                    _send_rm01(conn, {"ok": True, "closed": True, "stream_id": hdr.get("stream_id")})
                else:
                    _send_rm01(conn, {"error": f"unsupported op: {op}"})


def test_rigmesh_audio_device_streams_pcm_and_emits_tap(monkeypatch) -> None:
    token = "audio-tok-123"
    with _FakeRigmeshAudioServer(token) as srv:
        monkeypatch.delenv("RIGMESH_STATE_DIR", raising=False)
        monkeypatch.setenv("RIGMESH_IPC_PORT", str(srv.port))
        monkeypatch.setenv("RIGMESH_IPC_TOKEN", token)

        tapped: list[np.ndarray] = []
        lips = Lips({"input": "rigmesh:wasapi-mic-1", "mix": "audio", "delay_ms": 0, "gain": 1.0}, Metrics())
        lips.tap = lambda x: tapped.append(np.asarray(x, dtype=np.float32))
        try:
            deadline = time.monotonic() + 3.0
            while len(tapped) < 3 and time.monotonic() < deadline:
                time.sleep(0.02)
            assert len(tapped) >= 3
            assert all(chunk.dtype == np.float32 and len(chunk) == HOP for chunk in tapped[:3])
            assert float(np.max(np.abs(tapped[0]))) > 0.3
            assert lips.ear.loud > 0.0
            assert lips.state == "listening to rigmesh:wasapi-mic-1"
        finally:
            lips.stop()

        deadline = time.monotonic() + 2.0
        while not any(op == "audio-stream-close" for op, _ in srv.ops) and time.monotonic() < deadline:
            time.sleep(0.02)

        op_names = [op for op, _ in srv.ops]
        assert "audio-stream-open" in op_names
        assert "audio-read" in op_names
        assert "audio-stream-close" in op_names
        open_params = next(p for op, p in srv.ops if op == "audio-stream-open")
        assert open_params["device_id"] == "wasapi-mic-1"
        assert open_params["direction"] == "read"
        assert open_params["codec"] == "s16le"
        assert open_params["sample_rate_hz"] == RATE
        assert open_params["channels"] == 1
        close_params = next(p for op, p in srv.ops if op == "audio-stream-close")
        assert close_params["stream_id"] == srv.stream_id


def test_rigmesh_audio_bus_reads_directly_without_stream_open(monkeypatch) -> None:
    token = "bus-tok-123"
    with _FakeRigmeshAudioServer(token) as srv:
        monkeypatch.delenv("RIGMESH_STATE_DIR", raising=False)
        monkeypatch.setenv("RIGMESH_IPC_PORT", str(srv.port))
        monkeypatch.setenv("RIGMESH_IPC_TOKEN", token)

        tapped: list[np.ndarray] = []
        lips = Lips({"input": "rigmesh:bus:main", "mix": "audio", "delay_ms": 0, "gain": 1.0}, Metrics())
        lips.tap = lambda x: tapped.append(np.asarray(x, dtype=np.float32))
        try:
            deadline = time.monotonic() + 3.0
            while len(tapped) < 2 and time.monotonic() < deadline:
                time.sleep(0.02)
            assert len(tapped) >= 2
            assert lips.state == "listening to rigmesh:bus:main"
        finally:
            lips.stop()
            time.sleep(0.05)

        op_names = [op for op, _ in srv.ops]
        assert "audio-stream-open" not in op_names
        assert "audio-read" in op_names
        read_params = next(p for op, p in srv.ops if op == "audio-read")
        assert read_params["device_id"] == "bus:main"
        assert read_params["frame_count"] == HOP


def test_rigmesh_audio_reports_plain_error_when_disconnected_or_refused(monkeypatch) -> None:
    monkeypatch.delenv("RIGMESH_STATE_DIR", raising=False)
    monkeypatch.delenv("RIGMESH_IPC_PORT", raising=False)
    monkeypatch.delenv("RIGMESH_IPC_TOKEN", raising=False)

    lips_unconf = Lips({"input": "rigmesh:mic-1", "mix": "audio", "delay_ms": 0, "gain": 1.0}, Metrics())
    try:
        deadline = time.monotonic() + 2.0
        while not lips_unconf.state.startswith("No sound") and time.monotonic() < deadline:
            time.sleep(0.02)
        assert lips_unconf.state.startswith('No sound from "rigmesh:mic-1"')
        assert "not running or not configured" in lips_unconf.state
    finally:
        lips_unconf.stop()

    token = "refuse-tok"
    with _FakeRigmeshAudioServer(token, refuse_open=True) as srv:
        monkeypatch.setenv("RIGMESH_IPC_PORT", str(srv.port))
        monkeypatch.setenv("RIGMESH_IPC_TOKEN", token)
        lips_refused = Lips({"input": "rigmesh:missing", "mix": "audio", "delay_ms": 0, "gain": 1.0}, Metrics())
        try:
            deadline = time.monotonic() + 2.0
            while not lips_refused.state.startswith("No sound") and time.monotonic() < deadline:
                time.sleep(0.02)
            assert lips_refused.state.startswith('No sound from "rigmesh:missing"')
            assert "Unknown audio device" in lips_refused.state
        finally:
            lips_refused.stop()
