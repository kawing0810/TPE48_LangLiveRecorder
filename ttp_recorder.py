#!/usr/bin/python
#coding=utf-8

import urllib.request
import json
import ssl
from datetime import datetime
import time
from time import gmtime
from time import strftime
import os
import sys
import subprocess
import argparse
import ctypes
import re
import hashlib
from urllib.parse import urlparse


from ttp_langLiveRecorder import ttpLangLiveRecorder
from recorder_core import (
    atomic_write_json,
    build_ffmpeg_record_cmd,
    build_source_ladder,
    check_av_duration_gap_values,
    classify_failure_reason,
    cleanup_empty_file,
    cleanup_old_logs,
    disk_free_bytes,
    disk_has_min_free,
    get_retry_delay_seconds,
    hls_hd_variant_url,
    is_hls_url,
    is_source_open_failure,
    looks_like_disk_full_error,
    looks_like_source_open_error,
    next_audio_only_probe_streak,
    next_video_only_probe_streak,
    next_source_on_open_fail,
    normalize_recorder_config,
    pick_output_root,
    probe_av_durations,
    probe_av_durations_ffprobe,
    probe_stream_url_alive,
    resolve_ffprobe_bin,
    resolve_output_roots,
)

sys.stdout.reconfigure(encoding='utf-8')

current_path = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(current_path, "data")
os.makedirs(DATA_DIR, exist_ok=True)
COVER_CACHE_FILE = os.path.join(DATA_DIR, "liveimg_cache.json")
COVER_DIR = os.path.join(current_path, "liveimg")
ACTIVE_RECORDINGS_FILE = os.path.join(DATA_DIR, "active_recordings.json")
RECORDING_HISTORY_FILE = os.path.join(DATA_DIR, "recording_history.json")
CONFIG_FILE = os.path.join(current_path, "config.json")
STALL_SECONDS = 20
MAX_STALL_RESTARTS = 20
STALL_CHECK_AFTER_SECONDS = 30
MIN_SEGMENT_SECONDS = 120
FAST_RETRY_LIMIT = 3
FAST_RETRY_DELAY_SECONDS = 2
# After ladder exhausted this many open-fail rounds, stop (dead audio m3u8 / EOF).
MAX_OPEN_FAIL_EXHAUSTED_ROUNDS = 2
# Peek ffmpeg report for open EOF sooner than full stall grace.
OPEN_ERROR_CHECK_AFTER_SECONDS = 5
BACKOFF_BASE_SECONDS = 5
BACKOFF_MAX_SECONDS = 60
OUTPUT_MODE = "remux"
MAX_AV_DURATION_GAP_SECONDS = 30
AV_CHECK_INTERVAL_SECONDS = 3
AUDIO_ONLY_PROBE_FAIL_COUNT = 1
FFMPEG_LOGLEVEL = "error"
FFMPEG_RECONNECT = False
# 5.1: DNS fallback proxy is kept as a file but never used on the main path.
USE_DNS_FALLBACK_PROXY = False
OUTPUT_DIR = ""
FALLBACK_OUTPUT_DIR = r"G:\LangLiveRecorder_Alpha5"
DISK_MIN_FREE_MB = 2048
DISK_CHECK_INTERVAL_SECONDS = 15
PRIMARY_OUTPUT_ROOT = ""
FALLBACK_OUTPUT_ROOT = ""
ACTIVE_OUTPUT_ROOT = ""
DISK_MIN_FREE_BYTES = 2048 * 1024 * 1024


langlive_id = "3650734"
label = "TTP"
os.chdir(current_path)

parser = argparse.ArgumentParser()
parser.add_argument('uid', type=str, help="lang live id")
parser.add_argument('--label', type=str, help="label", default="TTP")
parser.add_argument('--mode', type=str, help="live or audio", default="live")

args = parser.parse_args()

# print(parser.format_help())

langlive_id = args.uid
label = args.label
RECORD_MODE = "audio" if str(args.mode).lower() == "audio" else "live"
OUTPUT_KIND = "A" if RECORD_MODE == "audio" else "Y"
RECORDING_KEY = str(langlive_id) if RECORD_MODE != "audio" else "%s_A" % langlive_id
WINDOW_TITLE = "A5-AUDIO %s" % langlive_id if RECORD_MODE == "audio" else "A5-LIVE %s" % langlive_id


def loadConfig():
    default_cfg = {}
    if not os.path.exists(CONFIG_FILE):
        return default_cfg
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default_cfg


