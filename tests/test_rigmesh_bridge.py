"""Offline tests for the optional rigmesh submodule bridge."""
from __future__ import annotations

import json
import socket
import struct
import threading

import numpy as np
import pytest

from streamavatar import rigmesh_bridge
from streamavatar.detect import Body, HandTracker
from streamavatar.metrics import Metrics
from streamavatar.picture import Picture


def _recv_exact(conn: socket.socket, count: int) -> bytes:
    buf = bytearray()
    while len(buf) < count:
        chunk = conn.recv(count - len(buf))
        if not chunk:
            raise ConnectionError("connection closed early")
        buf.extend(chunk)
    return bytes(buf)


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


def _start_hand_mock_ipc(expected_token: str, handler) -> tuple[socket.socket, int, list[str]]:
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(8)
    port = srv.getsockname()[1]
    seen_workloads: list[str] = []

    def serve() -> None:
        while True:
            try:
                conn, _ = srv.accept()
            except OSError:
                return
            with conn:
                try:
                    prefix = _recv_exact(conn, 12)
                    if prefix[:4] != b"RM01":
                        continue
                    h_len, p_len = struct.unpack(">II", prefix[4:12])
                    hdr = json.loads(_recv_exact(conn, h_len).decode("utf-8"))
                    payload = _recv_exact(conn, p_len) if p_len else b""
                except (OSError, ValueError):
                    continue
                if hdr.get("token") != expected_token:
                    out_h = json.dumps({"error": "unauthorized"}).encode("utf-8")
                    out_p = b""
                else:
                    wid = str(hdr.get("workload_id", ""))
                    seen_workloads.append(wid)
                    out_p = handler(wid, payload)
                    out_h = json.dumps({"ok": True, "executed_on": "rigmesh"}).encode("utf-8")
                conn.sendall(b"RM01" + struct.pack(">II", len(out_h), len(out_p)) + out_h + out_p)

    threading.Thread(target=serve, daemon=True).start()
    return srv, port, seen_workloads


class _FakeHandModel:
    def __init__(self, score: float = 0.8) -> None:
        self.calls = 0
        self.score = score
        self.path = "fake_hand.tflite"
        self.shape = (1, 224, 224, 3)
        self.device = "CPU"

    def picture(self, crop: np.ndarray):
        self.calls += 1
        lm = np.linspace(0.0, 224.0, 63, dtype=np.float32).reshape(1, 63)
        world = np.linspace(-0.05, 0.05, 63, dtype=np.float32).reshape(1, 63)
        return [lm, np.array([[self.score]], np.float32), np.array([[1.0]], np.float32), world]


def _synthetic_scene() -> tuple[Picture, Body]:
    rgb = np.full((480, 640, 3), 128, dtype=np.uint8)
    b = Body()
    b.pix = np.zeros((33, 3), dtype=np.float32)
    b.pix[13, :2] = (200.0, 320.0)  # left elbow
    b.pix[15, :2] = (260.0, 260.0)  # left wrist
    b.pix[17, :2] = (290.0, 220.0)  # left pinky
    b.pix[19, :2] = (280.0, 210.0)  # left index
    b.world = np.zeros((33, 3), dtype=np.float32)
    b.vis = np.ones(33, dtype=np.float32)
    b.score = 0.99
    return Picture(rgb), b


def _synthetic_hand_outputs(score: float = 0.95):
    lm = np.full((21, 3), 112.0, dtype=np.float32)
    lm[:, 0] = np.linspace(90.0, 140.0, 21, dtype=np.float32)
    lm[:, 1] = np.linspace(150.0, 80.0, 21, dtype=np.float32)
    world = np.linspace(-0.04, 0.04, 63, dtype=np.float32).reshape(1, 63)
    return [lm.reshape(1, 63), np.array([[score]], np.float32), np.array([[0.2]], np.float32), world]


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


def test_hand_crop_and_result_codec_round_trip() -> None:
    crop = np.arange(224 * 224 * 3, dtype=np.uint32).reshape(224, 224, 3).astype(np.uint8)
    raw_crop = rigmesh_bridge.encode_hand_crop(crop)
    assert raw_crop[:4] == rigmesh_bridge.HAND_CROP_MAGIC
    assert np.array_equal(rigmesh_bridge.decode_hand_crop(raw_crop), crop)

    outs = _synthetic_hand_outputs(0.93)
    raw_out = rigmesh_bridge.encode_hand_result(outs)
    assert len(raw_out) == rigmesh_bridge.HAND_OUT_BYTES
    dec = rigmesh_bridge.decode_hand_result(raw_out)
    for got, exp in zip(dec, outs):
        assert got.shape == exp.shape and got.dtype == np.float32
        assert np.allclose(got, exp)

    with pytest.raises(ValueError):
        rigmesh_bridge.encode_hand_crop(np.zeros((224, 224), dtype=np.uint8))
    with pytest.raises(ValueError):
        rigmesh_bridge.decode_hand_crop(b"BAD!" + raw_crop[4:])
    with pytest.raises(ValueError):
        rigmesh_bridge.decode_hand_crop(raw_crop[:-1])
    with pytest.raises(ValueError):
        rigmesh_bridge.decode_hand_result(b"not-a-valid-sao1")
    bad_lm = [outs[0].copy(), outs[1], outs[2], outs[3]]
    bad_lm[0][0, 0] = np.nan
    with pytest.raises(ValueError):
        rigmesh_bridge.encode_hand_result(bad_lm)


