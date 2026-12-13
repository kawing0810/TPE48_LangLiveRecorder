#!/usr/bin/python
#coding=utf-8
"""
Independent HLS backup recorder — no ffmpeg.

Polls m3u8, downloads .ts segments with urllib, appends into one .ts file.
Uses same API / Referer / A·Y naming as the main recorder; lock & output are
separate (*_bak) so it can run alongside ffmpeg as a true backup path.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import ssl
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from urllib.parse import urlparse

from hls_backup_core import (
    is_master_playlist,
    is_media_playlist,
    new_segments_only,
    output_looks_playable,
    parse_media_playlist,
    pick_variant_url,
    poll_interval_seconds,
)
from recorder_core import is_audio_recording_enabled
from ttp_langLiveRecorder import ttpLangLiveRecorder

sys.stdout.reconfigure(encoding="utf-8")

current_path = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(current_path, "data")
os.makedirs(DATA_DIR, exist_ok=True)
ACTIVE_BACKUPS_FILE = os.path.join(DATA_DIR, "active_backups.json")
BACKUP_HISTORY_FILE = os.path.join(DATA_DIR, "backup_history.json")
os.chdir(current_path)

parser = argparse.ArgumentParser(description="Pure-Python HLS backup (no ffmpeg)")
parser.add_argument("uid", type=str, help="lang live id")
parser.add_argument("--mode", type=str, default="live", help="live or audio")
parser.add_argument("--max-seconds", type=int, default=0, help="optional hard stop")
parser.add_argument("--idle-rounds", type=int, default=8, help="empty polls before treating as ended")
args = parser.parse_args()

langlive_id = args.uid
RECORD_MODE = "audio" if str(args.mode).lower() == "audio" else "live"
OUTPUT_KIND = "A" if RECORD_MODE == "audio" else "Y"
BACKUP_KEY = "%s_%s_bak" % (langlive_id, OUTPUT_KIND)
WINDOW_TITLE = "A5-BAK-%s %s" % (OUTPUT_KIND, langlive_id)

if RECORD_MODE == "audio" and not is_audio_recording_enabled(base_path=current_path):
    print("** audio backup disabled (config enable_audio_recording=false)")
    sys.exit(3)


def ssl_context():
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def load_json(path, default):
    if not os.path.exists(path):
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save_json(path, data):
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print("** failed to save", path, e)


def mark_backup(status, nickname="", output_file="", reason=""):
    active = load_json(ACTIVE_BACKUPS_FILE, {})
    key = BACKUP_KEY
    if status == "start":
        active[key] = {
            "uid": str(langlive_id),
            "kind": OUTPUT_KIND,
            "mode": RECORD_MODE,
            "nickname": nickname,
            "output_file": output_file,
            "engine": "hls-python",
            "started_at": datetime.now().isoformat(timespec="seconds"),
            "reason": reason or "-",
        }
    elif status == "end" and key in active:
        del active[key]
    save_json(ACTIVE_BACKUPS_FILE, active)


def append_history(nickname, output_file, elapsed, bytes_written, segments, success, reason):
    history = load_json(BACKUP_HISTORY_FILE, [])
    history.append(
        {
            "uid": str(langlive_id),
            "nickname": nickname,
            "kind": OUTPUT_KIND,
            "mode": RECORD_MODE,
            "output_file": output_file,
            "elapsed_seconds": int(elapsed),
            "bytes": int(bytes_written),
            "segments": int(segments),
            "success": bool(success),
            "reason": reason,
            "engine": "hls-python",
            "ended_at": datetime.now().isoformat(timespec="seconds"),
        }
    )
    save_json(BACKUP_HISTORY_FILE, history[-200:])


def backup_output_file(api, room_id, kind):
    now = datetime.today()
    marker = "A" if str(kind).upper() == "A" else "Y"
    filename = "%s%s_%s_bak.ts" % (room_id, marker, now.strftime("%y%m%d_%H_%M_%S"))
    return os.path.join(api.current_path, filename)


def backup_lock_file(api, room_id, session_id, kind):
    marker = "A" if str(kind).upper() == "A" else "Y"
    sid = session_id if session_id else "live"
    return os.path.join(api.current_path, "%s%s_%s_bak.lock" % (room_id, marker, sid))


def http_get_bytes(url, api, room_id, timeout=15):
    req = urllib.request.Request(url, headers=api.web_headers(room_id))
    with urllib.request.urlopen(req, context=ssl_context(), timeout=timeout) as resp:
        return getattr(resp, "status", resp.getcode()), resp.read()


def http_get_text(url, api, room_id, timeout=15):
    status, raw = http_get_bytes(url, api, room_id, timeout=timeout)
    return status, raw.decode("utf-8", errors="replace")


def resolve_media_playlist(url, api, room_id):
    status, text = http_get_text(url, api, room_id)
    if status >= 400:
        raise RuntimeError("playlist HTTP %s" % status)
    if is_master_playlist(text):
        variant = pick_variant_url(text, url, prefer="highest")
        print("** master → variant", variant)
        status, text = http_get_text(variant, api, room_id)
        if status >= 400:
            raise RuntimeError("variant playlist HTTP %s" % status)
        url = variant
    if not is_media_playlist(text):
        raise RuntimeError("not a media playlist: %s" % urlparse(url).path)
    return url, text


def still_live(api, room_id):
    if RECORD_MODE == "audio":
        url, sid, nick, avatar = api.getAudioLiveInfo(room_id)
        return bool(url), url, sid, nick, avatar
    url, sid, nick, avatar, _img, _flv = api.getLiveInfo(room_id)
    return bool(url), url, sid, nick, avatar


def run_backup(api, playlist_url, output_path, nickname, max_seconds, idle_rounds):
    seen = set()
    started = time.time()
    last_progress = started
    idle = 0
    segments_ok = 0
    bytes_written = 0
    media_url = playlist_url
    reason = "執行中"
    endlist = False

    with open(output_path, "ab") as out_fp:
        while True:
            if max_seconds > 0 and (time.time() - started) >= max_seconds:
                reason = "達到 --max-seconds"
                break

            try:
                media_url, text = resolve_media_playlist(media_url, api, langlive_id)
                parsed = parse_media_playlist(text, media_url)
            except Exception as e:
                idle += 1
                print("** playlist error:", e, "(idle %s/%s)" % (idle, idle_rounds))
                if idle >= idle_rounds:
                    reason = "播放清單連續失敗"
                    break
                time.sleep(2)
                continue

            if parsed["encrypted"]:
                reason = "串流有加密（EXT-X-KEY），純 Python 備份暫不支援"
                print("**", reason)
                break

            endlist = parsed["endlist"]
            fresh = new_segments_only(parsed["segments"], seen)
            if not fresh:
                idle += 1
                if endlist:
                    reason = "收到 ENDLIST"
                    break
                if idle >= idle_rounds:
                    live, new_url, _sid, nick2, _av = still_live(api, langlive_id)
                    if nick2:
                        nickname = nick2
                    if not live:
                        reason = "直播已結束"
                        break
                    if new_url and new_url != playlist_url and ".m3u8" in str(new_url):
                        print("** refresh source", new_url)
                        playlist_url = new_url
                        media_url = new_url
                        idle = 0
                        continue
                    reason = "長時間無新片段"
                    break
                time.sleep(poll_interval_seconds(parsed["target_duration"]))
                continue

            idle = 0
            for seg in fresh:
                try:
                    _st, body = http_get_bytes(seg["uri"], api, langlive_id, timeout=20)
                except Exception as e:
                    print("** segment fail seq=%s: %s" % (seg["seq"], e))
                    continue
                if not body:
                    print("** empty segment seq=%s" % seg["seq"])
                    continue
                out_fp.write(body)
                out_fp.flush()
                segments_ok += 1
                bytes_written += len(body)
                last_progress = time.time()
                elapsed = int(time.time() - started)
                print(
                    "** seg#%s +%.1fs  total=%ss  bytes=%s  file=%s"
                    % (
                        seg["seq"],
                        seg["duration"],
                        elapsed,
                        bytes_written,
                        os.path.basename(output_path),
                    )
                )

            if endlist:
                reason = "收到 ENDLIST"
                break

            # Stall: no successful write for a long time while we keep looping
            if (time.time() - last_progress) > max(30, parsed["target_duration"] * 8):
                live, *_rest = still_live(api, langlive_id)
                if not live:
                    reason = "直播已結束"
                    break

            time.sleep(poll_interval_seconds(parsed["target_duration"]))

    elapsed = time.time() - started
    success = output_looks_playable(output_path) and segments_ok > 0
    if success and reason in ("執行中", "長時間無新片段"):
        reason = "備份完成" if endlist or reason == "長時間無新片段" else reason
    if not success and reason == "執行中":
        reason = "沒有寫入任何片段"
    return success, elapsed, bytes_written, segments_ok, reason, nickname


def main():
    ctypes.windll.kernel32.SetConsoleTitleW(WINDOW_TITLE)
    api = ttpLangLiveRecorder(current_path)
    api.quickedit(0)

    live, live_url, session_id, nickname, avatar_url = still_live(api, langlive_id)
    if not live or not live_url:
        print("** not live:", langlive_id, RECORD_MODE)
        return 1

    if ".m3u8" not in str(live_url).lower():
        print("** backup only supports HLS (m3u8); got:", live_url)
        print("** tip: FLV 來源請用主錄影器（ffmpeg）")
        return 2

    lock_path = backup_lock_file(api, langlive_id, session_id, OUTPUT_KIND)
    if os.path.exists(lock_path):
        print("** backup already running (lock):", os.path.basename(lock_path))
        return 3

    output_path = backup_output_file(api, langlive_id, OUTPUT_KIND)
    print("** A5 HLS backup (no ffmpeg)")
    print("** room:", langlive_id, "mode:", RECORD_MODE, "kind:", OUTPUT_KIND)
    print("** nick:", nickname or "-")
    print("** source:", live_url)
    print("** output:", os.path.basename(output_path))

    open(lock_path, "w", encoding="utf-8").write(
        json.dumps(
            {
                "uid": langlive_id,
                "kind": OUTPUT_KIND,
                "pid": os.getpid(),
                "output": output_path,
                "started_at": datetime.now().isoformat(timespec="seconds"),
            },
            ensure_ascii=False,
        )
    )
    mark_backup("start", nickname=nickname or "", output_file=output_path)

    success = False
    elapsed = 0
    bytes_written = 0
    segments_ok = 0
    reason = "未開始"
    try:
        success, elapsed, bytes_written, segments_ok, reason, nickname = run_backup(
            api,
            live_url,
            output_path,
            nickname or "",
            int(args.max_seconds or 0),
            int(args.idle_rounds or 8),
        )
    except KeyboardInterrupt:
        reason = "使用者中斷"
        success = output_looks_playable(output_path) and os.path.getsize(output_path) > 0
    finally:
        mark_backup("end")
        try:
            if os.path.exists(lock_path):
                os.remove(lock_path)
        except OSError:
            pass
        append_history(
            nickname or "",
            output_path,
            elapsed,
            bytes_written,
            segments_ok,
            success,
            reason,
        )

    print("** backup done:", reason)
    print(
        "** summary: success=%s  elapsed=%ss  segments=%s  bytes=%s"
        % (success, int(elapsed), segments_ok, bytes_written)
    )
    return 0 if success else 4


if __name__ == "__main__":
    sys.exit(main())