def applyRecorderConfig():
    global STALL_SECONDS
    global MAX_STALL_RESTARTS
    global STALL_CHECK_AFTER_SECONDS
    global MIN_SEGMENT_SECONDS
    global FAST_RETRY_LIMIT
    global FAST_RETRY_DELAY_SECONDS
    global BACKOFF_BASE_SECONDS
    global BACKOFF_MAX_SECONDS
    global OUTPUT_MODE
    global MAX_AV_DURATION_GAP_SECONDS
    global AV_GAP_CONSECUTIVE_COUNT
    global AV_CHECK_INTERVAL_SECONDS
    global AUDIO_ONLY_PROBE_FAIL_COUNT
    global VIDEO_ONLY_PROBE_FAIL_COUNT
    global FFMPEG_LOGLEVEL
    global FFMPEG_RECONNECT
    global USE_DNS_FALLBACK_PROXY
    global OUTPUT_DIR
    global FALLBACK_OUTPUT_DIR
    global DISK_MIN_FREE_MB
    global DISK_CHECK_INTERVAL_SECONDS
    global PRIMARY_OUTPUT_ROOT
    global FALLBACK_OUTPUT_ROOT
    global ACTIVE_OUTPUT_ROOT
    global DISK_MIN_FREE_BYTES

    cfg = normalize_recorder_config(loadConfig().get("recorder", {}))
    STALL_SECONDS = cfg["stall_seconds"]
    MAX_STALL_RESTARTS = cfg["max_stall_restarts"]
    STALL_CHECK_AFTER_SECONDS = cfg["stall_check_after_seconds"]
    MIN_SEGMENT_SECONDS = cfg["min_segment_seconds"]
    FAST_RETRY_LIMIT = cfg["fast_retry_limit"]
    FAST_RETRY_DELAY_SECONDS = cfg["fast_retry_delay_seconds"]
    BACKOFF_BASE_SECONDS = cfg["backoff_base_seconds"]
    BACKOFF_MAX_SECONDS = cfg["backoff_max_seconds"]
    OUTPUT_MODE = cfg["output_mode"]
    MAX_AV_DURATION_GAP_SECONDS = cfg["max_av_duration_gap_seconds"]
    AV_GAP_CONSECUTIVE_COUNT = cfg["av_gap_consecutive_count"]
    AV_CHECK_INTERVAL_SECONDS = cfg["av_check_interval_seconds"]
    AUDIO_ONLY_PROBE_FAIL_COUNT = cfg["audio_only_probe_fail_count"]
    VIDEO_ONLY_PROBE_FAIL_COUNT = cfg["video_only_probe_fail_count"]
    FFMPEG_LOGLEVEL = cfg["ffmpeg_loglevel"]
    FFMPEG_RECONNECT = cfg["ffmpeg_reconnect"]
    # Force-off: config flag is ignored so main path stays direct-connect only.
    if cfg.get("use_dns_fallback_proxy"):
        print("** warning: use_dns_fallback_proxy ignored (removed from main path in 5.1)")
    USE_DNS_FALLBACK_PROXY = False
    OUTPUT_DIR = cfg.get("output_dir") or ""
    FALLBACK_OUTPUT_DIR = cfg.get("fallback_output_dir") or r"G:\LangLiveRecorder_Alpha5"
    DISK_MIN_FREE_MB = cfg.get("disk_min_free_mb", 2048)
    DISK_CHECK_INTERVAL_SECONDS = cfg.get("disk_check_interval_seconds", 15)
    DISK_MIN_FREE_BYTES = int(DISK_MIN_FREE_MB) * 1024 * 1024
    PRIMARY_OUTPUT_ROOT, FALLBACK_OUTPUT_ROOT = resolve_output_roots(
        OUTPUT_DIR, FALLBACK_OUTPUT_DIR, current_path
    )
    ACTIVE_OUTPUT_ROOT, root_kind = pick_output_root(
        PRIMARY_OUTPUT_ROOT, FALLBACK_OUTPUT_ROOT, DISK_MIN_FREE_BYTES
    )
    print("** output primary:", PRIMARY_OUTPUT_ROOT)
    if FALLBACK_OUTPUT_ROOT:
        print("** output fallback:", FALLBACK_OUTPUT_ROOT)
    print("** output active (%s):" % root_kind, ACTIVE_OUTPUT_ROOT)
    free_b = disk_free_bytes(ACTIVE_OUTPUT_ROOT)
    if free_b is not None:
        print("** free on active: %.1f GB" % (free_b / (1024 ** 3)))


def _peek_ffmpeg_report_tail(max_chars=2500, extra_paths=None):
    try:
        log_dir = os.path.join(current_path, "log")
        candidates = []
        if extra_paths:
            for p in extra_paths:
                if p and os.path.isfile(p):
                    candidates.append(p)
        if os.path.isdir(log_dir):
            candidates.extend(
                os.path.join(log_dir, name)
                for name in os.listdir(log_dir)
                if name.startswith("ffmpeg-") and name.endswith(".log")
            )
        if not candidates:
            return ""
        newest = max(candidates, key=lambda p: os.path.getmtime(p))
        with open(newest, "r", encoding="utf-8", errors="replace") as fp:
            return fp.read()[-max_chars:]
    except Exception:
        return ""