def test_hand_tracker_offloads_over_rm01_and_reuses_still_crop() -> None:
    remote_out = _synthetic_hand_outputs(0.95)

    def handle(_wid: str, payload: bytes) -> bytes:
        crop = rigmesh_bridge.decode_hand_crop(payload)
        assert crop.shape == (224, 224, 3) and crop.dtype == np.uint8
        return rigmesh_bridge.encode_hand_result(remote_out)

    srv, port, seen = _start_hand_mock_ipc("tok-hand", handle)
    try:
        client = rigmesh_bridge.create_client("127.0.0.1", port, "tok-hand", timeout=2.0)
        assert client is not None
        local = _FakeHandModel(score=0.61)
        metrics = Metrics()
        ht = HandTracker("left", local, rigmesh=client, metrics=metrics)
        pic, body = _synthetic_scene()

        h1 = ht.track(pic, body)
        assert h1 is not None and h1.score == pytest.approx(0.95)
        assert local.calls == 0
        assert ht.model.remote_runs == 1
        assert ht.model.last_executed_on == "rigmesh"
        assert metrics.counts["hand done on rigmesh"] == 1
        assert seen == [rigmesh_bridge.HAND_WORKLOAD_ID]

        # Identical crop triggers HandTracker._old() reuse with zero extra IPC calls.
        h2 = ht.track(pic, body)
        assert h2 is h1
        assert ht.model.remote_runs == 1
        assert local.calls == 0
    finally:
        srv.close()


def test_hand_tracker_falls_back_on_auth_corrupt_and_cooldown() -> None:
    srv, port, seen = _start_hand_mock_ipc("tok-real", lambda _wid, _p: b"not-a-valid-sao1")
    try:
        pic, _ = _synthetic_scene()
        crop = np.zeros((224, 224, 3), dtype=np.uint8)

        # Auth rejection -> immediate local fallback + cooldown skips subsequent IPC.
        bad_client = rigmesh_bridge.create_client("127.0.0.1", port, "wrong", timeout=2.0)
        local_auth = _FakeHandModel(score=0.77)
        metrics_auth = Metrics()
        wrapped_auth = rigmesh_bridge.wrap_hand_model(local_auth, bad_client, metrics=metrics_auth, cooldown_s=60.0)
        out1 = wrapped_auth.picture(crop)
        assert float(out1[1].ravel()[0]) == pytest.approx(0.77)
        assert wrapped_auth.fallback_runs == 1
        assert metrics_auth.counts["hand fallback from rigmesh"] == 1
        out2 = wrapped_auth.picture(crop)
        assert float(out2[1].ravel()[0]) == pytest.approx(0.77)
        assert local_auth.calls == 2
        assert wrapped_auth.fallback_runs == 2
        assert seen == []

        # Corrupt SAO1 payload -> immediate local fallback without raising.
        good_client = rigmesh_bridge.create_client("127.0.0.1", port, "tok-real", timeout=2.0)
        local_bad = _FakeHandModel(score=0.82)
        metrics_bad = Metrics()
        wrapped_bad = rigmesh_bridge.wrap_hand_model(local_bad, good_client, metrics=metrics_bad, cooldown_s=60.0)
        out3 = wrapped_bad.picture(crop)
        assert float(out3[1].ravel()[0]) == pytest.approx(0.82)
        assert local_bad.calls == 1
        assert wrapped_bad.fallback_runs == 1
        assert metrics_bad.counts["hand fallback from rigmesh"] == 1
        assert seen == [rigmesh_bridge.HAND_WORKLOAD_ID]
    finally:
        srv.close()


def test_rigmesh_hand_server_loopback_only() -> None:
    from streamavatar.rigmesh_worker import HandWorkloadHandler, RigmeshHandServer

    handler = HandWorkloadHandler(model=_FakeHandModel(0.9))
    with pytest.raises(ValueError):
        RigmeshHandServer(handler, "tok", host="0.0.0.0")
    with pytest.raises(ValueError):
        RigmeshHandServer(handler, "")


