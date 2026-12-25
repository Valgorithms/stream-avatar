"""Offline tests for streamavatar/rigmesh_control.py."""
from __future__ import annotations

import json
import pytest

from streamavatar import rigmesh_bridge
from streamavatar.config import ConfigError, DEFAULTS, Config, merge
from streamavatar.metrics import Metrics
from streamavatar.performer import Performer
from streamavatar.rigmesh_control import RigmeshControlServer


class _FakeApp:
    def __init__(self, tmp_path) -> None:
        self.cfg = Config(str(tmp_path / "settings.json"))
        self.metrics = Metrics()
        self.performer = Performer()
        self.applied: list[dict] = []

    def change(self, d, who="you"):
        self.applied.append({"d": d, "who": who})
        self.cfg.change(d, who)
        return {"config": self.cfg.data}

    def preset(self, name, who="you"):
        from streamavatar import presets

        if name not in presets.ALL:
            raise ValueError(f"Unknown preset: {name}")
        if who != "you" and presets.ALL[name][1].get("link", {}).get("on"):
            raise PermissionError("That preset lets other computers join, so only the person at the control page can pick it.")
        self.change(presets.ALL[name][1], who)
        return {"preset": name}

    def status(self):
        return {
            "computer": {"cores": 8, "system": "win32"},
            "plugins": {"subtitles": {"on": False, "last": "secret spoken words"}},
            "chat": {"on": False, "code": "PAIR-1234"},
            "sound": {"input": "rtsp://user:pass@127.0.0.1/audio", "state": "ok"},
            "raw_frame": b"secret-pixels",
            "token": "should-never-leak",
            "rigmesh": {"on": True, "control": {"on": True, "running": True, "port": 12345}},
        }

    def diagnose(self):
        return {"findings": [{"level": "ok", "problem": "none", "suggestion": ""}]}

    def chip(self):
        return {"first_choice": "CPU", "measured": []}


def test_control_server_refuses_non_loopback_and_empty_token(tmp_path) -> None:
    app = _FakeApp(tmp_path)
    with pytest.raises(ValueError, match="loopback"):
        RigmeshControlServer(app, "tok", host="0.0.0.0")
    with pytest.raises(ValueError, match="token"):
        RigmeshControlServer(app, "", host="127.0.0.1")


def test_control_server_auth_and_read_ops_are_sanitized(tmp_path) -> None:
    app = _FakeApp(tmp_path)
    token = "ctrl-secret-tok-123"
    with RigmeshControlServer(app, token, host="127.0.0.1", port=0) as srv:
        with rigmesh_bridge.PersistentRm01Client("127.0.0.1", srv.port, "wrong-tok", timeout=2.0) as bad:
            with pytest.raises(RuntimeError, match="unauthorized"):
                bad.request("avatar.status")

        with rigmesh_bridge.PersistentRm01Client("127.0.0.1", srv.port, token, timeout=2.0) as good:
            st_hdr = dict(good.request("avatar.status").header)
            assert st_hdr["ok"] is True
            dumped = json.dumps(st_hdr)
            assert token not in dumped
            assert "should-never-leak" not in dumped
            assert "secret spoken words" not in dumped
            assert "PAIR-1234" not in dumped
            assert "user:pass" not in dumped
            assert st_hdr["status"]["raw_frame"] is None

            diag = dict(good.request("avatar.diagnose").header)
            assert diag["ok"] is True
            assert diag["diagnose"]["findings"][0]["level"] == "ok"

            chip = dict(good.request("avatar.chip").header)
            assert chip["ok"] is True
            assert chip["chip"]["first_choice"] == "CPU"

        assert token not in json.dumps(srv.status())


def test_control_server_move_stop_and_preset_guards(tmp_path) -> None:
    app = _FakeApp(tmp_path)
    token = "ctrl-move-tok-456"
    with RigmeshControlServer(app, token, host="127.0.0.1", port=0) as srv:
        with rigmesh_bridge.PersistentRm01Client("127.0.0.1", srv.port, token, timeout=2.0) as client:
            # control.on is False by default -> move is refused.
            with pytest.raises(RuntimeError, match="Outside control is off"):
                client.request("avatar.move", {"command": "gesture wave"})

            # avatar.stop ALWAYS succeeds even when control.on is False.
            stop_res = dict(client.request("avatar.stop").header)
            assert stop_res["ok"] is True
            assert stop_res["stopped"] is True
            assert app.performer.halted is True

            # Enabling control.on alone does not override the halt.
            app.cfg.change({"control": {"on": True}}, "you")
            with pytest.raises(RuntimeError, match="stopped outside control"):
                client.request("avatar.move", {"command": "gesture wave"})

            # Once person allows control again, avatar.move works.
            app.performer.halt(False)
            mv = dict(client.request("avatar.move", {"command": "gesture wave", "mode": "once"}).header)
            assert mv["ok"] is True
            assert "gesture" in app.performer.moves
            assert app.performer.moves["gesture"]["by"] == "rigmesh"

            # avatar.stop halts and clears rigmesh moves.
            stop2 = dict(client.request("avatar.stop").header)
            assert stop2["ok"] is True and stop2["stopped"] is True
            assert "gesture" not in app.performer.moves

            # avatar.preset allows safe presets and blocks link-enabling presets.
            ok_preset = dict(client.request("avatar.preset", {"name": "desk"}).header)
            assert ok_preset["ok"] is True
            assert app.cfg["framing"] == "half"
            with pytest.raises(RuntimeError, match="only the person"):
                client.request("avatar.preset", {"name": "vrchat_and_laptop"})
            assert app.cfg["link"]["on"] is False


def test_config_rigmesh_control_port_validation() -> None:
    assert DEFAULTS["rigmesh"]["control"] is False
    assert DEFAULTS["rigmesh"]["control_port"] == 0
    assert merge(DEFAULTS, {"rigmesh": {"control": True, "control_port": 0}})["rigmesh"]["control_port"] == 0
    assert merge(DEFAULTS, {"rigmesh": {"control": True, "control_port": 1024}})["rigmesh"]["control_port"] == 1024
    assert merge(DEFAULTS, {"rigmesh": {"control": True, "control_port": 65535}})["rigmesh"]["control_port"] == 65535
    for bad in (1, 80, 1023, -1, 65536):
        with pytest.raises(ConfigError):
            merge(DEFAULTS, {"rigmesh": {"control_port": bad}})
