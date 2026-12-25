"""Unit tests for packaging/audit_licenses.py."""
from __future__ import annotations

import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "packaging") not in sys.path:
    sys.path.insert(0, str(ROOT / "packaging"))

import audit_licenses  # noqa: E402


def _make_repo(tmp_path: Path, *, include_all: bool = True) -> Path:
    if include_all:
        (tmp_path / "THIRD_PARTY.md").write_text("# Third party\n", encoding="utf-8")
        (tmp_path / "LICENSE").write_text("MIT\n", encoding="utf-8")
        sample = tmp_path / "streamavatar" / "webroot" / "sample.vrm"
        sample.parent.mkdir(parents=True, exist_ok=True)
        sample.write_bytes(b"vrm")
    return tmp_path


def _clean_av_info() -> dict:
    return {
        "installed": True,
        "version": "19.1.0",
        "library_meta": {
            "libavcodec": {
                "version": [63, 24, 100],
                "license": "LGPL version 2.1 or later",
                "configuration": "--disable-static --enable-shared --enable-mediafoundation --enable-nvenc",
            }
        },
        "libs_dir": "C:/fake/av.libs",
        "dlls": ["avcodec-63.dll", "avformat-63.dll", "avutil-61.dll"],
        "dll_sizes_bytes": {"avcodec-63.dll": 10_000_000},
        "notice_files": ["LICENSE-FFMPEG.txt"],
        "active_codecs": {},
        "h264_maps_to": "h264_mf",
    }


def test_clean_lgpl_environment_passes(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    report = audit_licenses.evaluate_audit(repo_root=repo, av_info=_clean_av_info(), packages=[{"name": "av", "version": "19.1.0", "license": "BSD-3-Clause"}])
    assert report["status"] == "ok"
    assert report["exit_code"] == 0
    assert report["gpl_issues"] == []
    assert report["missing_files"] == []
    assert report["warnings"] == []
    assert "OK" in audit_licenses.format_report(report)


def test_fails_loudly_on_gpl_dlls_and_passes_with_allow_gpl_dev(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    av_info = _clean_av_info()
    av_info["dlls"] = ["avcodec-63.dll", "libx264-165-abc.dll", "libx265-xyz.dll", "libxvidcore.dll", "libfdk-aac-2.dll"]
    av_info["dll_sizes_bytes"]["libx264-165-abc.dll"] = 2_260_000
    av_info["dll_sizes_bytes"]["libx265-xyz.dll"] = 22_470_000
    av_info["active_codecs"] = {"libx264": "libx264", "libx265": "libx265"}
    av_info["h264_maps_to"] = "libx264"
    av_info["notice_files"] = []
    av_info["library_meta"]["libavcodec"]["configuration"] += " --enable-version3 --enable-libx264 --enable-libx265"
    av_info["library_meta"]["libavcodec"]["license"] = "LGPL version 3 or later"

    blocked = audit_licenses.evaluate_audit(repo_root=repo, av_info=av_info, allow_gpl_dev=False)
    assert blocked["status"] == "fail"
    assert blocked["exit_code"] == 1
    joined = "\n".join(blocked["gpl_issues"])
    assert "libx264-165-abc.dll" in joined
    assert "libx265-xyz.dll" in joined
    assert "libxvidcore.dll" in joined
    assert "libfdk-aac-2.dll" in joined
    assert "h264 encoder maps to GPL/nonfree codec: libx264" in joined
    assert any("--enable-version3" in w for w in blocked["warnings"])
    assert any("No license/notice" in w for w in blocked["warnings"])
    assert blocked["remediation"]

    waived = audit_licenses.evaluate_audit(repo_root=repo, av_info=av_info, allow_gpl_dev=True)
    assert waived["status"] == "warn-dev-override"
    assert waived["exit_code"] == 0
    assert len(waived["gpl_issues"]) == len(blocked["gpl_issues"])
    assert "--allow-gpl-dev" in audit_licenses.format_report(waived)


def test_fails_on_gpl_and_nonfree_flags_even_without_dlls(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path)
    av_info = _clean_av_info()
    av_info["library_meta"]["libavcodec"]["configuration"] = "--enable-gpl --enable-nonfree"
    report = audit_licenses.evaluate_audit(repo_root=repo, av_info=av_info, allow_gpl_dev=False)
    assert report["status"] == "fail"
    assert report["exit_code"] == 1
    joined = "\n".join(report["gpl_issues"])
    assert "--enable-gpl" in joined
    assert "--enable-nonfree" in joined


def test_missing_required_repo_files_fail_even_with_allow_gpl_dev(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path, include_all=False)
    report = audit_licenses.evaluate_audit(repo_root=repo, av_info=_clean_av_info(), allow_gpl_dev=True)
    assert report["status"] == "fail"
    assert report["exit_code"] == 1
    assert set(report["missing_files"]) == {"THIRD_PARTY.md", "streamavatar/webroot/sample.vrm", "LICENSE"}


def test_cli_writes_json_report(tmp_path: Path, monkeypatch) -> None:
    repo = _make_repo(tmp_path)
    json_out = tmp_path / "out" / "audit.json"
    monkeypatch.setattr(audit_licenses, "collect_av_info", _clean_av_info)
    monkeypatch.setattr(audit_licenses, "collect_packages", lambda: [{"name": "aiohttp", "version": "3.14.5", "license": "Apache-2.0 AND MIT"}])

    rc = audit_licenses.main(["--repo-root", str(repo), "--json", str(json_out)])
    assert rc == 0
    data = json.loads(json_out.read_text(encoding="utf-8"))
    assert data["status"] == "ok"
    assert data["packages"][0]["license"] == "Apache-2.0 AND MIT"
