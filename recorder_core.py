#!/usr/bin/python
# coding=utf-8

import json
import os
import re
import subprocess
import tempfile
import time
from copy import deepcopy


DEFAULT_RECORDER_CONFIG = {
    "stall_seconds": 20,
    "max_stall_restarts": 20,
    "stall_check_after_seconds": 30,
    "min_segment_seconds": 120,
    "fast_retry_limit": 3,
    "fast_retry_delay_seconds": 2,
    "backoff_base_seconds": 5,
    "backoff_max_seconds": 60,
    "output_mode": "remux",
    "max_av_duration_gap_seconds": 1.0,
    "av_gap_consecutive_count": 2,
    "av_check_interval_seconds": 3,
    "audio_only_probe_fail_count": 1,
    "video_only_probe_fail_count": 2,
    "ffmpeg_loglevel": "error",
    "ffmpeg_reconnect": False,
    "use_dns_fallback_proxy": False,
    "output_dir": "",
    "fallback_output_dir": r"G:\LangLiveRecorder_Alpha5",
    "disk_min_free_mb": 2048,
    "disk_check_interval_seconds": 15,
}

OUTPUT_MODES = ("copy", "remux")
FFMPEG_LOGLEVELS = (
    "quiet", "panic", "fatal", "error", "warning", "info", "verbose", "debug", "trace",
)
FFMPEG_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; WOW64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/54.0.2840.99 Safari/537.36"
)
FFMPEG_HEADERS = (
    "Referer: https://www.lang.live/\r\n"
    "Origin: https://www.lang.live\r\n"
    "Cookie: licenseUID=eF9e9f798fedD28ee49Df472DE957B"
)


def _to_int(value, default):
    try:
        return int(value)
    except Exception:
        return int(default)


def _to_float(value, default):
    try:
        return float(value)
    except Exception:
        return float(default)


def clamp(value, minimum, maximum):
    return max(minimum, min(maximum, value))


def normalize_recorder_config(raw_cfg):
    cfg = deepcopy(DEFAULT_RECORDER_CONFIG)
    source = raw_cfg or {}
    output_mode = source.get("output_mode", cfg["output_mode"])
    for key, default in DEFAULT_RECORDER_CONFIG.items():
        if key in (
            "output_mode",
            "max_av_duration_gap_seconds",
            "ffmpeg_loglevel",
            "ffmpeg_reconnect",
            "use_dns_fallback_proxy",
            "output_dir",
            "fallback_output_dir",
        ):
            continue
        cfg[key] = _to_int(source.get(key, default), default)

    # Safety bounds: avoid pathological settings that break recorder loops.
    cfg["stall_seconds"] = clamp(cfg["stall_seconds"], 1, 300)
    cfg["max_stall_restarts"] = clamp(cfg["max_stall_restarts"], 0, 200)
    cfg["stall_check_after_seconds"] = clamp(cfg["stall_check_after_seconds"], 0, 600)
    cfg["min_segment_seconds"] = clamp(cfg["min_segment_seconds"], 10, 3600)
    cfg["fast_retry_limit"] = clamp(cfg["fast_retry_limit"], 0, 50)
    cfg["fast_retry_delay_seconds"] = clamp(cfg["fast_retry_delay_seconds"], 1, 120)
    cfg["backoff_base_seconds"] = clamp(cfg["backoff_base_seconds"], 1, 300)
    cfg["backoff_max_seconds"] = clamp(cfg["backoff_max_seconds"], 1, 3600)
    if cfg["backoff_max_seconds"] < cfg["backoff_base_seconds"]:
        cfg["backoff_max_seconds"] = cfg["backoff_base_seconds"]
    cfg["max_av_duration_gap_seconds"] = round(clamp(
        _to_float(source.get("max_av_duration_gap_seconds", cfg["max_av_duration_gap_seconds"]),
                  cfg["max_av_duration_gap_seconds"]),
        0.5,
        600.0,
    ), 2)
    cfg["av_gap_consecutive_count"] = clamp(
        _to_int(source.get("av_gap_consecutive_count", cfg["av_gap_consecutive_count"]),
                cfg["av_gap_consecutive_count"]),
        1,
        10,
    )
    cfg["av_check_interval_seconds"] = clamp(
        _to_int(source.get("av_check_interval_seconds", cfg["av_check_interval_seconds"]),
                cfg["av_check_interval_seconds"]),
        3,
        1800,
    )
    cfg["audio_only_probe_fail_count"] = clamp(
        _to_int(source.get("audio_only_probe_fail_count", cfg["audio_only_probe_fail_count"]),
                cfg["audio_only_probe_fail_count"]),
        1,
        20,
    )
    cfg["video_only_probe_fail_count"] = clamp(
        _to_int(source.get("video_only_probe_fail_count", cfg["video_only_probe_fail_count"]),
                cfg["video_only_probe_fail_count"]),
        1,
        20,
    )
    cfg["output_mode"] = normalize_output_mode(output_mode)
    cfg["ffmpeg_loglevel"] = normalize_ffmpeg_loglevel(
        source.get("ffmpeg_loglevel", cfg["ffmpeg_loglevel"])
    )
    cfg["ffmpeg_reconnect"] = normalize_ffmpeg_reconnect(
        source.get("ffmpeg_reconnect", cfg["ffmpeg_reconnect"])
    )
    cfg["use_dns_fallback_proxy"] = normalize_ffmpeg_reconnect(
        source.get("use_dns_fallback_proxy", cfg["use_dns_fallback_proxy"])
    )
    cfg["output_dir"] = str(source.get("output_dir", cfg["output_dir"]) or "").strip()
    cfg["fallback_output_dir"] = str(
        source.get("fallback_output_dir", cfg["fallback_output_dir"]) or ""
    ).strip()
    cfg["disk_min_free_mb"] = clamp(
        _to_int(source.get("disk_min_free_mb", cfg["disk_min_free_mb"]), cfg["disk_min_free_mb"]),
        100,
        1024 * 1024,
    )
    cfg["disk_check_interval_seconds"] = clamp(
        _to_int(
            source.get("disk_check_interval_seconds", cfg["disk_check_interval_seconds"]),
            cfg["disk_check_interval_seconds"],
        ),
        5,
        600,
    )
    return cfg


