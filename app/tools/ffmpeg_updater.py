#!/usr/bin/python
# coding=utf-8
"""Safe FFmpeg / FFprobe auto-updater with RecorderManager idle guard & rollback."""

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
USER_AGENT = "LangLiveRecorder-FFmpegUpdater/7.0"


def parse_ffmpeg_version_output(text):
    first_line = (text or "").strip().splitlines()[0] if text else ""
    version = ""
    build_date = ""
    m = re.search(r"ffmpeg\s+version\s+(\S+)", first_line, re.IGNORECASE)
    if m:
        version = m.group(1)
    dm = re.search(r"(20\d{2}-\d{2}-\d{2})", version or first_line)
    if dm:
        build_date = dm.group(1)
    return {"version": version, "build_date": build_date, "raw_line": first_line}


def get_local_ffmpeg_info(base_dir):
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
        kwargs = {"capture_output": True, "text": True, "errors": "replace", "timeout": 10, "check": False}
        if os.name == "nt":
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        res = subprocess.run([ffmpeg_bin, "-version"], **kwargs)
        if res.returncode != 0:
            info["error"] = (res.stderr or f"exit {res.returncode}").strip()[:200]
            return info
        info.update(parse_ffmpeg_version_output(res.stdout))
    except Exception as exc:
        info["error"] = str(exc)
    return info


def _http_get_text(url, timeout=15):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def check_remote_ffmpeg_version(source="btbn", timeout=15):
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

    data = json.loads(_http_get_text(BTBN_RELEASES_API, timeout=timeout))
    assets = data.get("assets") or []
    chosen = next((a for a in assets if a.get("name") == BTBN_DEFAULT_ASSET), None)
    if chosen is None:
        chosen = next(
            (a for a in assets if "win64-gpl" in a.get("name", "") and a.get("name", "").endswith(".zip") and "shared" not in a.get("name", "")),
            None,
        )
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
    }


def _is_newer_remote(local_info, remote_info):
    ld = local_info.get("build_date") or ""
    rd = remote_info.get("build_date") or ""
    if ld and rd:
        return rd > ld
    lv = (local_info.get("version") or "").strip()
    rv = (remote_info.get("version") or "").strip()
    return (not lv) or bool(rv and rv != lv)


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
            pass
    return {"has_backup": has_backup, "backup_dir": backup_dir, "meta": meta}


def backup_current_ffmpeg(base_dir):
    backup_dir = os.path.join(base_dir, "ffmpeg_backup", "prev")
    os.makedirs(backup_dir, exist_ok=True)
    local_info = get_local_ffmpeg_info(base_dir)
    backed = []
    for name in ("ffmpeg.exe", "ffprobe.exe") if os.name == "nt" else ("ffmpeg", "ffprobe"):
        src = os.path.join(base_dir, name)
        if os.path.isfile(src):
            shutil.copy2(src, os.path.join(backup_dir, name))
            backed.append(name)
    meta = {
        "backed_up_at": datetime.now().isoformat(timespec="seconds"),
        "version": local_info.get("version", ""),
        "build_date": local_info.get("build_date", ""),
        "files": backed,
    }
    with open(os.path.join(backup_dir, "backup_info.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    return backup_dir


def rollback_ffmpeg(base_dir, is_idle_fn=None):
    if is_idle_fn and not is_idle_fn():
        return {"status": "deferred", "ok": False, "message": "目前有錄影進行中，無法回滾 FFmpeg。"}
    info = get_backup_info(base_dir)
    if not info["has_backup"]:
        return {"status": "no_backup", "ok": False, "message": "找不到上一版 FFmpeg 備份。"}
    for name in ("ffmpeg.exe", "ffprobe.exe") if os.name == "nt" else ("ffmpeg", "ffprobe"):
        src = os.path.join(info["backup_dir"], name)
        if os.path.isfile(src):
            shutil.copy2(src, os.path.join(base_dir, name))
    new_local = get_local_ffmpeg_info(base_dir)
    return {"status": "rolled_back", "ok": True, "local_info": new_local, "message": f"已回滾至 {new_local.get('version')}"}


def update_ffmpeg(base_dir, source="btbn", force=False, is_idle_fn=None, progress_cb=None, status_cb=None):
    def _emit(m):
        if status_cb:
            status_cb(m)

    if is_idle_fn and not is_idle_fn():
        return {"status": "deferred", "ok": False, "message": "目前有錄影進行中，已延後更新。"}

    _emit("正在檢查本機與遠端 FFmpeg 版本...")
    local_info = get_local_ffmpeg_info(base_dir)
    remote_info = check_remote_ffmpeg_version(source=source)
    if not force and not _is_newer_remote(local_info, remote_info):
        return {"status": "up_to_date", "ok": True, "local_info": local_info, "remote_info": remote_info, "message": f"目前已是最新版本 ({local_info.get('version')})。"}

    with tempfile.TemporaryDirectory(prefix="ffmpeg_upd_") as tmpdir:
        zip_path = os.path.join(tmpdir, remote_info.get("asset_name") or "ffmpeg.zip")
        _emit(f"正在下載 {remote_info['asset_name']}...")
        req = urllib.request.Request(remote_info["download_url"], headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=60) as resp, open(zip_path, "wb") as out:
            total = int(resp.headers.get("Content-Length") or 0)
            dl = 0
            while True:
                chunk = resp.read(256 * 1024)
                if not chunk:
                    break
                out.write(chunk)
                dl += len(chunk)
                if progress_cb:
                    progress_cb(dl, total)

        _emit("正在解壓縮並驗證...")
        extract_dir = os.path.join(tmpdir, "bin")
        os.makedirs(extract_dir, exist_ok=True)
        targets = {"ffmpeg.exe", "ffprobe.exe"} if os.name == "nt" else {"ffmpeg", "ffprobe"}
        extracted = {}
        with zipfile.ZipFile(zip_path, "r") as zf:
            for member in zf.infolist():
                if member.is_dir():
                    continue
                base = os.path.basename(member.filename).lower()
                if base in targets:
                    out_p = os.path.join(extract_dir, base)
                    with zf.open(member) as src, open(out_p, "wb") as dst:
                        shutil.copyfileobj(src, dst)
                    extracted[base] = out_p

        exe_key = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
        probe_key = "ffprobe.exe" if os.name == "nt" else "ffprobe"
        if exe_key not in extracted:
            raise RuntimeError("壓縮檔內找不到 ffmpeg 執行檔")
        for k in (exe_key, probe_key):
            if k in extracted:
                res = subprocess.run([extracted[k], "-version"], capture_output=True, text=True, timeout=10, check=False)
                if res.returncode != 0:
                    raise RuntimeError(f"{k} 驗證失敗")

        if is_idle_fn and not is_idle_fn():
            return {"status": "deferred", "ok": False, "message": "下載完成但偵測到錄影剛啟動，已取消替換。"}

        _emit("正在備份並替換執行檔...")
        backup_current_ffmpeg(base_dir)
        for k in (exe_key, probe_key):
            if k in extracted:
                shutil.copy2(extracted[k], os.path.join(base_dir, k))

    new_local = get_local_ffmpeg_info(base_dir)
    return {"status": "updated", "ok": True, "local_info": new_local, "message": f"更新完成：{new_local.get('version')}"}
