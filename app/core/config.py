#!/usr/bin/python
# coding=utf-8
"""Configuration loading, normalization, and disk helpers for Alpha7."""

import json
import os
import shutil
import tempfile
from copy import deepcopy

DEFAULT_RECORDER_CONFIG = {
    "poll_interval_seconds": 6,
    "stall_seconds": 15,
    "max_stall_restarts": 20,
    "stall_check_after_seconds": 12,
    "min_segment_seconds": 120,
    "fast_retry_limit": 3,
    "fast_retry_delay_seconds": 2,
    "backoff_base_seconds": 5,
    "backoff_max_seconds": 60,
    "output_mode": "remux",
    "max_av_duration_gap_seconds": 1.0,
    "av_gap_consecutive_count": 3,
    "av_check_interval_seconds": 5,
    "audio_only_probe_fail_count": 1,
    "video_only_probe_fail_count": 2,
    "ffmpeg_loglevel": "error",
    "ffmpeg_reconnect": False,
    "output_dir": "recordings",
    "fallback_output_dir": r"G:\LangLiveRecorder_Alpha5",
    "disk_min_free_mb": 2048,
    "disk_check_interval_seconds": 15,
    "minimize_to_tray": True,
}

OUTPUT_MODES = ("copy", "remux")
FFMPEG_LOGLEVELS = (
    "quiet", "panic", "fatal", "error", "warning", "info", "verbose", "debug", "trace",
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


def _to_bool(value, default=False):
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    text = str(value).strip().lower()
    if text in ("1", "true", "yes", "on"):
        return True
    if text in ("0", "false", "no", "off"):
        return False
    return default


def clamp(value, minimum, maximum):
    return max(minimum, min(maximum, value))


def normalize_output_mode(mode):
    m = str(mode or "remux").strip().lower()
    return m if m in OUTPUT_MODES else "remux"


def normalize_ffmpeg_loglevel(level):
    lvl = str(level or "error").strip().lower()
    return lvl if lvl in FFMPEG_LOGLEVELS else "error"


def normalize_recorder_config(raw_cfg):
    cfg = deepcopy(DEFAULT_RECORDER_CONFIG)
    source = (raw_cfg or {}).get("recorder") if isinstance((raw_cfg or {}).get("recorder"), dict) else (raw_cfg or {})

    for key, default in DEFAULT_RECORDER_CONFIG.items():
        if isinstance(default, bool):
            cfg[key] = _to_bool(source.get(key, default), default)
        elif isinstance(default, float):
            cfg[key] = _to_float(source.get(key, default), default)
        elif isinstance(default, int):
            cfg[key] = _to_int(source.get(key, default), default)
        else:
            val = source.get(key, default)
            cfg[key] = str(val) if val is not None else default

    cfg["poll_interval_seconds"] = clamp(cfg["poll_interval_seconds"], 3, 300)
    cfg["stall_seconds"] = clamp(cfg["stall_seconds"], 5, 300)
    cfg["max_stall_restarts"] = clamp(cfg["max_stall_restarts"], 0, 200)
    cfg["stall_check_after_seconds"] = clamp(cfg["stall_check_after_seconds"], 0, 600)
    cfg["min_segment_seconds"] = clamp(cfg["min_segment_seconds"], 10, 3600)
    cfg["fast_retry_limit"] = clamp(cfg["fast_retry_limit"], 0, 50)
    cfg["fast_retry_delay_seconds"] = clamp(cfg["fast_retry_delay_seconds"], 1, 120)
    cfg["backoff_base_seconds"] = clamp(cfg["backoff_base_seconds"], 1, 300)
    cfg["backoff_max_seconds"] = max(cfg["backoff_base_seconds"], clamp(cfg["backoff_max_seconds"], 1, 3600))
    cfg["max_av_duration_gap_seconds"] = round(clamp(cfg["max_av_duration_gap_seconds"], 0.5, 600.0), 2)
    cfg["av_gap_consecutive_count"] = clamp(cfg["av_gap_consecutive_count"], 1, 10)
    cfg["av_check_interval_seconds"] = clamp(cfg["av_check_interval_seconds"], 3, 1800)
    cfg["audio_only_probe_fail_count"] = clamp(cfg["audio_only_probe_fail_count"], 1, 20)
    cfg["video_only_probe_fail_count"] = clamp(cfg["video_only_probe_fail_count"], 1, 20)
    cfg["disk_min_free_mb"] = clamp(cfg["disk_min_free_mb"], 256, 1048576)
    cfg["disk_check_interval_seconds"] = clamp(cfg["disk_check_interval_seconds"], 5, 600)
    cfg["output_mode"] = normalize_output_mode(cfg["output_mode"])
    cfg["ffmpeg_loglevel"] = normalize_ffmpeg_loglevel(cfg["ffmpeg_loglevel"])
    if not cfg["output_dir"].strip():
        cfg["output_dir"] = "recordings"
    return cfg


def atomic_write_json(path, data, indent=2):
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


def load_config_file(config_path):
    if os.path.isfile(config_path):
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"recorder": deepcopy(DEFAULT_RECORDER_CONFIG)}


def save_config_file(config_path, raw_cfg):
    return atomic_write_json(config_path, raw_cfg, indent=2)


def disk_free_bytes(path):
    try:
        probe = os.path.abspath(path or os.getcwd())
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
    if not min_free_bytes or min_free_bytes <= 0:
        return True
    free = disk_free_bytes(path)
    if free is None:
        return True
    return free >= min_free_bytes


def resolve_output_roots(primary_dir, fallback_dir, base_dir):
    raw_primary = (primary_dir or "").strip() or "recordings"
    if not os.path.isabs(raw_primary):
        primary = os.path.abspath(os.path.join(base_dir, raw_primary))
    else:
        primary = os.path.abspath(raw_primary)
    os.makedirs(primary, exist_ok=True)

    fallback = (fallback_dir or "").strip()
    if fallback:
        fallback = os.path.abspath(fallback)
        try:
            os.makedirs(fallback, exist_ok=True)
        except OSError:
            pass
    return primary, fallback


def pick_output_root(primary_root, fallback_root, min_free_bytes):
    if disk_has_min_free(primary_root, min_free_bytes):
        return primary_root, "primary"
    if fallback_root and disk_has_min_free(fallback_root, min_free_bytes):
        return fallback_root, "fallback"
    return primary_root, "primary"
