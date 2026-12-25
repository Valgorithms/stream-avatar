"""Audit installed Python packages, PyAV/FFmpeg DLLs, codec availability, and required license files.

Exits non-zero when GPL/nonfree issues or missing required repository files are detected, unless
--allow-gpl-dev is explicitly passed (which still reports all findings and only waives GPL/nonfree).
"""
from __future__ import annotations

import argparse
import fnmatch
import importlib.metadata
import json
import os
from pathlib import Path
import sys
from typing import Any

GPL_DLL_PATTERNS = ("libx264*", "libx265*", "libxvid*", "libfdk*")
GPL_CODECS = ("libx264", "libx265", "libxvid", "libfdk_aac")
GPL_CONFIG_FLAGS = ("--enable-gpl", "--enable-nonfree", "--enable-libx264", "--enable-libx265", "--enable-libxvid", "--enable-libfdk-aac")
REQUIRED_REPO_FILES = ("THIRD_PARTY.md", "streamavatar/webroot/sample.vrm", "LICENSE")
NOTICE_KEYWORDS = ("license", "copying", "notice", "readme")
AUDITED_PACKAGES = (
    "av",
    "aiohttp",
    "openvino",
    "opencv-python-headless",
    "numpy",
    "python-osc",
    "psutil",
    "cryptography",
    "segno",
    "soundcard",
    "mss",
    "yt-dlp",
    "keyring",
    "nvidia-ml-py",
    "onnxruntime",
    "SpoutGL",
    "openvr",
    "cffi",
    "pywin32-ctypes",
    "aiohappyeyeballs",
    "aiosignal",
    "frozenlist",
    "multidict",
    "propcache",
    "yarl",
    "attrs",
    "idna",
    "openvino-telemetry",
)


def _match_gpl_dlls(dll_names: list[str]) -> list[str]:
    hits: list[str] = []
    for name in sorted(dll_names):
        low = name.lower()
        if any(fnmatch.fnmatch(low, pat) for pat in GPL_DLL_PATTERNS):
            hits.append(name)
    return hits


def _extract_license(meta: importlib.metadata.PackageMetadata) -> str:
    expr = (meta.get("License-Expression") or "").strip()
    if expr:
        return expr
    raw = (meta.get("License") or "").strip()
    if raw:
        return raw.splitlines()[0].strip()[:120]
    classifiers = [
        c.split(" :: ")[-1].strip()
        for c in (meta.get_all("Classifier") or [])
        if c.startswith("License ::")
    ]
    return ", ".join(dict.fromkeys(classifiers)) if classifiers else "unknown"


def collect_packages(names: tuple[str, ...] = AUDITED_PACKAGES) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for pkg in names:
        try:
            meta = importlib.metadata.metadata(pkg)
            out.append({
                "name": pkg,
                "version": str(meta.get("Version") or ""),
                "license": _extract_license(meta),
            })
        except importlib.metadata.PackageNotFoundError:
            continue
    return out


def collect_av_info() -> dict[str, Any]:
    info: dict[str, Any] = {
        "installed": False,
        "version": None,
        "library_meta": {},
        "libs_dir": None,
        "dlls": [],
        "dll_sizes_bytes": {},
        "notice_files": [],
        "active_codecs": {},
        "h264_maps_to": None,
    }
    try:
        import av
    except ImportError:
        return info

    info["installed"] = True
    info["version"] = str(getattr(av, "__version__", ""))
    raw_meta = getattr(getattr(av, "_core", None), "library_meta", {}) or {}
    info["library_meta"] = {
        str(k): {
            "version": list(v.get("version", ())) if isinstance(v, dict) else [],
            "license": str(v.get("license", "")) if isinstance(v, dict) else "",
            "configuration": str(v.get("configuration", "")) if isinstance(v, dict) else "",
        }
        for k, v in raw_meta.items()
    }

    av_file = getattr(av, "__file__", "")
    if av_file:
        libs_dir = Path(av_file).resolve().parent.parent / "av.libs"
        if libs_dir.is_dir():
            info["libs_dir"] = str(libs_dir)
            entries = sorted(p.name for p in libs_dir.iterdir() if p.is_file())
            info["dlls"] = [e for e in entries if e.lower().endswith(".dll")]
            info["dll_sizes_bytes"] = {
                e: (libs_dir / e).stat().st_size
                for e in info["dlls"]
            }
            info["notice_files"] = [
                e for e in entries
                if any(tok in e.lower() for tok in NOTICE_KEYWORDS) and not e.lower().endswith(".dll")
            ]

    codec_cls = getattr(getattr(av, "codec", None), "Codec", None)
    if codec_cls is not None:
        for name in GPL_CODECS:
            try:
                c = codec_cls(name, "w")
                info["active_codecs"][name] = str(getattr(c, "name", name))
            except Exception:
                continue
        try:
            h = codec_cls("h264", "w")
            info["h264_maps_to"] = str(getattr(h, "name", ""))
        except Exception:
            info["h264_maps_to"] = None

    return info


