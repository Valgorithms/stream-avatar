"""Loopback-only, token-authenticated RM01 control server for Rigmesh integrations.

Exposes avatar.status, avatar.diagnose, avatar.chip, avatar.move, avatar.preset, and avatar.stop.
Never binds outside loopback, never logs tokens or raw media, and never lets remote callers widen access.
"""
from __future__ import annotations

import json
import secrets
import socket
import struct
import threading
from typing import Any

from . import api, presets
from .rigmesh_worker import (
    LOOPBACK_HOSTS,
    MAX_HEADER_BYTES,
    MAX_PAYLOAD_BYTES,
    PREFIX_BYTES,
    RM01_MAGIC,
    _recv_exact,
    _send_frame,
)
from .sources import redact

PROTECTED_PRESET_KEYS = frozenset({"control", "link", "rigmesh", "chat", "hotkeys", "phones", "subtitles"})
REDACTED_KEYS = frozenset({"token", "code", "password", "client_id", "host", "port", "address", "state_dir", "api_key", "secret"})


def _sanitize_value(obj: Any) -> Any:
    """Recursively strip secrets, addresses, tokens, and raw media bytes."""
    if isinstance(obj, (bytes, bytearray, memoryview)):
        return None
    if isinstance(obj, dict):
        out: dict[str, Any] = {}
        for k, v in obj.items():
            key = str(k)
            if key in REDACTED_KEYS:
                continue
            if key in ("input", "source") and isinstance(v, str):
                out[key] = redact(v)
            else:
                out[key] = _sanitize_value(v)
        return out
    if isinstance(obj, list):
        return [_sanitize_value(x) for x in obj]
    if isinstance(obj, tuple):
        return [_sanitize_value(x) for x in obj]
    return obj


def _sanitize_status(raw: dict[str, Any]) -> dict[str, Any]:
    s = _sanitize_value(raw)
    if isinstance(s, dict):
        plugins = s.get("plugins")
        if isinstance(plugins, dict):
            for p in plugins.values():
                if isinstance(p, dict):
                    p.pop("last", None)
        chat = s.get("chat")
        if isinstance(chat, dict):
            chat.pop("code", None)
    return s


