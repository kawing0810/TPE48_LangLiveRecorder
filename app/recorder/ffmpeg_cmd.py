#!/usr/bin/python
# coding=utf-8
"""FFmpeg command builder, source ladder, URL preflight, and A/V duration probes."""

import json
import os
import re
import ssl
import subprocess
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse

from app.core.config import normalize_ffmpeg_loglevel, normalize_output_mode

FFMPEG_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; WOW64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/54.0.2840.99 Safari/537.36"
)
FFMPEG_HEADERS = (
    "Referer: https://www.lang.live/\r\n"
    "Origin: https://www.lang.live\r\n"
    "Cookie: licenseUID=eF9e9f798fedD28ee49Df472DE957B"
)


def is_hls_url(url):
    return ".m3u8" in (url or "").lower()


def hls_hd_variant_url(url):
    if not url or not is_hls_url(url):
        return ""
    parsed = urlparse(url)
    path = parsed.path or ""
    if "_s3/" in path or not path.endswith(".m3u8"):
        return ""
    idx = path.rfind("/")
    if idx < 0:
        return ""
    hd_path = path[:idx] + "/_s3/" + path[idx + 1:]
    return parsed._replace(path=hd_path).geturl()


def build_source_ladder(live_url, flv_url="", hd_url=""):
    ladder = []
    seen = set()

    def _add(kind, url):
        u = (url or "").strip()
        if not u or u in seen:
            return
        seen.add(u)
        ladder.append((kind, u))

    if hd_url:
        _add("HLS-HD", hd_url)
    if live_url:
        _add("HLS" if is_hls_url(live_url) else "STREAM", live_url)
    if flv_url:
        _add("FLV", flv_url)
    return ladder


def next_source_on_open_fail(current_url, ladder):
    if not ladder:
        return None, None
    urls = [u for _, u in ladder]
    if current_url in urls:
        idx = urls.index(current_url)
        if idx + 1 < len(ladder):
            return ladder[idx + 1]
        return None, None
    return ladder[0]


def resolve_ffmpeg_bin(base_dir):
    for name in ("ffmpeg.exe", "ffmpeg") if os.name == "nt" else ("ffmpeg",):
        p = os.path.join(base_dir, name)
        if os.path.isfile(p):
            return p
    return "ffmpeg"


def resolve_ffprobe_bin(base_dir):
    for name in ("ffprobe.exe", "ffprobe") if os.name == "nt" else ("ffprobe",):
        p = os.path.join(base_dir, name)
        if os.path.isfile(p):
            return p
    return None


def build_ffmpeg_record_cmd(
    ffmpeg_bin,
    live_url,
    output_file,
    output_mode="remux",
    ffmpeg_loglevel="error",
    ffmpeg_reconnect=False,
):
    mode = normalize_output_mode(output_mode)
    loglevel = normalize_ffmpeg_loglevel(ffmpeg_loglevel)
    cmd = [ffmpeg_bin]
    if mode == "remux":
        cmd.extend(["-fflags", "+genpts+discardcorrupt"])
    if is_hls_url(live_url):
        cmd.extend(["-m3u8_hold_counters", "8"])
    cmd.extend([
        "-rw_timeout", "10000000",
        "-hide_banner",
        "-loglevel", loglevel,
        "-nostats",
    ])
    if ffmpeg_reconnect:
        cmd.extend([
            "-reconnect", "1",
            "-reconnect_at_eof", "1",
            "-reconnect_streamed", "1",
            "-reconnect_delay_max", "5",
        ])
    cmd.extend([
        "-user_agent", FFMPEG_USER_AGENT,
        "-headers", FFMPEG_HEADERS,
        "-i", live_url,
    ])
    if mode == "remux":
        cmd.extend([
            "-avoid_negative_ts", "make_zero",
            "-max_muxing_queue_size", "1024",
            "-map", "0:v:0?",
            "-map", "0:a:0?",
        ])
    cmd.extend(["-c", "copy", "-y", output_file])
    return cmd


def get_retry_delay_seconds(attempt, fast_limit, fast_delay, base_delay, max_delay):
    if attempt <= fast_limit:
        return fast_delay
    exp = attempt - fast_limit - 1
    return min(max_delay, base_delay * (2 ** exp))


def probe_stream_url_alive(url, timeout=3.0):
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


def probe_av_durations_ffprobe(base_dir, output_file, ffprobe_bin=None, timeout_seconds=8):
    ffprobe_bin = ffprobe_bin or resolve_ffprobe_bin(base_dir)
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
        kwargs = {"capture_output": True, "text": True, "errors": "replace", "check": False, "timeout": timeout_seconds}
        if os.name == "nt":
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        result = subprocess.run(cmd, **kwargs)
        if result.returncode != 0:
            return None, None, "ffprobe", (result.stderr or "ffprobe failed").strip()[:200]
        streams = json.loads(result.stdout or "{}").get("streams", [])
        video_duration = None
        audio_duration = None
        for stream in streams:
            codec = stream.get("codec_type")
            try:
                dur = float(stream.get("duration"))
            except Exception:
                dur = None
            if dur is None:
                continue
            if codec == "video":
                video_duration = dur
            elif codec == "audio":
                audio_duration = dur
        if video_duration is None or audio_duration is None:
            return video_duration, audio_duration, "ffprobe_partial", ""
        return video_duration, audio_duration, "ffprobe", ""
    except (subprocess.TimeoutExpired, OSError, json.JSONDecodeError) as exc:
        return None, None, "ffprobe", str(exc)


def check_av_duration_gap_values(video_duration, audio_duration, max_gap_seconds=1.0):
    if video_duration is None or audio_duration is None:
        return True, None, video_duration, audio_duration
    gap = abs(float(video_duration) - float(audio_duration))
    return gap <= float(max_gap_seconds), gap, video_duration, audio_duration


def looks_like_source_open_error(text):
    low = (text or "").lower()
    return any(
        tok in low
        for tok in (
            "end of file",
            "404 not found",
            "403 forbidden",
            "http error",
            "error opening input",
            "i/o error",
            "failed to resolve hostname",
            "connection refused",
            "connection timed out",
        )
    )


def cleanup_empty_file(path):
    if not path:
        return False
    try:
        if os.path.isfile(path) and os.path.getsize(path) == 0:
            os.remove(path)
            return True
    except OSError:
        pass
    return False


def cleanup_old_logs(log_dir, max_files=200, max_age_days=14):
    if not log_dir or not os.path.isdir(log_dir):
        return 0
    cutoff = time.time() - max(1, int(max_age_days)) * 86400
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