def evaluate_audit(
    *,
    repo_root: Path,
    av_info: dict[str, Any],
    packages: list[dict[str, str]] | None = None,
    allow_gpl_dev: bool = False,
) -> dict[str, Any]:
    """Evaluate license and packaging compliance from collected (or mocked) inputs."""
    missing_files = [rel for rel in REQUIRED_REPO_FILES if not (repo_root / rel).is_file()]
    gpl_issues: list[str] = []
    warnings: list[str] = []

    dlls = list(av_info.get("dlls") or [])
    dll_sizes = dict(av_info.get("dll_sizes_bytes") or {})
    matched_dlls = _match_gpl_dlls(dlls)
    for dll in matched_dlls:
        size = dll_sizes.get(dll)
        size_note = f" ({size / 1_000_000:.2f} MB)" if isinstance(size, (int, float)) else ""
        gpl_issues.append(f"GPL/nonfree codec DLL bundled in av.libs: {dll}{size_note}")

    seen_flags: set[str] = set()
    version3_enabled = False
    reported_licenses: set[str] = set()
    for lib_name, meta in (av_info.get("library_meta") or {}).items():
        if not isinstance(meta, dict):
            continue
        lic = str(meta.get("license") or "").strip()
        if lic:
            reported_licenses.add(lic)
        cfg = str(meta.get("configuration") or "")
        tokens = set(cfg.split())
        if "--enable-version3" in tokens:
            version3_enabled = True
        for flag in GPL_CONFIG_FLAGS:
            if flag in tokens and flag not in seen_flags:
                seen_flags.add(flag)
                gpl_issues.append(f"FFmpeg build configuration includes {flag} (reported license in {lib_name}: {lic or 'unknown'})")

    active_codecs = dict(av_info.get("active_codecs") or {})
    for codec_name in sorted(active_codecs):
        if codec_name in GPL_CODECS:
            gpl_issues.append(f"GPL/nonfree encoder active in PyAV: {codec_name}")

    h264_target = av_info.get("h264_maps_to")
    if isinstance(h264_target, str) and h264_target in GPL_CODECS:
        gpl_issues.append(f"Default h264 encoder maps to GPL/nonfree codec: {h264_target}")

    if version3_enabled:
        warnings.append("FFmpeg built with --enable-version3 (LGPLv3+ obligations apply to redistributed binaries).")

    if av_info.get("libs_dir") and not (av_info.get("notice_files") or []):
        warnings.append("No license/notice text files found in av.libs alongside bundled FFmpeg DLLs.")

    remediation = [
        "Keep source installs MIT-only (pip installs wheels on the user's machine without redistributing binaries).",
        "Before commercial binary redistribution, rebuild PyAV/FFmpeg LGPL-only without --enable-gpl, libx264, libx265, libxvid, or libfdk_aac.",
        "Alternatively, strip GPL DLLs from bundled wheels and rely on MediaFoundation/NVENC/QSV/AMF or a user-installed FFmpeg.",
        "Bundle full license texts and LGPL relinking/corresponding-source notice alongside any redistributed FFmpeg DLLs.",
    ] if (gpl_issues or version3_enabled) else []

    if missing_files:
        status = "fail"
        exit_code = 1
    elif gpl_issues and not allow_gpl_dev:
        status = "fail"
        exit_code = 1
    elif gpl_issues and allow_gpl_dev:
        status = "warn-dev-override"
        exit_code = 0
    else:
        status = "ok"
        exit_code = 0

    return {
        "status": status,
        "exit_code": exit_code,
        "allow_gpl_dev": allow_gpl_dev,
        "missing_files": missing_files,
        "gpl_issues": gpl_issues,
        "warnings": warnings,
        "remediation": remediation,
        "av": {
            "installed": bool(av_info.get("installed")),
            "version": av_info.get("version"),
            "reported_licenses": sorted(reported_licenses),
            "version3_enabled": version3_enabled,
            "matched_gpl_dlls": matched_dlls,
            "active_gpl_codecs": sorted(active_codecs),
            "h264_maps_to": h264_target,
            "notice_files": list(av_info.get("notice_files") or []),
        },
        "packages": list(packages or []),
    }


def format_report(report: dict[str, Any]) -> str:
    lines: list[str] = [
        f"License audit: {report['status'].upper()}",
        f"PyAV: {report['av']['version'] or 'not installed'} | reported licenses: {', '.join(report['av']['reported_licenses']) or 'none'}",
    ]
    if report["missing_files"]:
        lines.append("Missing required repository files:")
        for rel in report["missing_files"]:
            lines.append(f"  - {rel}")
    if report["gpl_issues"]:
        header = "GPL/nonfree findings (waived for dev via --allow-gpl-dev):" if report["allow_gpl_dev"] else "GPL/nonfree findings (blocking commercial binary packaging):"
        lines.append(header)
        for item in report["gpl_issues"]:
            lines.append(f"  - {item}")
    else:
        lines.append("GPL/nonfree findings: none")
    if report["warnings"]:
        lines.append("Notices:")
        for item in report["warnings"]:
            lines.append(f"  - {item}")
    if report["remediation"]:
        lines.append("Remediation:")
        for item in report["remediation"]:
            lines.append(f"  - {item}")
    lines.append(f"Packages inspected: {len(report['packages'])}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Audit PyAV/FFmpeg DLLs, codec flags, package licenses, and required files.")
    parser.add_argument("--allow-gpl-dev", action="store_true", help="Exit 0 even when GPL/nonfree issues are found (dev staging only).")
    parser.add_argument("--json", dest="json_path", metavar="PATH", help="Write structured audit report JSON to PATH.")
    parser.add_argument("--repo-root", default=str(Path(__file__).resolve().parents[1]), help="Repository root containing LICENSE, THIRD_PARTY.md, and sample.vrm.")
    args = parser.parse_args(argv)

    repo_root = Path(args.repo_root).resolve()
    report = evaluate_audit(
        repo_root=repo_root,
        av_info=collect_av_info(),
        packages=collect_packages(),
        allow_gpl_dev=bool(args.allow_gpl_dev),
    )
    print(format_report(report))
    if args.json_path:
        out = Path(args.json_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return int(report["exit_code"])


if __name__ == "__main__":
    sys.exit(main())