def doLiveRecording(live_url, output_file):
    tstart = time.time()
    success = False
    stalled = False
    av_gap_abort = False
    open_failed = False
    disk_full_abort = False
    process = None
    stderr_fp = None
    stderr_path = ""
    try:
        ffmpg_bin = os.path.join("./", current_path, "ffmpeg")
        http_proxy = ""
        cmd = build_ffmpeg_record_cmd(
            ffmpg_bin,
            live_url,
            output_file,
            "copy" if RECORD_MODE == "audio" else OUTPUT_MODE,
            ffmpeg_loglevel=FFMPEG_LOGLEVEL,
            ffmpeg_reconnect=FFMPEG_RECONNECT,
            http_proxy=http_proxy,
        )

        print("START@ %s (%s)" % (nickname, langlive_id))
        env = os.environ.copy()
        log_dir = os.path.join(current_path, "log")
        os.makedirs(log_dir, exist_ok=True)
        env["FFREPORT"] = "file=log/ffmpeg-%t.log:level=32"
        # Capture console errors (EOF/open fail) for stall reclassify; still tee via file.
        stderr_path = os.path.join(log_dir, "ffmpeg-stderr-%s.log" % int(time.time()))
        stderr_fp = open(
            stderr_path, "w", encoding="utf-8", errors="replace", buffering=1
        )
        process = subprocess.Popen(cmd, env=env, stderr=stderr_fp)

        last_size = -1
        last_grow_ts = time.time()
        check_start_ts = time.time()
        last_av_check_ts = 0
        last_disk_check_ts = 0
        ffprobe_bin = resolve_ffprobe_bin(current_path)
        warned_no_ffprobe = False
        audio_only_probe_streak = 0
        video_only_probe_streak = 0
        av_gap_streak = 0
        while process.poll() is None:
            time.sleep(1)
            size_now = os.path.getsize(output_file) if os.path.exists(output_file) else 0
            now_ts = time.time()

            # Fast path: HLS open EOF / 404 — do not wait full stall window.
            if (
                size_now < 1024
                and now_ts - check_start_ts >= OPEN_ERROR_CHECK_AFTER_SECONDS
            ):
                if stderr_fp is not None:
                    try:
                        stderr_fp.flush()
                    except Exception:
                        pass
                peek = _peek_ffmpeg_report_tail(extra_paths=[stderr_path])
                if looks_like_source_open_error(peek):
                    open_failed = True
                    print("** source open error (EOF/HTTP), stop waiting for stall")
                    process.terminate()
                    try:
                        process.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        process.kill()
                    break

            if now_ts - last_disk_check_ts >= DISK_CHECK_INTERVAL_SECONDS:
                last_disk_check_ts = now_ts
                if not disk_has_min_free(output_file, DISK_MIN_FREE_BYTES):
                    free_b = disk_free_bytes(output_file)
                    disk_full_abort = True
                    print(
                        "** disk low on %s (free=%s MB < %s MB), rotating output..."
                        % (
                            os.path.splitdrive(os.path.abspath(output_file))[0] or output_file,
                            ("?" if free_b is None else int(free_b / (1024 * 1024))),
                            DISK_MIN_FREE_MB,
                        )
                    )
                    process.terminate()
                    try:
                        process.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        process.kill()
                    break

            if (
                size_now >= 1024 * 64
                and now_ts - check_start_ts >= STALL_CHECK_AFTER_SECONDS
                and now_ts - last_av_check_ts >= AV_CHECK_INTERVAL_SECONDS
            ):
                last_av_check_ts = now_ts
                video_duration, audio_duration, probe_method, probe_error = probe_av_durations_ffprobe(
                    current_path, output_file, ffprobe_bin=ffprobe_bin
                )
                if probe_error == "ffprobe_missing" and not warned_no_ffprobe:
                    warned_no_ffprobe = True
                    print("** warning: ffprobe not found; live AV checks need ffprobe.exe beside ffmpeg")
                ok_gap, gap, _, _ = check_av_duration_gap_values(
                    video_duration, audio_duration, MAX_AV_DURATION_GAP_SECONDS
                )
                if ffprobe_bin and probe_error != "ffprobe_missing":
                    audio_only_probe_streak = next_audio_only_probe_streak(
                        audio_only_probe_streak,
                        video_duration,
                        audio_duration,
                        probe_error,
                    )
                    video_only_probe_streak = next_video_only_probe_streak(
                        video_only_probe_streak,
                        video_duration,
                        audio_duration,
                        probe_error,
                    )
                if (
                    RECORD_MODE != "audio"
                    and ffprobe_bin
                    and audio_only_probe_streak >= AUDIO_ONLY_PROBE_FAIL_COUNT
                ):
                    av_gap_abort = True
                    print(
                        "** audio-only probe %sx (no video stream), stopping segment..."
                        % audio_only_probe_streak
                    )
                    process.terminate()
                    try:
                        process.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        process.kill()
                    break
                if (
                    RECORD_MODE != "audio"
                    and ffprobe_bin
                    and video_only_probe_streak >= VIDEO_ONLY_PROBE_FAIL_COUNT
                ):
                    av_gap_abort = True
                    print(
                        "** video-only probe %sx (no audio stream), stopping segment..."
                        % video_only_probe_streak
                    )
                    process.terminate()
                    try:
                        process.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        process.kill()
                    break
                if RECORD_MODE != "audio" and video_duration is not None and audio_duration is not None and not ok_gap:
                    av_gap_streak += 1
                    if av_gap_streak >= AV_GAP_CONSECUTIVE_COUNT:
                        av_gap_abort = True
                        print(
                            "** AV duration gap %.2fs exceeds %ss (%sx), stopping segment..."
                            % (gap, MAX_AV_DURATION_GAP_SECONDS, av_gap_streak)
                        )
                        process.terminate()
                        try:
                            process.wait(timeout=3)
                        except subprocess.TimeoutExpired:
                            process.kill()
                        break
                else:
                    av_gap_streak = 0

            if size_now > last_size:
                last_size = size_now
                last_grow_ts = now_ts
                continue

            # 剛開錄前幾秒常有切片等待，避免太早誤判卡住
            if now_ts - check_start_ts < STALL_CHECK_AFTER_SECONDS:
                continue

            if now_ts - last_grow_ts >= STALL_SECONDS:
                if stderr_fp is not None:
                    try:
                        stderr_fp.flush()
                    except Exception:
                        pass
                peek = _peek_ffmpeg_report_tail(extra_paths=[stderr_path])
                if size_now < 64 * 1024 and looks_like_source_open_error(peek):
                    open_failed = True
                    print("** source open error (reclassified from stall)")
                else:
                    stalled = True
                    print(
                        "** stalled for %ss (after %ss grace), restarting recorder..."
                        % (STALL_SECONDS, STALL_CHECK_AFTER_SECONDS)
                    )
                process.terminate()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
                break

        if stderr_fp is not None:
            try:
                stderr_fp.flush()
                stderr_fp.close()
            except Exception:
                pass
            stderr_fp = None

        stderr_tail = _peek_ffmpeg_report_tail(max_chars=2000, extra_paths=[stderr_path])
        size_now = os.path.getsize(output_file) if os.path.exists(output_file) else 0

        # Stall with near-empty file + open EOF in log → open_failed (not mid-stream stall).
        if stalled and size_now < 64 * 1024 and looks_like_source_open_error(stderr_tail):
            stalled = False
            open_failed = True
            print("** reclassified stall -> source open failure")

        if not stalled and not av_gap_abort and not disk_full_abort:
            success = (process.returncode == 0)
            elapsed_now = time.time() - tstart
            if looks_like_disk_full_error(stderr_tail):
                disk_full_abort = True
                success = False
                print("** ffmpeg reported disk full / no space")
            elif open_failed or is_source_open_failure(process.returncode, elapsed_now, size_now):
                open_failed = True
                success = False
                print(
                    "** source open failed (rc=%s, size=%s), will retry..."
                    % (process.returncode, size_now)
                )

    except Exception as e:
        print("An exception occurred", e)
        if looks_like_disk_full_error(str(e)):
            disk_full_abort = True
        else:
            open_failed = True
    finally:
        if stderr_fp is not None:
            try:
                stderr_fp.close()
            except Exception:
                pass

    #calculate elapsed time
    tend = time.time()
    elapsed = tend - tstart
    hms = strftime("%H:%M:%S", gmtime(elapsed))
    message = "END@ %s (%s) -elapsed %s" % (nickname, langlive_id, hms)
    print(message)
    return success, int(elapsed), stalled, av_gap_abort, open_failed, disk_full_abort