def normalize_ffmpeg_loglevel(value):
    level = str(value or "error").strip().lower()
    if level not in FFMPEG_LOGLEVELS:
        return "error"
    return level


def normalize_ffmpeg_reconnect(value):
    if isinstance(value, bool):
        return value
    text = str(value or "true").strip().lower()
    return text not in ("0", "false", "no", "off")


def normalize_output_mode(value):
    mode = str(value or "remux").strip().lower()
    if mode not in OUTPUT_MODES:
        return "remux"
    return mode


def is_hls_url(url):
    text = str(url or "").lower()
    return ".m3u8" in text or "playlist.m3u8" in text


def is_flv_url(url):
    text = str(url or "").lower()
    return text.endswith(".flv") or ".flv?" in text


def hls_hd_variant_url(url):
    text = str(url or "")
    if not is_hls_url(text):
        return ""
    hd_url = re.sub(r"/(\d+Y)/(playlist)\.m3u8(.*)", r"/\1_s3/\2.m3u8", text)
    if hd_url == text:
        return ""
    return hd_url


def build_source_ladder(hls_url, flv_url="", hd_url=""):
    """Prefer HD playlist, then original HLS, then FLV."""
    ladder = []
    seen = set()

    def add(kind, url):
        item = str(url or "").strip()
        if not item or item in seen:
            return
        seen.add(item)
        ladder.append((kind, item))

    add("hls_hd", hd_url)
    add("hls", hls_url)
    add("flv", flv_url)
    return ladder


def next_source_on_open_fail(current_url, ladder):
    urls = [item[1] for item in ladder]
    try:
        index = urls.index(current_url)
    except ValueError:
        return ladder[0] if ladder else (None, None)
    if index + 1 < len(ladder):
        return ladder[index + 1]
    return (None, None)


