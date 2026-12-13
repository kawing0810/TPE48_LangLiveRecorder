#!/usr/bin/python
# coding=utf-8
"""Safe FFmpeg / FFprobe auto-updater with idle guard, verification, and rollback."""

import argparse
import json
import os
import re
import shutil
import subprocess
import tempfile
import urllib.request
import zipfile
from datetime import datetime


BTBN_RELEASES_API = "https://api.github.com/repos/BtbN/FFmpeg-Builds/releases/latest"
BTBN_DEFAULT_ASSET = "ffmpeg-master-latest-win64-gpl.zip"
GYAN_GIT_VERSION_URL = "https://www.gyan.dev/ffmpeg/builds/git-version"
GYAN_RELEASE_VERSION_URL = "https://www.gyan.dev/ffmpeg/builds/release-version"
GYAN_RELEASE_ZIP_URL = "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip"

USER_AGENT = "LangLiveRecorder-FFmpegUpdater/6.0"


def parse_ffmpeg_version_output(text):
    """Extract version string and build date (YYYY-MM-DD if present) from `ffmpeg -version`."""
    first_line = (text or "").strip().splitlines()[0] if text else ""
    version = ""
    build_date = ""
    m = re.search(r"ffmpeg\s+version\s+(\S+)", first_line, re.IGNORECASE)
    if m:
        version = m.group(1)
    dm = re.search(r"(20\d{2}-\d{2}-\d{2})", version or first_line)
    if dm:
        build_date = dm.group(1)
    return {
        "version": version,
        "build_date": build_date,
        "raw_line": first_line,
    }


def get_local_ffmpeg_info(base_dir):
    """Return local ffmpeg.exe and ffprobe.exe presence and version details."""
    ffmpeg_bin = os.path.join(base_dir, "ffmpeg.exe" if os.name == "nt" else "ffmpeg")
    ffprobe_bin = os.path.join(base_dir, "ffprobe.exe" if os.name == "nt" else "ffprobe")
    info = {
        "ffmpeg_path": ffmpeg_bin,
        "ffprobe_path": ffprobe_bin,
        "ffmpeg_exists": os.path.isfile(ffmpeg_bin),
        "ffprobe_exists": os.path.isfile(ffprobe_bin),
        "version": "",
        "build_date": "",
        "raw_line": "",
        "error": "",
    }
    if not info["ffmpeg_exists"]:
        info["error"] = "ffmpeg binary not found"
        return info
    try:
        res = subprocess.run(
            [ffmpeg_bin, "-version"],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=10,
            check=False,
        )
        if res.returncode != 0:
            info["error"] = (res.stderr or f"exit {res.returncode}").strip()[:200]
            return info
        parsed = parse_ffmpeg_version_output(res.stdout)
        info.update(parsed)
    except Exception as exc:
        info["error"] = str(exc)
    return info