def hasAudioPacketsAtStart(output_file, window_seconds):
    ffprobe_bin = resolve_ffprobe_bin(current_path)
    if not ffprobe_bin:
        return True
    cmd = [
        ffprobe_bin,
        "-v", "error",
        "-select_streams", "a",
        "-show_packets",
        "-show_entries", "packet=pts_time",
        "-read_intervals", "%+{0}".format(int(window_seconds)),
        "-of", "json",
        output_file
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if result.returncode != 0:
            return False
        probe_data = json.loads(result.stdout) if result.stdout else {}
        packets = probe_data.get("packets", [])
        return len(packets) > 0
    except Exception:
        return False


def validateRecordingFile(output_file, elapsed_seconds):
    if not os.path.exists(output_file):
        return False, "找不到輸出檔案", {"has_video": False, "has_audio": False}

    file_size = os.path.getsize(output_file)
    if file_size < 1024 * 200:
        return False, "輸出檔案過小", {"has_video": False, "has_audio": False}

    ffprobe_bin = resolve_ffprobe_bin(current_path)
    ffmpeg_bin = os.path.join("./", current_path, "ffmpeg")
    cmd = None
    if ffprobe_bin:
        cmd = [
            ffprobe_bin,
            "-v", "error",
            "-show_streams",
            "-of", "json",
            output_file
        ]

    try:
        streams = []
        probe_method = "none"
        probe_error = ""
        video_duration = None
        audio_duration = None
        if cmd:
            result = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=120)
            if result.returncode != 0:
                probe_error = (result.stderr or "ffprobe 檢查失敗").strip()[:200]
            else:
                probe_data = json.loads(result.stdout) if result.stdout else {}
                streams = probe_data.get("streams", [])
                probe_method = "ffprobe"

        has_video = any(s.get("codec_type") == "video" for s in streams)
        has_audio = any(s.get("codec_type") == "audio" for s in streams)

        if not streams:
            video_duration, audio_duration, probe_method, probe_error = probe_av_durations(
                current_path, output_file, ffmpeg_bin=ffmpeg_bin, ffprobe_bin=ffprobe_bin
            )
            has_video = video_duration is not None
            has_audio = audio_duration is not None
        else:
            video_duration, audio_duration, gap_method, gap_error = probe_av_durations(
                current_path, output_file, ffmpeg_bin=ffmpeg_bin, ffprobe_bin=ffprobe_bin
            )
            if probe_error and gap_error:
                probe_error = gap_error
            if gap_method not in ("none", "ffprobe_partial"):
                probe_method = gap_method
            if video_duration is None or audio_duration is None:
                for stream in streams:
                    codec = stream.get("codec_type")
                    duration = stream.get("duration")
                    if codec == "video" and duration is not None:
                        video_duration = float(duration)
                    if codec == "audio" and duration is not None:
                        audio_duration = float(duration)

        if not has_video and not has_audio and probe_error:
            return False, "ffprobe 檢查失敗", {"has_video": False, "has_audio": False}

        if RECORD_MODE == "audio":
            if has_audio:
                return True, "正常(聲播)", {"has_video": False, "has_audio": True}
            return False, "無音訊串流", {"has_video": False, "has_audio": False}

        if has_audio and not has_video:
            return False, "有聲無畫", {"has_video": False, "has_audio": True}
        if not has_video and not has_audio:
            return False, "無音訊與視訊串流", {"has_video": False, "has_audio": False}
        if not has_video:
            return False, "缺少視訊串流", {"has_video": False, "has_audio": has_audio}
        if not has_audio:
            return False, "無音訊串流（疑似開場異常）", {"has_video": True, "has_audio": False}

        start_window = 20
        if elapsed_seconds < start_window:
            start_window = max(5, int(elapsed_seconds))
        if not hasAudioPacketsAtStart(output_file, start_window):
            return False, "開頭無音訊（疑似開場異常）", {"has_video": True, "has_audio": True}

        ok_gap, gap, video_duration, audio_duration = check_av_duration_gap_values(
            video_duration,
            audio_duration,
            MAX_AV_DURATION_GAP_SECONDS,
        )
        stream_info = {
            "has_video": True,
            "has_audio": True,
            "video_duration": video_duration,
            "audio_duration": audio_duration,
            "av_duration_gap": gap,
        }
        if not ok_gap:
            return False, "聲畫時長差異過大（{0:.1f}s）".format(gap), stream_info

        return True, "正常", stream_info
    except Exception as e:
        return False, "檢查例外: {0}".format(e), {"has_video": False, "has_audio": False}