def build_ffmpeg_record_cmd(
    ffmpeg_bin,
    live_url,
    output_file,
    output_mode="remux",
    ffmpeg_loglevel="error",
    ffmpeg_reconnect=False,
    http_proxy="",
):
    mode = normalize_output_mode(output_mode)
    loglevel = normalize_ffmpeg_loglevel(ffmpeg_loglevel)
    cmd = [ffmpeg_bin]
    if mode == "remux":
        cmd.extend(["-fflags", "+genpts+discardcorrupt"])
    # HLS-only demuxer option; invalid for FLV/other inputs.
    if is_hls_url(live_url):
        cmd.extend(["-m3u8_hold_counters", "8"])
    cmd.extend([
        "-rw_timeout", "10000000",
        "-hide_banner",
        "-loglevel", loglevel,
        "-stats",
    ])
    if normalize_ffmpeg_reconnect(ffmpeg_reconnect):
        cmd.extend([
            "-reconnect", "1",
            "-reconnect_at_eof", "1",
            "-reconnect_streamed", "1",
            "-reconnect_delay_max", "5",
        ])
    if http_proxy:
        cmd.extend(["-http_proxy", str(http_proxy)])
    cmd.extend([
        "-user_agent", FFMPEG_USER_AGENT,
        "-headers", FFMPEG_HEADERS,
        "-i", live_url,
    ])
    if mode == "remux":
        # Muxer/output options must come after -i (otherwise ffmpeg exits immediately).
        cmd.extend([
            "-avoid_negative_ts", "make_zero",
            "-max_muxing_queue_size", "1024",
            "-map", "0:v:0?",
            "-map", "0:a:0?",
        ])
    cmd.extend(["-c", "copy", "-y", output_file])
    return cmd


# Categories that mean a normal / expected end — not OPS failures.
NON_FAILURE_CATEGORIES = frozenset({"none", "live_ended", "disk_switch"})

def is_success_record(record):
    """Treat live_ended (and marked success) as successful for UI / gate."""
    if not isinstance(record, dict):
        return False
    if record.get("success") is True:
        return True
    cat = str(record.get("failure_category", "") or "").strip().lower()
    return cat in ("live_ended",)


def normalize_audio_record_engine(value):
    """audio launch path: bypass (loopback/dshow) or hls (ttp_recorder)."""
    text = str(value or "bypass").strip().lower()
    if text in ("hls", "ffmpeg", "recorder", "stream"):
        return "hls"
    return "bypass"


def stop_recording_by_uid(uid, project_dir=None):
    """
    Alpha4-style stop: taskkill by window title (no stop.bat).
    Alpha5 titles: A5-LIVE / A5-AUDIO / A5-BYPASS (+ optional BAK).
    Also clears active_recordings keys and {uid}_*.lock so the same session can relaunch.
    """
    uid = str(uid).strip()
    if not uid:
        return False
    root = project_dir or os.getcwd()
    titles = (
        "A5-LIVE {0}".format(uid),
        "A5-AUDIO {0}".format(uid),
        "A5-BYPASS {0}".format(uid),
        "A5-BAK-Y {0}".format(uid),
        "A5-BAK-A {0}".format(uid),
        "TTP {0}".format(uid),  # legacy Alpha4
    )
    for title in titles:
        try:
            subprocess.call(
                'taskkill /FI "WINDOWTITLE eq {0}" /T /F'.format(title),
                cwd=root,
                shell=True,
            )
        except Exception:
            pass
    # Drop active markers
    active_path = os.path.join(root, "data", "active_recordings.json")
    try:
        if os.path.exists(active_path):
            with open(active_path, "r", encoding="utf-8") as f:
                active = json.load(f)
            if isinstance(active, dict):
                for key in list(active.keys()):
                    if key == uid or key.startswith(uid + "_"):
                        del active[key]
                with open(active_path, "w", encoding="utf-8") as f:
                    json.dump(active, f, ensure_ascii=False, indent=2)
    except Exception:
        pass
    # Drop Alpha4-style session locks for this room
    try:
        prefix = uid + "_"
        for name in os.listdir(root):
            if name.startswith(prefix) and name.endswith(".lock"):
                try:
                    os.remove(os.path.join(root, name))
                except Exception:
                    pass
    except Exception:
        pass
    return True


def classify_failure_reason(reason_text, stalled=False):
    text = (reason_text or "").lower()
    reason = reason_text or ""
    if stalled:
        return "network_stall"
    if "直播已結束" in reason:
        return "live_ended"
    if "來源開啟失敗" in reason or "connection" in text or "-138" in text:
        return "source_open_failed"
    if "404" in text or "not found" in text:
        return "source_404"
    if "開頭無音訊" in reason or "無音訊串流" in reason:
        return "audio_start_missing"
    if "有聲無畫" in reason or "缺少視訊串流" in reason:
        return "video_missing"
    if "聲畫時長差異" in reason:
        return "av_duration_mismatch"
    if "磁碟" in reason or "no space" in text or "enospc" in text or "disk" in text:
        return "disk_full"
    if "輸出檔案過小" in reason or "找不到輸出檔案" in reason:
        return "output_small_or_missing"
    if "ffprobe" in reason:
        return "probe_failed"
    return "other"