def test_rigmesh_hand_server_status_auth_and_unsupported_workload() -> None:
    from streamavatar.rigmesh_worker import HandWorkloadHandler, RigmeshHandServer

    handler = HandWorkloadHandler(model=_FakeHandModel(0.91))
    with RigmeshHandServer(handler, "secret-tok", host="127.0.0.1", port=0) as srv:
        good = rigmesh_bridge.create_client("127.0.0.1", srv.port, "secret-tok", timeout=2.0)
        bad = rigmesh_bridge.create_client("127.0.0.1", srv.port, "wrong", timeout=2.0)
        assert good is not None and bad is not None

        st = good.status()
        assert st["ok"] is True
        assert st["workload_id"] == rigmesh_bridge.HAND_WORKLOAD_ID
        assert st["device"] == "CPU"
        assert st["runs"] == 0

        with pytest.raises(RuntimeError, match="unauthorized"):
            bad.status()
        with pytest.raises(RuntimeError, match="unsupported workload"):
            good.request("run", {"workload_id": "unknown.v1"}, b"")

        local = _FakeHandModel(0.55)
        wrapped = rigmesh_bridge.wrap_hand_model(local, good, workload_id="unknown.v1", cooldown_s=0.0)
        out = wrapped.picture(np.zeros((224, 224, 3), dtype=np.uint8))
        assert float(out[1].ravel()[0]) == pytest.approx(0.55)
        assert local.calls == 1
        assert wrapped.fallback_runs == 1


def test_hand_tracker_end_to_end_with_real_hand_model_over_rm01() -> None:
    from streamavatar import models
    from streamavatar.rigmesh_worker import HandWorkloadHandler, RigmeshHandServer
    from streamavatar.runtime import Model

    real_model = Model(models.path("hand", "hand_landmarks_detector.tflite"), None, "CPU", 1)
    rng = np.random.default_rng(123)
    crop = rng.integers(0, 255, size=(224, 224, 3), dtype=np.uint8)
    expected = real_model.picture(crop)

    handler = HandWorkloadHandler(model=real_model)
    with RigmeshHandServer(handler, "real-tok", host="127.0.0.1", port=0) as srv:
        client = rigmesh_bridge.create_client("127.0.0.1", srv.port, "real-tok", timeout=5.0)
        assert client is not None
        never_called = _FakeHandModel(score=0.11)
        metrics = Metrics()
        wrapped = rigmesh_bridge.wrap_hand_model(never_called, client, metrics=metrics)
        got = wrapped.picture(crop)

        assert never_called.calls == 0
        assert wrapped.remote_runs == 1
        assert wrapped.last_executed_on == "rigmesh:CPU"
        assert handler.runs == 1
        assert metrics.counts["hand done on rigmesh"] == 1
        for a, b in zip(got, expected):
            assert np.allclose(a, b, atol=1e-5)