def getHDLiveUrl(url):
    hd_url = hls_hd_variant_url(url)
    if hd_url and isM3UFile(hd_url):
        return hd_url
    return url

def isM3UFile(url):
    try:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        response = urllib.request.urlopen(url, timeout=4, context=ctx)
        content = response.read().decode("UTF-8", "replace")
        return "#EXTM3U" in content
    except Exception:
        return False


def loadCoverCache():
    if not os.path.exists(COVER_CACHE_FILE):
        return {"url_map": {}, "hash_map": {}}
    try:
        with open(COVER_CACHE_FILE, "r", encoding="utf-8") as f:
            cache = json.load(f)
            # Backward compatible: old cache format was {url: file}
            if isinstance(cache, dict) and "url_map" not in cache:
                return {"url_map": cache, "hash_map": {}}
            if not isinstance(cache, dict):
                return {"url_map": {}, "hash_map": {}}
            return {
                "url_map": cache.get("url_map", {}),
                "hash_map": cache.get("hash_map", {})
            }
    except Exception:
        return {"url_map": {}, "hash_map": {}}


def saveCoverCache(cache_data):
    try:
        if not isinstance(cache_data, dict):
            cache_data = {"url_map": {}, "hash_map": {}}
        cache_data.setdefault("url_map", {})
        cache_data.setdefault("hash_map", {})
        with open(COVER_CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(cache_data, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print("** failed to update cover cache", e)


def saveLiveCoverImage(image_url, output_file_stem):
    if image_url == "":
        return
    os.makedirs(COVER_DIR, exist_ok=True)
    cache_data = loadCoverCache()
    url_map = cache_data.get("url_map", {})
    hash_map = cache_data.get("hash_map", {})
    if image_url in url_map:
        print("** skip duplicated live cover", image_url)
        return
    try:
        response = urllib.request.urlopen(image_url, timeout=10)
        image_data = response.read()
        image_hash = hashlib.sha256(image_data).hexdigest()
        if image_hash in hash_map:
            existed_file = hash_map.get(image_hash, "")
            url_map[image_url] = existed_file
            cache_data["url_map"] = url_map
            print("** skip duplicated live cover by content hash", image_url)
            saveCoverCache(cache_data)
            return

        parsed_url = urlparse(image_url)
        _, ext = os.path.splitext(parsed_url.path)
        if ext == "":
            ext = ".jpg"

        image_name = os.path.basename(output_file_stem) + "_liveimg" + ext
        image_file = os.path.join(COVER_DIR, image_name)
        with open(image_file, "wb") as f:
            f.write(image_data)
        url_map[image_url] = image_file
        hash_map[image_hash] = image_file
        cache_data["url_map"] = url_map
        cache_data["hash_map"] = hash_map
        saveCoverCache(cache_data)
        print("** saved live cover", image_file)
    except Exception as e:
        print("** failed to save live cover", e)


def loadJsonFile(filename, default_value):
    if not os.path.exists(filename):
        return default_value
    try:
        with open(filename, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default_value


def saveJsonFile(filename, data):
    try:
        atomic_write_json(filename, data, indent=2)
    except Exception as e:
        print("** failed to save json file", filename, e)


def markRecordingStatus(uid, status, nickname="", output_file="", avatar_url="", liveimg_url="", restart_count=0, last_failure_reason=""):
    active_data = loadJsonFile(ACTIVE_RECORDINGS_FILE, {})
    key = str(RECORDING_KEY)
    if status == "start":
        active_data[key] = {
            "uid": str(uid),
            "nickname": nickname,
            "output_file": output_file,
            "started_at": datetime.now().isoformat(timespec="seconds"),
            "avatar_url": avatar_url,
            "liveimg_url": liveimg_url,
            "restart_count": int(restart_count),
            "last_failure_reason": last_failure_reason or "-",
            "mode": RECORD_MODE,
            "kind": OUTPUT_KIND,
        }
    elif status == "end":
        if key in active_data:
            del active_data[key]
    saveJsonFile(ACTIVE_RECORDINGS_FILE, active_data)


def appendRecordingHistory(uid, nickname, output_file, elapsed_seconds, success, reason, stream_info, restart_count, failure_category):
    history_data = loadJsonFile(RECORDING_HISTORY_FILE, [])
    history_data.append({
        "uid": str(uid),
        "nickname": nickname,
        "output_file": output_file,
        "elapsed_seconds": int(elapsed_seconds),
        "success": bool(success),
        "reason": reason,
        "failure_category": failure_category,
        "restart_count": int(restart_count),
        "has_video": bool(stream_info.get("has_video", False)),
        "has_audio": bool(stream_info.get("has_audio", False)),
        "stall_seconds": STALL_SECONDS,
        "min_segment_seconds": MIN_SEGMENT_SECONDS,
        "mode": RECORD_MODE,
        "kind": OUTPUT_KIND,
        "ended_at": datetime.now().isoformat(timespec="seconds")
    })
    history_data = history_data[-200:]
    saveJsonFile(RECORDING_HISTORY_FILE, history_data)

# Alpha4 foundation: start recording only when lock file is not exists.
ctypes.windll.kernel32.SetConsoleTitleW(WINDOW_TITLE)

lock_file = None

oRecorder = ttpLangLiveRecorder()

oRecorder.quickedit(0)
applyRecorderConfig()

def refresh_source_info():
    if RECORD_MODE == "audio":
        url, sid, nick, avatar = oRecorder.getAudioLiveInfo(langlive_id)
        return url, sid, nick, avatar, "", ""
    return oRecorder.getLiveInfo(langlive_id)


def create_lock(session_id):
    """Alpha4 / LangAudioRecorder_v1: write {uid}_{session}.lock; refuse if already present."""
    global lock_file
    path = oRecorder.getLockFile(langlive_id, session_id)
    if os.path.exists(path):
        print("[lock] already exists, skip second recorder:", os.path.basename(path))
        return False
    try:
        # O_EXCL: Alpha5 hardening for dual-checker race (Audio used plain open).
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        try:
            os.write(
                fd,
                ("%s %s\n" % (langlive_id, datetime.now().isoformat(timespec="seconds"))).encode("utf-8"),
            )
        finally:
            os.close(fd)
        lock_file = path
        print("[lock] created", os.path.basename(lock_file))
        return True
    except FileExistsError:
        print("[lock] race lost, skip second recorder:", os.path.basename(path))
        return False
    except Exception as e:
        print("[lock] create_failed", e)
        return False


def remove_lock():
    global lock_file
    if lock_file and os.path.exists(lock_file):
        try:
            os.remove(lock_file)
            print("[lock] removed", os.path.basename(lock_file))
        except Exception as e:
            print("[lock] remove_failed", e)
    lock_file = None


try:
  if RECORD_MODE == "audio":
    live_url, session_id, nickname, avatar_url = oRecorder.getAudioLiveInfo(langlive_id)
    liveimg_url, flv_url = "", ""
  else:
    live_url, session_id, nickname, avatar_url, liveimg_url, flv_url = oRecorder.getLiveInfo(langlive_id)

  if live_url != False and live_url != '':
    if not create_lock(session_id):
        sys.exit(0)

    output_file = oRecorder.getOutputFile(langlive_id, kind=OUTPUT_KIND, output_dir=ACTIVE_OUTPUT_ROOT)

    total_elapsed = 0
    final_success = False
    verify_reason = "錄影未完成"
    stream_info = {"has_video": False, "has_audio": False}
    restart_count = 0
    last_failure_category = "other"
    current_output_file = output_file
    current_nickname = nickname
    current_avatar_url = avatar_url
    current_liveimg_url = liveimg_url
    disk_switched = False

    # Mark active immediately so checker will not launch a second window
    # while cover download / HD probe is still running.
    markRecordingStatus(
        langlive_id,
        "start",
        current_nickname,
        current_output_file,
        current_avatar_url,
        current_liveimg_url,
        restart_count=restart_count,
        last_failure_reason=verify_reason
    )

    cover_url = liveimg_url
    if cover_url == "":
        cover_url = avatar_url
    saveLiveCoverImage(cover_url, os.path.splitext(output_file)[0])

    orig_hls = live_url if is_hls_url(live_url) else ""
    hd_url = ""
    if RECORD_MODE != "audio" and orig_hls:
        hd_url = getHDLiveUrl(orig_hls)
    if hd_url and hd_url != orig_hls:
        print("** start with HD", hd_url)
    source_ladder = build_source_ladder(orig_hls or live_url, flv_url, hd_url if hd_url != orig_hls else "")
    if source_ladder:
        live_url = source_ladder[0][1]
        print("** source ladder:", ", ".join("%s=%s" % (kind, url) for kind, url in source_ladder))

    open_fail_exhausted_rounds = 0
    try:
        while restart_count <= MAX_STALL_RESTARTS:
            source_kind = "FLV" if (not is_hls_url(live_url)) else ("HLS-HD" if "_s3/" in live_url else "HLS")
            print("** source:", source_kind, live_url)
            print("** writing to:", current_output_file)
            success, elapsed_seconds, stalled, av_gap_abort, open_failed, disk_full_abort = doLiveRecording(
                live_url, current_output_file
            )
            total_elapsed += elapsed_seconds

            verify_success, verify_reason, stream_info = validateRecordingFile(current_output_file, elapsed_seconds)
            if success and verify_success:
                final_success = True
                break

            # Remove 0-byte empty segment files left by failed/aborted attempts.
            if cleanup_empty_file(current_output_file):
                print("** removed 0-byte empty segment:", current_output_file)

            if disk_full_abort:
                verify_reason = "磁碟空間不足，嘗試換碟續錄"
                last_failure_category = "disk_full"
                # Keep a playable finished segment as a successful partial history row.
                if verify_success:
                    appendRecordingHistory(
                        langlive_id,
                        current_nickname,
                        current_output_file,
                        elapsed_seconds,
                        True,
                        "磁碟切換前段落完成",
                        stream_info,
                        restart_count,
                        "disk_switch",
                    )
                    final_success = True

                can_switch = bool(FALLBACK_OUTPUT_ROOT) and (
                    os.path.abspath(ACTIVE_OUTPUT_ROOT) != os.path.abspath(FALLBACK_OUTPUT_ROOT)
                )
                if can_switch and disk_has_min_free(FALLBACK_OUTPUT_ROOT, DISK_MIN_FREE_BYTES):
                    ACTIVE_OUTPUT_ROOT = FALLBACK_OUTPUT_ROOT
                    disk_switched = True
                    print("** switched output root ->", ACTIVE_OUTPUT_ROOT)
                    restart_count += 1
                    if restart_count > MAX_STALL_RESTARTS:
                        verify_reason = "卡住重啟次數超過上限"
                        last_failure_category = "restart_limit"
                        break
                    current_output_file = oRecorder.getOutputFile(
                        langlive_id, kind=OUTPUT_KIND, output_dir=ACTIVE_OUTPUT_ROOT
                    )
                    if os.path.exists(current_output_file):
                        base, ext = os.path.splitext(current_output_file)
                        current_output_file = "{0}_r{1}{2}".format(base, restart_count, ext)
                    print("** new output file after disk switch:", current_output_file)
                    markRecordingStatus(
                        langlive_id,
                        "start",
                        current_nickname,
                        current_output_file,
                        current_avatar_url,
                        current_liveimg_url,
                        restart_count=restart_count,
                        last_failure_reason=verify_reason,
                    )
                    time.sleep(1)
                    continue

                verify_reason = "磁碟空間不足（含備援碟無法續寫）"
                last_failure_category = "disk_full"
                break

            if open_failed:
                verify_reason = "來源開啟失敗（連線/DNS）"
            last_failure_category = classify_failure_reason(verify_reason, stalled=stalled)
            should_restart = stalled or av_gap_abort or open_failed

            if not should_restart:
                break

            restart_count += 1
            if restart_count > MAX_STALL_RESTARTS:
                verify_reason = "卡住重啟次數超過上限"
                last_failure_category = "restart_limit"
                break

            print("** restart attempt #%s" % restart_count)
            retry_delay = FAST_RETRY_DELAY_SECONDS
            # P1 optimization: always check API live_status immediately before trying fallback ladder.
            live_url_retry, session_id_retry, nickname_retry, avatar_retry, liveimg_retry, flv_retry = (
                refresh_source_info()
            )
            if live_url_retry == False or live_url_retry == "":
                verify_reason = "重啟時直播已結束"
                last_failure_category = "live_ended"
                break
            flv_url = flv_retry or flv_url
            current_nickname = nickname_retry or current_nickname
            current_avatar_url = avatar_retry
            current_liveimg_url = liveimg_retry

            if open_failed:
                # Try fallback URLs in ladder using lightweight HTTP/m3u8 pre-flight probe first.
                found_alive = False
                cand_url = live_url
                while True:
                    next_kind, next_url = next_source_on_open_fail(cand_url, source_ladder)
                    if not next_url:
                        break
                    alive, probe_msg = probe_stream_url_alive(next_url, timeout=3.0)
                    print("** preflight %s (%s): %s" % (next_kind, probe_msg, next_url))
                    if alive:
                        live_url = next_url
                        found_alive = True
                        break
                    cand_url = next_url

                if not found_alive:
                    open_fail_exhausted_rounds += 1
                    if open_fail_exhausted_rounds >= MAX_OPEN_FAIL_EXHAUSTED_ROUNDS:
                        print(
                            "** open fail exhausted %s rounds, stop (treat as live ended)"
                            % open_fail_exhausted_rounds
                        )
                        verify_reason = "來源持續無法開啟（串流可能已結束）"
                        last_failure_category = "live_ended"
                        break
                    retry_delay = get_retry_delay_seconds(
                        restart_count,
                        FAST_RETRY_LIMIT,
                        FAST_RETRY_DELAY_SECONDS,
                        BACKOFF_BASE_SECONDS,
                        BACKOFF_MAX_SECONDS,
                    )
                    orig_hls = live_url_retry if is_hls_url(live_url_retry) else orig_hls
                    hd_url = getHDLiveUrl(orig_hls) if orig_hls else hd_url
                    source_ladder = build_source_ladder(
                        orig_hls or live_url_retry, flv_url, hd_url if hd_url != orig_hls else ""
                    )
                    live_url = source_ladder[0][1] if source_ladder else live_url_retry
            else:
                open_fail_exhausted_rounds = 0
                retry_delay = get_retry_delay_seconds(
                    restart_count,
                    FAST_RETRY_LIMIT,
                    FAST_RETRY_DELAY_SECONDS,
                    BACKOFF_BASE_SECONDS,
                    BACKOFF_MAX_SECONDS,
                )

            print("** retry delay: %ss" % retry_delay)
            time.sleep(retry_delay)

            # Re-pick root in case primary recovered or fallback is preferred.
            ACTIVE_OUTPUT_ROOT, _kind = pick_output_root(
                PRIMARY_OUTPUT_ROOT, FALLBACK_OUTPUT_ROOT, DISK_MIN_FREE_BYTES
            )
            current_output_file = oRecorder.getOutputFile(
                langlive_id, kind=OUTPUT_KIND, output_dir=ACTIVE_OUTPUT_ROOT
            )
            if os.path.exists(current_output_file):
                base, ext = os.path.splitext(current_output_file)
                current_output_file = "{0}_r{1}{2}".format(base, restart_count, ext)
            print("** new output file: %s" % current_output_file)
            markRecordingStatus(
                langlive_id,
                "start",
                current_nickname,
                current_output_file,
                current_avatar_url,
                current_liveimg_url,
                restart_count=restart_count,
                last_failure_reason=verify_reason
            )
    finally:
        markRecordingStatus(langlive_id, "end")

    print("** record validation:", verify_reason)
    # Normal end of stream is success, not failure (duty / gate).
    if last_failure_category == "live_ended":
        final_success = True
        if not verify_reason or verify_reason in ("錄影未完成", "-"):
            verify_reason = "直播已結束"
    elif final_success:
        last_failure_category = "none" if not disk_switched else "disk_switch"
    if disk_switched and final_success and verify_reason == "錄影未完成":
        verify_reason = "已換碟續錄完成"
    appendRecordingHistory(
        langlive_id,
        current_nickname,
        current_output_file,
        total_elapsed,
        final_success,
        verify_reason,
        stream_info,
        restart_count,
        last_failure_category
    )
finally:
    remove_lock()
    cleanup_old_logs(os.path.join(current_path, "log"))