def is_source_open_failure(returncode, elapsed_seconds, output_size, max_elapsed_seconds=45, min_ok_bytes=64 * 1024):
    """ffmpeg exits quickly with no/tiny output → treat as restartable open/network failure."""
    if returncode is None or int(returncode) == 0:
        return False
    if int(elapsed_seconds) > int(max_elapsed_seconds):
        return False
    return int(output_size or 0) < int(min_ok_bytes)


def looks_like_source_open_error(stderr_text):
    """ffmpeg HLS/HTTP open failures (EOF/404/…) — not a mid-stream stall."""
    text = (stderr_text or "").lower()
    if not text:
        return False
    markers = (
        "error opening input",
        "error opening input file",
        "error opening input files",
        "end of file",
        "server returned 404",
        "server returned 403",
        "http error 404",
        "http error 403",
        "404 not found",
        "failed to open",
        "invalid data found when processing input",
        "input/output error",
    )
    return any(m in text for m in markers)


def get_retry_delay_seconds(restart_count, fast_retry_limit, fast_retry_delay_seconds, backoff_base_seconds, backoff_max_seconds):
    if restart_count <= fast_retry_limit:
        return fast_retry_delay_seconds
    backoff_step = restart_count - fast_retry_limit
    delay = backoff_base_seconds * (2 ** (backoff_step - 1))
    return min(delay, backoff_max_seconds)


def should_rotate_segment(elapsed_seconds, min_segment_seconds):
    return int(elapsed_seconds) >= int(min_segment_seconds)


def stream_duration_seconds(stream):
    if not isinstance(stream, dict):
        return None
    duration = stream.get("duration")
    if duration is None:
        return None
    try:
        value = float(duration)
    except (TypeError, ValueError):
        return None
    if value < 0:
        return None
    return value


def check_av_duration_gap(streams, max_gap_seconds=30):
    video_duration = None
    audio_duration = None
    for stream in streams or []:
        codec = stream.get("codec_type")
        duration = stream_duration_seconds(stream)
        if duration is None:
            continue
        if codec == "video":
            video_duration = duration
        elif codec == "audio":
            audio_duration = duration
    return check_av_duration_gap_values(video_duration, audio_duration, max_gap_seconds)


def check_av_duration_gap_values(video_duration, audio_duration, max_gap_seconds=30):
    if video_duration is None or audio_duration is None:
        return True, None, video_duration, audio_duration
    gap = abs(float(video_duration) - float(audio_duration))
    return gap <= float(max_gap_seconds), gap, video_duration, audio_duration


def is_audio_only_partial_probe(video_duration, audio_duration, probe_error=""):
    if probe_error:
        return False
    return audio_duration is not None and video_duration is None


def next_audio_only_probe_streak(streak, video_duration, audio_duration, probe_error=""):
    if is_audio_only_partial_probe(video_duration, audio_duration, probe_error):
        return streak + 1
    return 0


def is_video_only_partial_probe(video_duration, audio_duration, probe_error=""):
    if probe_error:
        return False
    return video_duration is not None and audio_duration is None


def next_video_only_probe_streak(streak, video_duration, audio_duration, probe_error=""):
    if is_video_only_partial_probe(video_duration, audio_duration, probe_error):
        return streak + 1
    return 0


def disk_free_bytes(path):
    """Return free bytes for the drive/volume containing path, or None on error."""
    try:
        import shutil

        target = path or os.getcwd()
        # disk_usage needs an existing path on Windows; walk up if needed.
        probe = os.path.abspath(target)
        while probe and not os.path.exists(probe):
            parent = os.path.dirname(probe)
            if parent == probe:
                break
            probe = parent
        if not probe or not os.path.exists(probe):
            probe = os.path.abspath(os.sep)
        return int(shutil.disk_usage(probe).free)
    except Exception:
        return None


def disk_has_min_free(path, min_free_bytes):
    free = disk_free_bytes(path)
    if free is None:
        return True  # unknown: do not block recording
    return free >= int(min_free_bytes)


def ensure_dir(path):
    path = os.path.abspath(path)
    os.makedirs(path, exist_ok=True)
    return path