def has_active_recordings(base_dir):
    """Return (is_active, count) by checking data/active_recordings.json."""
    active_file = os.path.join(base_dir, "data", "active_recordings.json")
    if not os.path.isfile(active_file):
        return False, 0
    try:
        with open(active_file, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return len(data) > 0, len(data)
    except Exception:
        pass
    return False, 0


def _http_get_text(url, timeout=15):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def check_remote_ffmpeg_version(source="btbn", timeout=15):
    """Query remote latest FFmpeg build metadata from BtbN GitHub or gyan.dev."""
    src = (source or "btbn").strip().lower()
    if src == "gyan":
        git_ver = _http_get_text(GYAN_GIT_VERSION_URL, timeout=timeout).strip()
        rel_ver = ""
        try:
            rel_ver = _http_get_text(GYAN_RELEASE_VERSION_URL, timeout=timeout).strip()
        except Exception:
            pass
        dm = re.search(r"(20\d{2}-\d{2}-\d{2})", git_ver)
        return {
            "source": "gyan",
            "version": rel_ver or git_ver,
            "git_version": git_ver,
            "build_date": dm.group(1) if dm else "",
            "download_url": GYAN_RELEASE_ZIP_URL,
            "asset_name": "ffmpeg-release-essentials.zip",
        }

    # Default: BtbN GitHub Releases (full GPL win64 zip)
    raw = _http_get_text(BTBN_RELEASES_API, timeout=timeout)
    data = json.loads(raw)
    assets = data.get("assets") or []
    chosen = None
    for asset in assets:
        if asset.get("name") == BTBN_DEFAULT_ASSET:
            chosen = asset
            break
    if chosen is None:
        for asset in assets:
            name = asset.get("name", "")
            if "win64-gpl" in name and name.endswith(".zip") and "shared" not in name:
                chosen = asset
                break
    if not chosen:
        raise RuntimeError("No suitable Windows win64-gpl zip asset found in BtbN release")

    updated_at = (chosen.get("updated_at") or data.get("published_at") or "")[:10]
    tag = data.get("tag_name") or "latest"
    return {
        "source": "btbn",
        "version": f"{tag}-{updated_at}" if updated_at else tag,
        "build_date": updated_at,
        "download_url": chosen["browser_download_url"],
        "asset_name": chosen["name"],
        "size_bytes": chosen.get("size", 0),
    }


def _is_newer_remote(local_info, remote_info):
    local_date = local_info.get("build_date") or ""
    remote_date = remote_info.get("build_date") or ""
    if local_date and remote_date:
        return remote_date > local_date
    local_ver = (local_info.get("version") or "").strip()
    remote_ver = (remote_info.get("version") or "").strip()
    if not local_ver:
        return True
    return bool(remote_ver and remote_ver != local_ver)


def _download_file(url, dest_path, progress_cb=None, timeout=60):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        total = int(resp.headers.get("Content-Length") or 0)
        downloaded = 0
        with open(dest_path, "wb") as out:
            while True:
                chunk = resp.read(256 * 1024)
                if not chunk:
                    break
                out.write(chunk)
                downloaded += len(chunk)
                if progress_cb:
                    progress_cb(downloaded, total)


def _extract_ffmpeg_binaries(zip_path, extract_dir):
    """Extract ffmpeg.exe and ffprobe.exe from archive into extract_dir."""
    found = {}
    targets = {"ffmpeg.exe", "ffprobe.exe"} if os.name == "nt" else {"ffmpeg", "ffprobe"}
    with zipfile.ZipFile(zip_path, "r") as zf:
        for member in zf.infolist():
            if member.is_dir():
                continue
            base = os.path.basename(member.filename).lower()
            if base in targets:
                out_path = os.path.join(extract_dir, base)
                with zf.open(member) as src, open(out_path, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                found[base] = out_path
    return found


def _verify_binary(bin_path):
    res = subprocess.run(
        [bin_path, "-version"],
        capture_output=True,
        text=True,
        errors="replace",
        timeout=10,
        check=False,
    )
    if res.returncode != 0:
        raise RuntimeError(f"{os.path.basename(bin_path)} verification failed: {res.stderr[:200]}")
    return parse_ffmpeg_version_output(res.stdout)


def get_backup_info(base_dir):
    backup_dir = os.path.join(base_dir, "ffmpeg_backup", "prev")
    meta_file = os.path.join(backup_dir, "backup_info.json")
    exe_name = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
    has_backup = os.path.isfile(os.path.join(backup_dir, exe_name))
    meta = {}
    if os.path.isfile(meta_file):
        try:
            with open(meta_file, "r", encoding="utf-8") as f:
                meta = json.load(f)
        except Exception:
            meta = {}
    return {"has_backup": has_backup, "backup_dir": backup_dir, "meta": meta}


def backup_current_ffmpeg(base_dir):
    """Copy current ffmpeg/ffprobe binaries to ffmpeg_backup/prev."""
    backup_dir = os.path.join(base_dir, "ffmpeg_backup", "prev")
    os.makedirs(backup_dir, exist_ok=True)
    local_info = get_local_ffmpeg_info(base_dir)
    backed_up = []
    for name in ("ffmpeg.exe", "ffprobe.exe") if os.name == "nt" else ("ffmpeg", "ffprobe"):
        src = os.path.join(base_dir, name)
        if os.path.isfile(src):
            shutil.copy2(src, os.path.join(backup_dir, name))
            backed_up.append(name)
    meta = {
        "backed_up_at": datetime.now().isoformat(timespec="seconds"),
        "version": local_info.get("version", ""),
        "build_date": local_info.get("build_date", ""),
        "files": backed_up,
    }
    with open(os.path.join(backup_dir, "backup_info.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    return backup_dir


def rollback_ffmpeg(base_dir):
    """Restore previous ffmpeg/ffprobe binaries from ffmpeg_backup/prev when idle."""
    active, count = has_active_recordings(base_dir)
    if active:
        return {
            "status": "deferred",
            "ok": False,
            "message": f"目前有 {count} 個錄影進行中，無法回滾 FFmpeg。",
        }
    info = get_backup_info(base_dir)
    if not info["has_backup"]:
        return {
            "status": "no_backup",
            "ok": False,
            "message": "找不到上一版 FFmpeg 備份。",
        }
    backup_dir = info["backup_dir"]
    restored = []
    for name in ("ffmpeg.exe", "ffprobe.exe") if os.name == "nt" else ("ffmpeg", "ffprobe"):
        src = os.path.join(backup_dir, name)
        dst = os.path.join(base_dir, name)
        if os.path.isfile(src):
            shutil.copy2(src, dst)
            restored.append(name)
    new_local = get_local_ffmpeg_info(base_dir)
    return {
        "status": "rolled_back",
        "ok": True,
        "restored": restored,
        "local_info": new_local,
        "message": f"已回滾 FFmpeg 至 {new_local.get('version') or '上一版'}",
    }


def update_ffmpeg(base_dir, source="btbn", force=False, progress_cb=None, status_cb=None):
    """Check, download, verify, backup, and replace ffmpeg/ffprobe if no recordings are active."""
    def _emit(msg):
        if status_cb:
            status_cb(msg)

    active, count = has_active_recordings(base_dir)
    if active:
        return {
            "status": "deferred",
            "ok": False,
            "message": f"目前有 {count} 個錄影進行中，已延後更新以免中斷錄影。",
        }

    _emit("正在檢查本機與遠端 FFmpeg 版本...")
    local_info = get_local_ffmpeg_info(base_dir)
    remote_info = check_remote_ffmpeg_version(source=source)

    if not force and not _is_newer_remote(local_info, remote_info):
        return {
            "status": "up_to_date",
            "ok": True,
            "local_info": local_info,
            "remote_info": remote_info,
            "message": f"目前已是最新版本 ({local_info.get('version') or 'unknown'})。",
        }

    with tempfile.TemporaryDirectory(prefix="ffmpeg_upd_") as tmpdir:
        zip_path = os.path.join(tmpdir, remote_info.get("asset_name") or "ffmpeg.zip")
        _emit(f"正在下載 {remote_info['asset_name']}...")
        _download_file(remote_info["download_url"], zip_path, progress_cb=progress_cb)

        _emit("正在解壓縮並驗證新版本...")
        extract_dir = os.path.join(tmpdir, "bin")
        os.makedirs(extract_dir, exist_ok=True)
        extracted = _extract_ffmpeg_binaries(zip_path, extract_dir)
        exe_key = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
        probe_key = "ffprobe.exe" if os.name == "nt" else "ffprobe"
        if exe_key not in extracted:
            raise RuntimeError("下載的壓縮檔內找不到 ffmpeg 執行檔")

        verified = _verify_binary(extracted[exe_key])
        if probe_key in extracted:
            _verify_binary(extracted[probe_key])

        # Re-check active recordings right before touching binaries.
        active_now, count_now = has_active_recordings(base_dir)
        if active_now:
            return {
                "status": "deferred",
                "ok": False,
                "message": f"下載完成但偵測到 {count_now} 個錄影剛啟動，已取消替換。",
            }

        _emit("正在備份現有版本並替換...")
        backup_current_ffmpeg(base_dir)
        for key in (exe_key, probe_key):
            if key in extracted:
                shutil.copy2(extracted[key], os.path.join(base_dir, key))

    new_local = get_local_ffmpeg_info(base_dir)
    return {
        "status": "updated",
        "ok": True,
        "local_info": new_local,
        "remote_info": remote_info,
        "verified": verified,
        "message": f"FFmpeg 更新完成：{new_local.get('version')}",
    }


def main():
    parser = argparse.ArgumentParser(description="FFmpeg safe auto-updater")
    parser.add_argument("--source", choices=["btbn", "gyan"], default="btbn")
    parser.add_argument("--check", action="store_true", help="Only check local vs remote version")
    parser.add_argument("--update", action="store_true", help="Download and update if idle")
    parser.add_argument("--rollback", action="store_true", help="Rollback to previous backup")
    parser.add_argument("--force", action="store_true", help="Force update even if date matches")
    args = parser.parse_args()

    base_dir = os.path.dirname(os.path.abspath(__file__))
    if args.rollback:
        print(json.dumps(rollback_ffmpeg(base_dir), ensure_ascii=False, indent=2))
        return
    if args.update:
        res = update_ffmpeg(base_dir, source=args.source, force=args.force, status_cb=print)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return

    local_info = get_local_ffmpeg_info(base_dir)
    remote_info = check_remote_ffmpeg_version(source=args.source)
    print(json.dumps({
        "local": local_info,
        "remote": remote_info,
        "update_available": _is_newer_remote(local_info, remote_info),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