def test_hand_crop_jpeg_saj1_round_trip() -> None:
    yy, xx = np.mgrid[0:224, 0:224]
    crop = np.stack([xx % 256, yy % 256, ((xx + yy) // 2) % 256], axis=-1).astype(np.uint8)
    raw_sah1 = rigmesh_bridge.encode_hand_crop(crop)
    raw_saj1 = rigmesh_bridge.encode_hand_crop(crop, jpeg_quality=90)
    assert raw_saj1[:4] == rigmesh_bridge.HAND_JPEG_MAGIC
    assert len(raw_saj1) < 40_000 < len(raw_sah1)
    dec = rigmesh_bridge.decode_hand_crop(raw_saj1)
    assert dec.shape == (224, 224, 3) and dec.dtype == np.uint8
    assert float(np.abs(dec.astype(float) - crop.astype(float)).mean()) < 3.0
    with pytest.raises(ValueError):
        rigmesh_bridge.decode_hand_crop(rigmesh_bridge.HAND_JPEG_MAGIC + b"not-a-jpeg")
    with pytest.raises(ValueError):
        rigmesh_bridge.encode_hand_crop(crop, jpeg_quality=0)


def test_persistent_client_reuses_connection_and_supports_concurrency() -> None:
    from streamavatar.rigmesh_worker import HandWorkloadHandler, RigmeshHandServer

    handler = HandWorkloadHandler(model=_FakeHandModel(0.88))
    crop = np.zeros((224, 224, 3), dtype=np.uint8)
    with RigmeshHandServer(handler, "keep-tok", host="127.0.0.1", port=0) as srv:
        with rigmesh_bridge.PersistentRm01Client("127.0.0.1", srv.port, "keep-tok", timeout=2.0) as client:
            wrapped = rigmesh_bridge.wrap_hand_model(_FakeHandModel(0.1), client)
            for _ in range(5):
                out = wrapped.picture(crop)
                assert float(out[1].ravel()[0]) == pytest.approx(0.88)
            assert srv.connections_accepted == 1
            assert client.connects == 1
            assert handler.runs == 5

        errors: list[Exception] = []

        def run_hand() -> None:
            try:
                with rigmesh_bridge.PersistentRm01Client("127.0.0.1", srv.port, "keep-tok", timeout=2.0) as c:
                    w = rigmesh_bridge.wrap_hand_model(_FakeHandModel(0.1), c)
                    for _ in range(5):
                        out = w.picture(crop)
                        assert float(out[1].ravel()[0]) == pytest.approx(0.88)
            except Exception as exc:
                errors.append(exc)

        t1 = threading.Thread(target=run_hand)
        t2 = threading.Thread(target=run_hand)
        t1.start()
        t2.start()
        t1.join(timeout=5.0)
        t2.join(timeout=5.0)
        assert not errors
        assert handler.runs == 15


def test_persistent_client_reconnects_against_oneshot_server() -> None:
    remote_out = _synthetic_hand_outputs(0.94)
    srv, port, seen = _start_hand_mock_ipc("one-tok", lambda _wid, _p: rigmesh_bridge.encode_hand_result(remote_out))
    try:
        local = _FakeHandModel(score=0.22)
        crop = np.zeros((224, 224, 3), dtype=np.uint8)
        with rigmesh_bridge.PersistentRm01Client("127.0.0.1", port, "one-tok", timeout=2.0) as client:
            wrapped = rigmesh_bridge.wrap_hand_model(local, client)
            for _ in range(3):
                out = wrapped.picture(crop)
                assert float(out[1].ravel()[0]) == pytest.approx(0.94)
            assert wrapped.remote_runs == 3
            assert local.calls == 0
            assert client.connects == 3
            assert len(seen) == 3
    finally:
        srv.close()


def test_real_hand_model_jpeg_saj1_parity() -> None:
    from streamavatar import models
    from streamavatar.rigmesh_worker import HandWorkloadHandler, RigmeshHandServer
    from streamavatar.runtime import Model

    real_model = Model(models.path("hand", "hand_landmarks_detector.tflite"), None, "CPU", 1)
    yy, xx = np.mgrid[0:224, 0:224]
    crop = np.stack([xx % 256, yy % 256, ((xx ^ yy) % 256)], axis=-1).astype(np.uint8)
    expected = real_model.picture(crop)

    with RigmeshHandServer(HandWorkloadHandler(model=real_model), "jpg-tok", host="127.0.0.1", port=0) as srv:
        with rigmesh_bridge.PersistentRm01Client("127.0.0.1", srv.port, "jpg-tok", timeout=5.0) as client:
            never_called = _FakeHandModel(score=0.11)
            wrapped = rigmesh_bridge.wrap_hand_model(never_called, client, jpeg_quality=92)
            got = wrapped.picture(crop)
            assert never_called.calls == 0
            assert wrapped.remote_runs == 1
            assert abs(float(got[1].ravel()[0]) - float(expected[1].ravel()[0])) < 0.05


def test_hand_jpeg_quality_env(monkeypatch) -> None:
    monkeypatch.delenv("RIGMESH_HAND_JPEG", raising=False)
    assert rigmesh_bridge.hand_jpeg_quality() is None
    monkeypatch.setenv("RIGMESH_HAND_JPEG", "90")
    assert rigmesh_bridge.hand_jpeg_quality() == 90
    for bad in ("0", "101", "-5", "bad", ""):
        monkeypatch.setenv("RIGMESH_HAND_JPEG", bad)
        assert rigmesh_bridge.hand_jpeg_quality() is None


def test_hand_tracker_honors_rigmesh_hand_jpeg_env(monkeypatch) -> None:
    monkeypatch.setenv("RIGMESH_HAND_JPEG", "88")
    client = rigmesh_bridge.PersistentRm01Client("127.0.0.1", 50000, "tok")
    ht = HandTracker("left", _FakeHandModel(), rigmesh=client)
    assert ht.model.jpeg_quality == 88
    ht_override = HandTracker("right", _FakeHandModel(), rigmesh=client, jpeg_quality=95)
    assert ht_override.model.jpeg_quality == 95


class _FakePoseModel:
    def __init__(self, include_heatmap: bool = True, flag: float = 0.92) -> None:
        self.calls = 0
        self.include_heatmap = include_heatmap
        self.flag = flag
        self.path = "fake_pose.tflite"
        self.shape = (1, 256, 256, 3)
        self.device = "CPU"

    def picture(self, crop: np.ndarray):
        self.calls += 1
        ld = np.zeros((39, 5), dtype=np.float32)
        ld[:, 0] = np.linspace(40.0, 200.0, 39, dtype=np.float32)
        ld[:, 1] = np.linspace(30.0, 210.0, 39, dtype=np.float32)
        ld[:, 2] = 0.5
        ld[:, 3] = 2.0
        ld[:, 4] = 2.0
        flag = np.array([[self.flag]], dtype=np.float32)
        world = np.linspace(-0.4, 0.4, 117, dtype=np.float32).reshape(1, 117)
        if not self.include_heatmap:
            return [ld.reshape(1, 195), flag, world]
        heat = np.full((1, 64, 64, 39), -4.0, dtype=np.float32)
        # Put a strong peak slightly shifted (+2 px) from each coarse point.
        for i in range(39):
            cx = int(np.clip(np.trunc(ld[i, 0] / 4), 1, 62))
            cy = int(np.clip(np.trunc(ld[i, 1] / 4), 1, 62))
            heat[0, cy, cx, i] = 4.0
            if cx + 1 < 64:
                heat[0, cy, cx + 1, i] = 3.0
        return [ld.reshape(1, 195), flag, heat, world]


class _FakeFaceModel:
    def __init__(self, score: float = 1.5) -> None:
        self.calls = 0
        self.score = score
        self.path = "fake_face.tflite"
        self.shape = (1, 256, 256, 3)
        self.device = "CPU"

    def picture(self, crop: np.ndarray):
        self.calls += 1
        lm = np.linspace(10.0, 240.0, 1434, dtype=np.float32).reshape(1, 1434)
        score = np.array([[[[self.score]]]], dtype=np.float32)
        return [lm, score]


def test_pose_codec_and_remote_refine_parity() -> None:
    from streamavatar.detect import _refine
    from streamavatar.rigmesh_worker import PoseWorkloadHandler

    yy, xx = np.mgrid[0:256, 0:256]
    crop = np.stack([xx % 256, yy % 256, ((xx + yy) // 2) % 256], axis=-1).astype(np.uint8)
    raw_sap1 = rigmesh_bridge.encode_crop(rigmesh_bridge.POSE_CROP_MAGIC, crop)
    assert raw_sap1[:4] == rigmesh_bridge.POSE_CROP_MAGIC
    assert np.array_equal(rigmesh_bridge.decode_crop(raw_sap1, rigmesh_bridge.POSE_CROP_MAGIC), crop)

    raw_saj1 = rigmesh_bridge.encode_crop(rigmesh_bridge.POSE_CROP_MAGIC, crop, jpeg_quality=90)
    assert raw_saj1[:4] == rigmesh_bridge.CROP_JPEG_MAGIC
    dec_jpg = rigmesh_bridge.decode_crop(raw_saj1, rigmesh_bridge.POSE_CROP_MAGIC)
    assert dec_jpg.shape == (256, 256, 3) and dec_jpg.dtype == np.uint8

    with pytest.raises(ValueError):
        rigmesh_bridge.decode_crop(b"SAH1" + raw_sap1[4:], rigmesh_bridge.POSE_CROP_MAGIC)

    fake_pose = _FakePoseModel(include_heatmap=True, flag=0.96)
    raw_outs = fake_pose.picture(crop)
    expected_ld = raw_outs[0].reshape(39, 5).copy()
    expected_ld[:, :2] = _refine(expected_ld[:, :2], raw_outs[2][0])

    handler = PoseWorkloadHandler(model=fake_pose)
    encoded = handler(rigmesh_bridge.POSE_WORKLOAD_ID, raw_sap1)
    assert encoded[:4] == rigmesh_bridge.POSE_OUT_MAGIC
    assert len(encoded) == rigmesh_bridge.POSE_OUT_BYTES

    decoded = rigmesh_bridge.decode_pose_result(encoded)
    assert len(decoded) == 3  # pre-refined: heatmaps never cross the network
    assert decoded[0].shape == (1, 195) and decoded[1].shape == (1, 1) and decoded[2].shape == (1, 117)
    assert np.allclose(decoded[0].reshape(39, 5), expected_ld, atol=1e-5)
    assert float(decoded[1].ravel()[0]) == pytest.approx(0.96)
    assert np.allclose(decoded[2], raw_outs[3], atol=1e-5)

    with pytest.raises(ValueError):
        rigmesh_bridge.encode_pose_result(raw_outs)  # 4-tensor unrefined rejected
    with pytest.raises(ValueError):
        rigmesh_bridge.decode_pose_result(b"SAR1short")


def test_face_codec_and_handler() -> None:
    from streamavatar.rigmesh_worker import FaceWorkloadHandler

    yy, xx = np.mgrid[0:256, 0:256]
    crop = np.stack([xx % 256, yy % 256, ((xx ^ yy) % 256)], axis=-1).astype(np.uint8)
    raw_saf1 = rigmesh_bridge.encode_crop(rigmesh_bridge.FACE_CROP_MAGIC, crop)
    assert raw_saf1[:4] == rigmesh_bridge.FACE_CROP_MAGIC
    assert np.array_equal(rigmesh_bridge.decode_crop(raw_saf1, rigmesh_bridge.FACE_CROP_MAGIC), crop)

    raw_saj1 = rigmesh_bridge.encode_crop(rigmesh_bridge.FACE_CROP_MAGIC, crop, jpeg_quality=88)
    assert raw_saj1[:4] == rigmesh_bridge.CROP_JPEG_MAGIC
    dec_jpg = rigmesh_bridge.decode_crop(raw_saj1, rigmesh_bridge.FACE_CROP_MAGIC)
    assert dec_jpg.shape == (256, 256, 3)

    fake_face = _FakeFaceModel(score=2.25)
    expected = fake_face.picture(crop)
    handler = FaceWorkloadHandler(model=fake_face)
    encoded = handler(rigmesh_bridge.FACE_WORKLOAD_ID, raw_saf1)
    assert encoded[:4] == rigmesh_bridge.FACE_OUT_MAGIC
    assert len(encoded) == rigmesh_bridge.FACE_OUT_BYTES

    decoded = rigmesh_bridge.decode_face_result(encoded)
    assert decoded[0].size == 1434 and decoded[0].shape == (1, 1434)
    assert decoded[1].ndim == 4 and decoded[1].size == 1 and decoded[1].shape == (1, 1, 1, 1)
    assert np.allclose(decoded[0], expected[0], atol=1e-5)
    assert float(decoded[1].ravel()[0]) == pytest.approx(2.25)

    with pytest.raises(ValueError):
        rigmesh_bridge.decode_face_result(b"SAO2short")


def test_multi_workload_handler_and_server() -> None:
    from streamavatar.rigmesh_worker import (
        FaceWorkloadHandler,
        HandWorkloadHandler,
        MultiWorkloadHandler,
        PoseWorkloadHandler,
        RigmeshWorkerServer,
    )

    multi = MultiWorkloadHandler(
        handlers={
            rigmesh_bridge.POSE_WORKLOAD_ID: PoseWorkloadHandler(model=_FakePoseModel(True, 0.93)),
            rigmesh_bridge.FACE_WORKLOAD_ID: FaceWorkloadHandler(model=_FakeFaceModel(2.0)),
            rigmesh_bridge.HAND_WORKLOAD_ID: HandWorkloadHandler(model=_FakeHandModel(0.87)),
        }
    )
    with pytest.raises(ValueError):
        RigmeshWorkerServer(multi, "tok", host="0.0.0.0")
    with pytest.raises(ValueError):
        RigmeshWorkerServer(multi, "")

    with RigmeshWorkerServer(multi, "multi-tok", host="127.0.0.1", port=0) as srv:
        with rigmesh_bridge.PersistentRm01Client("127.0.0.1", srv.port, "multi-tok", timeout=2.0) as client:
            st = client.status()
            assert st["ok"] is True
            assert st["workloads"] == sorted(rigmesh_bridge.WORKLOAD_IDS.values())
            assert st["runs"] == 0

            pose_w = rigmesh_bridge.wrap_model("pose", _FakePoseModel(True, 0.1), client, jpeg_quality=90)
            face_w = rigmesh_bridge.wrap_model("face", _FakeFaceModel(0.1), client, jpeg_quality=90)
            hand_w = rigmesh_bridge.wrap_model("hand", _FakeHandModel(0.1), client, jpeg_quality=90)

            p_out = pose_w.picture(np.zeros((256, 256, 3), dtype=np.uint8))
            f_out = face_w.picture(np.zeros((256, 256, 3), dtype=np.uint8))
            h_out = hand_w.picture(np.zeros((224, 224, 3), dtype=np.uint8))

            assert len(p_out) == 3 and float(p_out[1].ravel()[0]) == pytest.approx(0.93)
            assert f_out[0].size == 1434 and float(f_out[1].ravel()[0]) == pytest.approx(2.0)
            assert float(h_out[1].ravel()[0]) == pytest.approx(0.87)
            assert srv.connections_accepted == 1
            assert client.connects == 1

            st2 = client.status()
            assert st2["runs"] == 3
            assert st2["runs_by_workload"][rigmesh_bridge.POSE_WORKLOAD_ID] == 1
            assert st2["runs_by_workload"][rigmesh_bridge.FACE_WORKLOAD_ID] == 1
            assert st2["runs_by_workload"][rigmesh_bridge.HAND_WORKLOAD_ID] == 1

            with pytest.raises(RuntimeError, match="unsupported workload"):
                client.request("run", {"workload_id": "bad.v1"}, b"")


def test_ipc_state_dir_auto_discovery(tmp_path, monkeypatch) -> None:
    from streamavatar.rigmesh_worker import HandWorkloadHandler, RigmeshWorkerServer

    token = "a" * 64
    monkeypatch.delenv("RIGMESH_STATE_DIR", raising=False)
    monkeypatch.delenv("RIGMESH_IPC_PORT", raising=False)
    monkeypatch.delenv("RIGMESH_IPC_TOKEN", raising=False)

    with RigmeshWorkerServer(HandWorkloadHandler(model=_FakeHandModel(0.86)), token, host="127.0.0.1", port=0) as srv:
        state_dir = tmp_path / "rigmesh-state"
        state_dir.mkdir()
        (state_dir / "ipc-token").write_text(token, encoding="utf-8")
        (state_dir / "ipc.json").write_text(
            json.dumps(
                {
                    "schema": "rigmesh.ipc.v1",
                    "host": "127.0.0.1",
                    "port": srv.port,
                    "pid": 12345,
                    "php_version": "8.4.0",
                    "started_unix": 1700000000,
                    "token_file": "ipc-token",
                }
            ),
            encoding="utf-8",
        )

        # Explicit cfg state_dir
        c1 = rigmesh_bridge.create_rigmesh_client({"on": True, "state_dir": str(state_dir), "timeout_ms": 500})
        assert c1 is not None
        with c1:
            assert c1.status()["ok"] is True

        # RIGMESH_STATE_DIR env var
        monkeypatch.setenv("RIGMESH_STATE_DIR", str(state_dir))
        c2 = rigmesh_bridge.create_rigmesh_client()
        assert c2 is not None
        with c2:
            assert c2.status()["ok"] is True

        # Disabled cfg returns None even if env var is set
        assert rigmesh_bridge.create_rigmesh_client({"on": False, "state_dir": str(state_dir)}) is None

        # Invalid ipc.json falls back cleanly to None
        bad_dir = tmp_path / "bad-state"
        bad_dir.mkdir()
        (bad_dir / "ipc.json").write_text("{bad json", encoding="utf-8")
        assert rigmesh_bridge.create_rigmesh_client({"on": True, "state_dir": str(bad_dir)}) is None

        # Fallback to RIGMESH_IPC_PORT / RIGMESH_IPC_TOKEN
        monkeypatch.delenv("RIGMESH_STATE_DIR", raising=False)
        monkeypatch.setenv("RIGMESH_IPC_PORT", str(srv.port))
        monkeypatch.setenv("RIGMESH_IPC_TOKEN", token)
        c3 = rigmesh_bridge.create_rigmesh_client()
        assert c3 is not None
        with c3:
            assert c3.status()["ok"] is True


def test_latency_budget_fallback_cooldown_and_sanitized_status() -> None:
    import time as _time

    class _SlowClient:
        def __init__(self, delay_s: float) -> None:
            self.delay_s = delay_s
            self.calls = 0

        def run_with_fallback(self, workload_id, payload, local_fallback):
            self.calls += 1
            _time.sleep(self.delay_s)
            return rigmesh_bridge.encode_hand_result(_synthetic_hand_outputs(0.91)), "rigmesh:CPU"

    local = _FakeHandModel(score=0.55)
    slow = _SlowClient(delay_s=0.04)
    wrapped = rigmesh_bridge.wrap_hand_model(local, slow, cooldown_s=60.0, max_ms=10.0)
    crop = np.zeros((224, 224, 3), dtype=np.uint8)

    out1 = wrapped.picture(crop)
    assert float(out1[1].ravel()[0]) == pytest.approx(0.91)
    assert wrapped.remote_runs == 1
    assert wrapped.ema_ms is not None and wrapped.ema_ms > 10.0

    # Exceeded latency budget -> cooldown triggers immediate local fallback.
    out2 = wrapped.picture(crop)
    assert float(out2[1].ravel()[0]) == pytest.approx(0.55)
    assert slow.calls == 1
    assert local.calls == 1
    assert wrapped.fallback_runs == 1

    st = wrapped.status()
    assert st["cooling_down"] is True
    assert st["workload_id"] == rigmesh_bridge.HAND_WORKLOAD_ID
    assert "token" not in st and "host" not in st and "port" not in st


def test_tracker_no_double_wrapping_with_helper_and_rigmesh() -> None:
    from streamavatar.runtime import Shared
    from streamavatar.tracker import Tracker

    client = rigmesh_bridge.PersistentRm01Client("127.0.0.1", 50000, "secret-token")
    helper = lambda kind: None
    cfg = {"device": "CPU", "model": "lite", "face": True, "hands": True}

    t_all = Tracker(
        source=None,
        cfg=cfg,
        metrics=Metrics(),
        on_motion=lambda *_: None,
        helper=helper,
        rigmesh=client,
        rigmesh_cfg={"on": True, "workloads": "all", "jpeg_quality": 90, "timeout_ms": 250},
    )
    try:
        assert isinstance(t_all.pose.marks, rigmesh_bridge.RigmeshModel)
        assert not isinstance(t_all.pose.marks.local, Shared)
        assert isinstance(t_all.face.marks, rigmesh_bridge.RigmeshModel)
        assert not isinstance(t_all.face.marks.local, Shared)
        for h in t_all.hands.values():
            assert isinstance(h.model, rigmesh_bridge.RigmeshHandModel)
            assert not isinstance(h.model.local, Shared)

        # Also check _swap(everything=True) does not double-wrap.
        t_all._swap(everything=True)
        assert isinstance(t_all.pose.marks, rigmesh_bridge.RigmeshModel)
        assert not isinstance(t_all.pose.marks.local, Shared)
        assert isinstance(t_all.face.marks, rigmesh_bridge.RigmeshModel)
        assert not isinstance(t_all.face.marks.local, Shared)
        for h in t_all.hands.values():
            assert isinstance(h.model, rigmesh_bridge.RigmeshHandModel)
            assert not isinstance(h.model.local, Shared)

        st = t_all.rigmesh_status()
        assert len(st) == 4
        assert "secret-token" not in json.dumps(st)
    finally:
        t_all.pool.shutdown(wait=False)

    t_hand = Tracker(
        source=None,
        cfg=cfg,
        metrics=Metrics(),
        on_motion=lambda *_: None,
        helper=helper,
        rigmesh=client,
        rigmesh_cfg={"on": True, "workloads": "hand", "jpeg_quality": 0, "timeout_ms": 250},
    )
    try:
        assert isinstance(t_hand.pose.marks, Shared)
        assert isinstance(t_hand.face.marks, Shared)
        for h in t_hand.hands.values():
            assert isinstance(h.model, rigmesh_bridge.RigmeshHandModel)
            assert not isinstance(h.model.local, Shared)
            assert h.model.jpeg_quality is None
    finally:
        t_hand.pool.shutdown(wait=False)


def test_config_rigmesh_validation_and_api_guard() -> None:
    from streamavatar import api
    from streamavatar.config import ConfigError, DEFAULTS, merge

    assert DEFAULTS["rigmesh"] == {
        "on": False,
        "state_dir": "",
        "workloads": "all",
        "jpeg_quality": 90,
        "timeout_ms": 250,
        "control": False,
        "control_port": 0,
    }
    ok = merge(DEFAULTS, {"rigmesh": {"on": True, "workloads": "pose,hand", "jpeg_quality": 0, "timeout_ms": 500}})
    assert ok["rigmesh"]["workloads"] == "pose,hand"
    assert ok["rigmesh"]["jpeg_quality"] == 0

    for bad in (
        {"rigmesh": {"workloads": "invalid"}},
        {"rigmesh": {"jpeg_quality": -1}},
        {"rigmesh": {"jpeg_quality": 101}},
        {"rigmesh": {"timeout_ms": 9}},
        {"rigmesh": {"timeout_ms": 5001}},
    ):
        with pytest.raises(ConfigError):
            merge(DEFAULTS, bad)

    with pytest.raises(ValueError, match="rigmesh"):
        api._change(None, {"rigmesh": {"on": True}})


def test_enabled_workloads_parser() -> None:
    assert rigmesh_bridge.enabled_workloads("all") == frozenset({"pose", "face", "hand"})
    assert rigmesh_bridge.enabled_workloads("hand") == frozenset({"hand"})
    assert rigmesh_bridge.enabled_workloads("pose,hand") == frozenset({"pose", "hand"})
    assert rigmesh_bridge.enabled_workloads("pose,face,hand") == frozenset({"pose", "face", "hand"})
    assert rigmesh_bridge.enabled_workloads("off") == frozenset()
    assert rigmesh_bridge.enabled_workloads("") == frozenset()
    with pytest.raises(ValueError):
        rigmesh_bridge.enabled_workloads("pose,unknown")


def test_rigmesh_jobs_manifest_schema() -> None:
    import re
    from pathlib import Path

    manifest_path = Path(__file__).resolve().parents[1] / "rigmesh-jobs.json"
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert data["schema"] == "rigmesh.jobs.manifest.v1"
    workloads = data["workloads"]
    assert isinstance(workloads, list) and workloads

    wid_re = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
    flag_re = re.compile(r"^--?[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
    key_re = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")
    seen: set[str] = set()
    for entry in workloads:
        wid = entry["workload_id"]
        assert wid_re.fullmatch(wid)
        assert wid not in seen
        seen.add(wid)
        argv = entry["argv"]
        assert isinstance(argv, list) and argv
        assert all(isinstance(a, str) and a and "\x00" not in a for a in argv)
        assert entry["strict_params"] is True
        timeout = entry["max_timeout_seconds"]
        assert isinstance(timeout, int) and not isinstance(timeout, bool) and 1 <= timeout <= 86_400
        for key, rule in entry["allowed_params"].items():
            assert key_re.fullmatch(key)
            assert flag_re.fullmatch(rule["flag"])
            ptype = rule.get("type", "string")
            assert ptype in ("string", "int", "bool")
            if "enum" in rule:
                assert isinstance(rule["enum"], list) and all(isinstance(v, str) for v in rule["enum"])
            if "pattern" in rule:
                pat = rule["pattern"]
                assert isinstance(pat, str) and pat.startswith("/") and (pat.endswith("/") or pat.endswith("/D"))
                inner = pat[1:-2] if pat.endswith("/D") else pat[1:-1]
                re.compile(inner)
            # Secrets must never be exposed as job CLI parameters.
            assert "token" not in key.lower()
            assert "token" not in rule["flag"].lower()
    assert {"streamavatar.worker", "streamavatar.bench"}.issubset(seen)