def resolve_output_roots(primary_dir, fallback_dir, default_primary):
    primary = (primary_dir or "").strip() or default_primary
    fallback = (fallback_dir or "").strip()
    primary = ensure_dir(primary)
    if fallback:
        try:
            fallback = ensure_dir(fallback)
        except Exception:
            fallback = ""
    return primary, fallback


def pick_output_root(primary, fallback, min_free_bytes):
    """Prefer primary when space is OK; otherwise fallback if usable."""
    if disk_has_min_free(primary, min_free_bytes):
        return primary, "primary"
    if fallback and os.path.abspath(fallback) != os.path.abspath(primary):
        if disk_has_min_free(fallback, min_free_bytes):
            return fallback, "fallback"
    # Last resort: still use primary (may fail soon) so caller can surface errors.
    return primary, "primary_low"


def looks_like_disk_full_error(text):
    blob = (text or "").lower()
    needles = (
        "no space left",
        "enospc",
        "not enough space",
        "disk full",
        "there is not enough space",
        "空間不足",
        "磁碟空間",
    )
    return any(n in blob for n in needles)


def resolve_ffprobe_bin(base_path):
    candidates = [
        os.path.join(base_path, "ffprobe"),
        os.path.join(base_path, "ffprobe.exe"),
    ]
    for candidate in candidates:
        if os.path.isfile(candidate):
            return candidate
    return None


def resolve_ffmpeg_bin(base_path):
    candidates = [
        os.path.join(base_path, "ffmpeg"),
        os.path.join(base_path, "ffmpeg.exe"),
    ]
    for candidate in candidates:
        if os.path.isfile(candidate):
            return candidate
    return None


def parse_timestamp_seconds(value):
    text = str(value or "").strip()
    if not text:
        return None
    try:
        if ":" not in text:
            seconds = float(text)
            return seconds if seconds >= 0 else None
        parts = text.split(":")
        parts = [float(p) for p in parts]
        if len(parts) == 3:
            return parts[0] * 3600 + parts[1] * 60 + parts[2]
        if len(parts) == 2:
            return parts[0] * 60 + parts[1]
    except (TypeError, ValueError):
        return None
    return None


def probe_stream_duration_via_ffmpeg(ffmpeg_bin, output_file, map_spec, timeout_seconds=600):
    if not ffmpeg_bin or not os.path.exists(output_file):
        return None
    cmd = [
        ffmpeg_bin,
        "-hide_banner",
        "-i", output_file,
        "-map", map_spec,
        "-c", "copy",
        "-f", "null",
        "-",
    ]
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout_seconds,
            check=False,
        )
    except (subprocess.TimeoutExpired, OSError):
        return None
    times = re.findall(r"time=\s*([\d:.]+)", result.stderr or "")
    if not times:
        return None
    return parse_timestamp_seconds(times[-1])


def probe_av_durations(base_path, output_file, ffmpeg_bin=None, ffprobe_bin=None):
    ffmpeg_bin = ffmpeg_bin or resolve_ffmpeg_bin(base_path)
    ffprobe_bin = ffprobe_bin or resolve_ffprobe_bin(base_path)
    method = "none"
    error = ""

    if ffprobe_bin:
        cmd = [
            ffprobe_bin,
            "-v", "error",
            "-show_streams",
            "-of", "json",
            output_file,
        ]
        try:
            result = subprocess.run(cmd, capture_output=True, text=True, errors="replace", check=False, timeout=120)
            if result.returncode == 0 and result.stdout:
                streams = json.loads(result.stdout).get("streams", [])
                ok, gap, video_duration, audio_duration = check_av_duration_gap(streams, 30)
                if video_duration is not None and audio_duration is not None:
                    return video_duration, audio_duration, "ffprobe", ""
                method = "ffprobe_partial"
            else:
                error = (result.stderr or "ffprobe failed").strip()[:200]
        except (subprocess.TimeoutExpired, OSError, json.JSONDecodeError) as exc:
            error = str(exc)

    if ffmpeg_bin:
        video_duration = probe_stream_duration_via_ffmpeg(ffmpeg_bin, output_file, "0:v:0")
        audio_duration = probe_stream_duration_via_ffmpeg(ffmpeg_bin, output_file, "0:a:0")
        if video_duration is not None and audio_duration is not None:
            return video_duration, audio_duration, "ffmpeg_decode", error
        if not error:
            error = "ffmpeg decode probe missing stream durations"

    return None, None, method, error