class RigmeshControlServer:
    """Authenticated persistent TCP_NODELAY loopback-only RM01 control server."""

    def __init__(self, app: Any, token: str, host: str = "127.0.0.1", port: int = 0) -> None:
        if host not in LOOPBACK_HOSTS:
            raise ValueError("RigmeshControlServer only binds loopback addresses.")
        if not isinstance(token, str) or not token:
            raise ValueError("A non-empty RM01 auth token is required.")
        self.app = app
        self._token = token
        self.host = host
        self.port = int(port)
        self._sock: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._conns: set[socket.socket] = set()
        self._conns_lock = threading.Lock()
        self.running = False

    def start(self) -> RigmeshControlServer:
        family = socket.AF_INET6 if self.host == "::1" else socket.AF_INET
        srv = socket.socket(family, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind((self.host, self.port))
        srv.listen(16)
        srv.settimeout(0.5)
        self.port = int(srv.getsockname()[1])
        self._sock = srv
        self._stop.clear()
        self.running = True
        self._thread = threading.Thread(target=self._serve, name="rigmesh control", daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        self.running = False
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
        with self._conns_lock:
            conns = list(self._conns)
            self._conns.clear()
        for conn in conns:
            try:
                conn.close()
            except OSError:
                pass
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None

    def __enter__(self) -> RigmeshControlServer:
        return self.start()

    def __exit__(self, *_exc: object) -> None:
        self.stop()

    def status(self) -> dict[str, Any]:
        """Sanitized status with no auth token."""
        return {"on": True, "running": self.running, "port": self.port if self.running else 0}

    def _serve(self) -> None:
        while not self._stop.is_set() and self._sock is not None:
            try:
                conn, _ = self._sock.accept()
            except (TimeoutError, socket.timeout):
                continue
            except OSError:
                return
            try:
                conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            except OSError:
                pass
            threading.Thread(target=self._handle_conn, args=(conn,), name="rigmesh control conn", daemon=True).start()

    @staticmethod
    def _read_prefix(conn: socket.socket) -> bytes | None:
        try:
            first = conn.recv(1)
        except (TimeoutError, socket.timeout, OSError):
            return None
        if not first:
            return None
        return first + _recv_exact(conn, PREFIX_BYTES - 1)

    def _handle_conn(self, conn: socket.socket) -> None:
        with self._conns_lock:
            self._conns.add(conn)
        try:
            conn.settimeout(5.0)
            while not self._stop.is_set():
                prefix = self._read_prefix(conn)
                if prefix is None:
                    return
                if not self._handle_frame(conn, prefix):
                    return
        except (OSError, ValueError):
            return
        finally:
            with self._conns_lock:
                self._conns.discard(conn)
            try:
                conn.close()
            except OSError:
                pass

    def _dispatch(self, op: str, hdr: dict[str, Any]) -> dict[str, Any]:
        if op == "avatar.status":
            return {"ok": True, "status": _sanitize_status(self.app.status())}
        if op == "avatar.diagnose":
            return {"ok": True, "diagnose": _sanitize_value(self.app.diagnose())}
        if op == "avatar.chip":
            return {"ok": True, "chip": _sanitize_value(self.app.chip())}
        if op == "avatar.stop":
            # Always allowed even when control.on is False: the person's stop beats everything.
            halted = self.app.performer.halt(True)
            self.app.performer.clear("rigmesh")
            return {"ok": True, **halted}
        if op == "avatar.move":
            cmd = hdr.get("command")
            if not isinstance(cmd, str) or not cmd.strip():
                raise ValueError('"command" is missing.')
            args: dict[str, Any] = {"command": cmd}
            if "mode" in hdr and hdr["mode"] is not None:
                args["mode"] = hdr["mode"]
            res = api.call(self.app, "do", args, level=1, by="rigmesh")
            return {"ok": True, "result": _sanitize_value(res)}
        if op == "avatar.preset":
            name = hdr.get("name")
            if not isinstance(name, str) or not name.strip():
                raise ValueError('"name" is missing.')
            if name in presets.ALL:
                touched = sorted(PROTECTED_PRESET_KEYS & set(presets.ALL[name][1]))
                if touched:
                    raise PermissionError(f'That preset changes "{touched[0]}", so only the person can pick it.')
            res = api.call(self.app, "preset", {"name": name}, level=2, by="rigmesh")
            return {"ok": True, "result": _sanitize_value(res)}
        raise ValueError(f"unsupported op: {op}")

    def _handle_frame(self, conn: socket.socket, prefix: bytes) -> bool:
        try:
            if prefix[:4] != RM01_MAGIC:
                _send_frame(conn, {"error": "invalid RM01 magic"})
                return False
            h_len, p_len = struct.unpack(">II", prefix[4:12])
            if h_len <= 0 or h_len > MAX_HEADER_BYTES or p_len > MAX_PAYLOAD_BYTES:
                _send_frame(conn, {"error": "RM01 frame size out of bounds"})
                return False
            hdr = json.loads(_recv_exact(conn, h_len).decode("utf-8"))
            if not isinstance(hdr, dict):
                _send_frame(conn, {"error": "RM01 header must be a JSON object"})
                return False
            if p_len:
                _recv_exact(conn, p_len)
        except (OSError, ValueError, UnicodeDecodeError):
            return False

        tok = hdr.get("token")
        if not isinstance(tok, str) or not secrets.compare_digest(tok.encode("utf-8"), self._token.encode("utf-8")):
            _send_frame(conn, {"error": "unauthorized"})
            return True

        op = str(hdr.get("op", ""))
        try:
            reply = self._dispatch(op, hdr)
        except (ValueError, PermissionError, RuntimeError) as e:
            _send_frame(conn, {"error": str(e)[:200]})
            return True
        _send_frame(conn, reply)
        return True
