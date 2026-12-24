"""Offline tests for the optional rigmesh submodule bridge."""
from __future__ import annotations

import json
import socket
import struct
import threading

from streamavatar import rigmesh_bridge


def _start_mock_ipc(expected_token: str) -> tuple[socket.socket, int]:
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(4)
    port = srv.getsockname()[1]

    def serve() -> None:
        for _ in range(3):
            try:
                conn, _ = srv.accept()
            except OSError:
                return
            with conn:
                prefix = conn.recv(12)
                if len(prefix) < 12 or prefix[:4] != b"RM01":
                    continue
                h_len, p_len = struct.unpack(">II", prefix[4:12])
                hdr = json.loads(conn.recv(h_len).decode("utf-8"))
                payload = conn.recv(p_len) if p_len else b""
                if hdr.get("token") != expected_token:
                    out_h = json.dumps({"error": "unauthorized"}).encode("utf-8")
                    out_p = b""
                else:
                    out_h = json.dumps({"ok": True, "executed_on": "rigmesh"}).encode("utf-8")
                    out_p = payload.upper()
                conn.sendall(b"RM01" + struct.pack(">II", len(out_h), len(out_p)) + out_h + out_p)

    threading.Thread(target=serve, daemon=True).start()
    return srv, port


def test_rigmesh_submodule_is_present() -> None:
    assert rigmesh_bridge.is_submodule_available()


def test_none_client_falls_back_locally() -> None:
    out, where = rigmesh_bridge.run_with_fallback(None, "pose.v1", b"abc", lambda b: b"local:" + b)
    assert out == b"local:abc"
    assert where == "local-fallback"


def test_authenticated_round_trip_and_auth_rejection() -> None:
    srv, port = _start_mock_ipc("tok-123")
    try:
        good = rigmesh_bridge.create_client("127.0.0.1", port, "tok-123", timeout=2.0)
        assert good is not None
        out, where = rigmesh_bridge.run_with_fallback(good, "pose.v1", b"frame", lambda b: b"local:" + b)
        assert out == b"FRAME"
        assert where == "rigmesh"

        bad = rigmesh_bridge.create_client("127.0.0.1", port, "wrong", timeout=2.0)
        assert bad is not None
        out2, where2 = rigmesh_bridge.run_with_fallback(bad, "pose.v1", b"frame", lambda b: b"local:" + b)
        assert out2 == b"local:frame"
        assert where2 == "local-fallback"
    finally:
        srv.close()