def probe_av_durations_ffprobe(base_path, output_file, ffprobe_bin=None, timeout_seconds=8):
    """Fast in-recording probe; requires ffprobe (typically one TS segment interval)."""
    ffprobe_bin = ffprobe_bin or resolve_ffprobe_bin(base_path)
    if not ffprobe_bin:
        return None, None, "none", "ffprobe_missing"
    if not os.path.exists(output_file):
        return None, None, "none", "file_missing"
    cmd = [
        ffprobe_bin,
        "-v", "error",
        "-show_entries", "stream=codec_type,duration",
        "-of", "json",
        output_file,
    ]
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            errors="replace",
            check=False,
            timeout=timeout_seconds,
        )
        if result.returncode != 0:
            return None, None, "ffprobe", (result.stderr or "ffprobe failed").strip()[:200]
        streams = json.loads(result.stdout or "{}").get("streams", [])
        video_duration = None
        audio_duration = None
        for stream in streams:
            codec = stream.get("codec_type")
            duration = stream_duration_seconds(stream)
            if duration is None:
                continue
            if codec == "video":
                video_duration = duration
            elif codec == "audio":
                audio_duration = duration
        if video_duration is None or audio_duration is None:
            return video_duration, audio_duration, "ffprobe_partial", ""
        return video_duration, audio_duration, "ffprobe", ""
    except (subprocess.TimeoutExpired, OSError, json.JSONDecodeError) as exc:
        return None, None, "ffprobe", str(exc)


def atomic_write_json(path, data, indent=2):
    """Write JSON atomically via a same-directory temp file and os.replace."""
    target = os.path.abspath(path)
    parent = os.path.dirname(target)
    if parent:
        os.makedirs(parent, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".tmp_", suffix=".json", dir=parent or ".")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=indent)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, target)
        return True
    except Exception:
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except OSError:
            pass
        raise


def cleanup_old_logs(log_dir, max_files=200, max_age_days=14):
    """Prune old ffmpeg log files beyond max_age_days or max_files."""
    if not log_dir or not os.path.isdir(log_dir):
        return 0
    now = time.time()
    cutoff = now - max(1, int(max_age_days)) * 86400
    entries = []
    try:
        for name in os.listdir(log_dir):
            if not (name.startswith("ffmpeg-") and name.endswith(".log")):
                continue
            full = os.path.join(log_dir, name)
            try:
                st = os.stat(full)
                if os.path.isfile(full):
                    entries.append((st.st_mtime, full))
            except OSError:
                continue
    except OSError:
        return 0

    removed = 0
    kept = []
    for mtime, full in entries:
        if mtime < cutoff:
            try:
                os.remove(full)
                removed += 1
            except OSError:
                kept.append((mtime, full))
        else:
            kept.append((mtime, full))

    if max_files and len(kept) > int(max_files):
        kept.sort(key=lambda item: item[0], reverse=True)
        for _mtime, full in kept[int(max_files):]:
            try:
                os.remove(full)
                removed += 1
            except OSError:
                pass
    return removed


def cleanup_empty_file(path):
    """Delete a 0-byte failed segment file if it exists; return True if removed."""
    if not path:
        return False
    try:
        if os.path.isfile(path) and os.path.getsize(path) == 0:
            os.remove(path)
            return True
    except OSError:
        pass
    return False


def probe_stream_url_alive(url, timeout=3.0):
    """Fast HTTP/m3u8 pre-flight check (<1s-3s) before spawning ffmpeg on retry."""
    import ssl
    import urllib.error
    import urllib.request

    if not url or not str(url).startswith(("http://", "https://")):
        return False, "invalid_url"
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": FFMPEG_USER_AGENT,
            "Referer": "https://www.lang.live/",
            "Origin": "https://www.lang.live",
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, context=ctx, timeout=timeout) as resp:
            status = getattr(resp, "status", None)
            if status is None and hasattr(resp, "getcode"):
                status = resp.getcode()
            if status != 200:
                return False, f"http_{status}"
            if is_hls_url(url):
                body = resp.read(65536).decode("utf-8", errors="replace")
                if "#EXTM3U" not in body:
                    return False, "invalid_m3u8"
                if "#EXT-X-ENDLIST" in body:
                    return False, "hls_endlist"
            return True, "ok"
    except urllib.error.HTTPError as exc:
        return False, f"http_{exc.code}"
    except Exception as exc:
        return False, str(exc)[:120]
